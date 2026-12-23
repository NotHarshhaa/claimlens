"""Home and building claims: their own checks, photo reading, past claims and guides. Motor claims stay as they were."""
import dataclasses

import pytest

from app import ai, investigator, knowledge, rag, rules
from app.extractors import extract, wrong_type
from tests.conftest import ROOT, auth


def state(claim_type="property_fire", loss="2026-02-14T19:20:00", **facts):
    """A small case with one file per fact group: policy_* facts come from the policy, the rest from another document."""
    rows = [{"field": k, "value": v, "evidence_id": "pol" if k.startswith("policy_") else "doc", "status": "current"} for k, v in facts.items()]
    return {"case": {"claim_type": claim_type, "loss_time": loss}, "facts": rows, "inferences": [],
            "evidence": {"pol": {"kind": "policy", "status": "active"}, "doc": {"kind": "valuation", "status": "active"}}}


def keys(st):
    return {k.split(":")[0] for k in rules.evaluate(st)} - {"gap"}


@pytest.fixture(scope="module")
def load(client):
    def go(name):
        ada = auth(client, "ada")
        case = client.post(f"/admin/load-sample?name={name}", headers=ada).json()["case_id"]
        return case, client.get(f"/cases/{case}", headers=ada).json()
    return go


@pytest.mark.parametrize("insured, rebuild, flagged", [(240000, 320000, True), (320000, 320000, False), ("240,000", "320,000", True), (240000, "unknown", False)])
def test_underinsurance_compares_rebuild_cost_with_the_sum_insured(insured, rebuild, flagged):
    found = rules.evaluate(state(policy_buildings_sum_insured=insured, rebuild_cost=rebuild))
    titles = [i["title"] for k, i in found.items() if k.startswith("underinsured:")]
    assert bool(titles) == flagged and (not flagged or "insured for \u00a3240,000 (75%)" in titles[0])


@pytest.mark.parametrize("claim_type, covers, flagged", [
    ("property_flood", ["fire", "theft"], True), ("property_flood", ["Fire", "Flood"], False),
    ("property_fire", ["fire"], False), ("property_damage", ["fire"], False), ("property_flood", [], False), ("property_flood", "flood", False)])
def test_the_event_must_be_listed_on_the_policy(claim_type, covers, flagged):
    assert ("event" in keys(state(claim_type, policy_covers=covers))) == flagged


@pytest.mark.parametrize("a, b, same", [
    ("14 Oak Avenue, Leeds LS6 2AB", "14 Oak Ave Leeds ls62ab", True), ("27 Hill Road, Bath BA2 4QN", "72 Hill Road, Bath BA2 4QN", False),
    ("5 High Street, Ely", "5 High St Ely", True), ("5 High Street, Ely", "5 High Road, Ely", False)])
def test_addresses_are_compared_by_meaning_not_spelling(a, b, same):
    assert ("address" in keys(state(policy_property_address=a, property_address=b))) != same


def test_an_old_valuation_and_a_claim_over_the_limit_are_raised():
    assert keys(state(valuation_date="2021-05-10")) == {"old-valuation"} and not keys(state(valuation_date="2023-06-01"))
    assert keys(state(policy_contents_sum_insured=15000, item_list_total=16900)) == {"over-limit"}
    assert not keys(state(policy_contents_sum_insured=15000, item_list_total=15000))


def test_property_checks_never_touch_a_motor_claim():
    st = state("motor_collision", policy_covers=["fire"], policy_buildings_sum_insured=1, rebuild_cost=9, valuation_date="2001-01-01")
    assert not keys(st)


def test_the_claims_read_naturally_for_a_home(client, load):
    case, fire = load("kitchen_fire")
    titles = [i["title"] for i in fire["issues"].values()]
    assert "Estimate includes parts with no visible damage" in titles and any("75%" in t for t in titles)
    clauses = client.get(f"/cases/{case}/policy-clauses", headers=auth(client, "ada")).json()["policy_clauses"]
    assert ("sum_insured", "3.2") in [(c["topic"], c["clause"]) for c in clauses] or ("sum_insured", "3.1") in [(c["topic"], c["clause"]) for c in clauses]
    _, cracks = load("wall_cracks")
    text = str([h for st in (fire, cracks) for h in st["hypotheses"].values()]).lower()
    assert "collision" not in text and "dashcam" not in text and "rear" not in text
    assert "ground" in cracks["case"]["description"] and cracks["hypotheses"]["H2"]["level"] == "strong_support"
    assert not fire["decisions"] and not cracks["decisions"]


def test_past_claims_and_guides_stay_with_their_line(client, monkeypatch, load):
    case, _ = load("home_flood")
    similar = client.get(f"/cases/{case}/similar-claims", headers=auth(client, "ada")).json()
    assert similar and "HIST-2025-0131" in str(similar)
    motor = [h["claim_id"] for h in rag.search_history("flood water in the home", k=10)]
    home = [h["claim_id"] for h in rag.search_history("bumper collision", k=10, home=True)]
    assert len(motor) == 6 and len(home) == 6 and not set(motor) & set(home)
    mine = dataclasses.replace(knowledge.settings, knowledge_dir=str(ROOT / "knowledge"))
    monkeypatch.setattr(knowledge, "settings", mine)
    monkeypatch.setattr(knowledge, "_synced", None)
    question = "the home is underinsured against the rebuild cost"
    assert knowledge.search(question)[0]["filename"].startswith("property-")
    got = knowledge.search(question, home=False)
    assert len(got) == 4 and not [h for h in got if h["filename"].startswith("property-")]
    monkeypatch.undo()
    knowledge._synced = None


def test_a_home_photo_is_read_with_home_words(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(ai, "look", lambda path, prompt, **o: asked.append(prompt) or
                        '{"view": "inside", "damage": [{"part": "ceiling", "note": "soot"}, {"part": "rear_bumper", "note": "x"}]}')
    seen, prov = ai.read_photo(str(tmp_path / "x.jpg"), "home-photo-test", home=True)
    assert [d["part"] for d in seen["damage"]] == ["ceiling"] and prov["prompt_version"] == ai.HOME_VERSION
    assert "home or building" in asked[0] and "bumper" not in asked[0]


def test_the_investigator_is_told_it_is_a_property_claim(load):
    case, _ = load("burglary")
    brief = investigator.Run(case, "run_x", "Find what does not add up.").messages[0]["content"]
    assert "ONE property claim" in brief and "sums insured" in brief and "motor" not in brief


def test_a_valuation_can_be_a_form_or_json_and_wrong_files_are_refused(tmp_path):
    (tmp_path / "v.json").write_text('{"valuer": "A", "valuation_date": "2025-01-01", "rebuild_cost": 300000}')
    facts, _ = extract(None, "valuation", str(tmp_path / "v.json"), "x")
    assert {f["field"]: f["value"] for f in facts}["rebuild_cost"] == 300000
    assert wrong_type("fire_report", "a.txt", b"hello") and wrong_type("item_list", "a.pdf", b"%PDF-1.7") and "damaged" in wrong_type("valuation", "a.pdf", b"%PDF-1.7")


def test_the_search_box_uses_past_claims_of_the_same_line(client, load):
    case, _ = load("home_flood")
    ada = auth(client, "ada")
    hits = client.post(f"/cases/{case}/search", json={"query": "water damage", "scope": "history"}, headers=ada).json()["hits"]
    assert hits and {h["claim_id"] for h in hits} <= {c["id"] for c in __import__("json").loads((ROOT / "app/history.json").read_text(encoding="utf-8"))
                                                    if c["claim_type"].startswith("property")}
