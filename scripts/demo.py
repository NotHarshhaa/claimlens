"""Walk the hero scenario against a running API.  python scripts/demo.py [BASE_URL]"""
import json
import sys
from pathlib import Path

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
SAMPLE = Path("data/sample/CLM-2026-0142")


def tok(c, user):
    return {"Authorization": "Bearer " + c.post("/auth/token", json={"user_id": user}).json()["access_token"]}


def main():
    c = httpx.Client(base_url=BASE, timeout=30)
    ada, sam = tok(c, "ada"), tok(c, "sam")
    case = c.post("/cases", json=json.loads((SAMPLE / "fnol.json").read_text()), headers=ada).json()["case_id"]
    files = [("photo", "photo_1.jpg"), ("photo", "photo_2.jpg"), ("photo", "photo_3.jpg"), ("photo", "photo_4.jpg"),
             ("photo_damage_tags", "damage_tags.json"), ("estimate", "estimate_v1.json"), ("policy", "policy.json"),
             ("witness_statement", "witness_1.txt"), ("witness_statement", "witness_2.txt")]
    for kind, name in files:
        c.post(f"/cases/{case}/evidence", data={"kind": kind}, files={"file": (name, (SAMPLE / name).read_bytes())},
               headers=ada).raise_for_status()
    c.post("/admin/run-worker", headers=ada)
    print("Open issues:")
    for i in c.get(f"/cases/{case}/issues", headers=ada).json():
        print(f"  [{i['severity']}] {i['title']}")
    print("Next best actions:")
    for a in c.get(f"/cases/{case}/next-actions", headers=ada).json()[:3]:
        print(f"  {a['score']:>3}  {a['action_type']} {a['params']}  ({a['explanation']})")
    print(f"\nCase {case} is ready. Open {BASE}/docs to keep going.")


if __name__ == "__main__":
    main()
