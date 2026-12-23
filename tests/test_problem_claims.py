"""Each ready-made problem claim shows its known problems and nothing else."""
import pytest

from app.problem_claims import CLAIMS
from app.rules import evaluate
from tests.conftest import auth


@pytest.fixture(scope="module")
def load(client):
    done = {}

    def go(name):
        if name not in done:
            ada = auth(client, "ada")
            r = client.post(f"/admin/load-sample?name={name}", headers=ada)
            assert r.status_code == 201, r.text
            done[name] = client.get(f"/cases/{r.json()['case_id']}", headers=ada).json()
        return done[name]
    return go


@pytest.mark.parametrize("name", CLAIMS)
def test_the_app_finds_exactly_the_known_problems(load, name):
    found = {k for k, i in load(name)["issues"].items() if i["status"] == "open"}
    known = CLAIMS[name]["finds"]
    assert not [k for k in known if not any(f.startswith(k) for f in found)], found
    assert not [f for f in found if not f.startswith(tuple(known))], found


def test_expired_cover_says_when_it_ended_and_cites_the_clause(client, load):
    st = load("expired_policy")
    issue = next(i for k, i in st["issues"].items() if k.startswith("policy-dates:"))
    assert issue["severity"] == "high" and "ended 33 days before the loss" in issue["title"]
    clauses = client.get(f"/cases/{issue_case(client, 'CLM-2026-0310')}/policy-clauses", headers=auth(client, "ada")).json()
    assert ("policy_period", "2.4") in [(c["topic"], c["clause"]) for c in clauses["policy_clauses"]]
    assert not st["decisions"]  # the app reports it; a person decides


def issue_case(client, number):
    return next(c["case_id"] for c in client.get("/cases", headers=auth(client, "ada")).json() if c["claim_number"] == number)


def test_an_estimate_older_than_the_crash_points_to_earlier_damage(load):
    h2 = load("outdated_papers")["hypotheses"]["H2"]
    assert any("Estimate was written before" in a["reason"] for a in h2["assessments"])


def test_loading_again_gets_a_new_number_and_unknown_names_are_refused(client, load):
    load("missing_evidence")
    ada = auth(client, "ada")
    before = sum(c["claim_number"].startswith("CLM-2026-0340") for c in client.get("/cases", headers=ada).json())  # other tests load it too
    again = client.post("/admin/load-sample?name=missing_evidence", headers=ada).json()["case_id"]
    assert client.get(f"/cases/{again}", headers=ada).json()["case"]["claim_number"] == f"CLM-2026-0340-{before + 1}"
    assert client.post("/admin/load-sample?name=nope", headers=ada).status_code == 400
    assert client.post("/admin/load-sample?name=mismatches", headers=auth(client, "otto")).status_code == 403


@pytest.mark.parametrize("start, end, says", [
    ("2025-01-01", "2026-03-02T23:59:59", "ended 1 day before"), ("2026-03-05", "2027-03-04", "started 2 days after"),
    ("2026-03-03", "2027-03-02", None), ("2025-03-04", "2026-03-03", None)])
def test_cover_dates_at_the_edges(start, end, says):
    fact = lambda f, v: {"field": f, "value": v, "evidence_id": "e1", "status": "current"}  # noqa: E731
    st = {"case": {"loss_time": "2026-03-03T18:40"}, "evidence": {"e1": {"kind": "policy", "status": "active"}},
          "facts": [fact("policy_start", start), fact("policy_end", end)], "inferences": []}
    titles = [i["title"] for k, i in evaluate(st).items() if k.startswith("policy-dates:")]
    assert (says in titles[0]) if says else not titles
