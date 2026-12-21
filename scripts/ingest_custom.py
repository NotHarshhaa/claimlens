"""Ingest a custom claim directory (fnol.json + evidence files) into ClaimLens and print RAG/issue results."""
import json
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
DIR = Path(sys.argv[2] if len(sys.argv) > 2 else r"data/custom_claims/CLM-2026-0881")

UPLOADS = [
    ("policy", "policy_schedule.json"),
    ("policy_wording", "policy_wording.pdf"),
    ("estimate", "estimate_v1.json"),
    ("invoice", "invoice_v1.pdf"),
    ("police_report", "police_report.pdf"),
    ("video_metadata", "dashcam_meta.json"),
    ("witness_statement", "witness_claimant.txt"),
    ("witness_statement", "witness_bystander.txt"),
    ("expert_report", "expert_report.pdf"),
]


def req(method, path, data=None, headers=None, content_type=None):
    hdrs = dict(headers or {})
    body = None
    if data is not None:
        if isinstance(data, bytes):
            body = data
        else:
            body = json.dumps(data).encode()
            hdrs["Content-Type"] = "application/json"
    if content_type:
        hdrs["Content-Type"] = content_type
    r = urllib.request.Request(BASE + path, data=body, headers=hdrs, method=method)
    try:
        with urllib.request.urlopen(r, timeout=120) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {path} -> {e.code}: {e.read().decode()[:400]}")


def upload(case_id, kind, filepath, auth_hdr):
    boundary = uuid.uuid4().hex
    raw = filepath.read_bytes()
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\n{kind}\r\n'.encode(),
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filepath.name}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n".encode()
        + raw
        + b"\r\n",
        f"--{boundary}--\r\n".encode(),
    ]
    return req(
        "POST",
        f"/cases/{case_id}/evidence",
        b"".join(parts),
        auth_hdr,
        f"multipart/form-data; boundary={boundary}",
    )


def main():
    for _ in range(20):
        try:
            print("Health:", req("GET", "/health"))
            break
        except Exception:
            time.sleep(1)

    tok = req("POST", "/auth/token", {"user_id": "ada"})["access_token"]
    auth = {"Authorization": f"Bearer {tok}"}

    fnol = json.loads((DIR / "fnol.json").read_text())
    cases = req("GET", "/cases", headers=auth)
    existing = [c for c in cases if c["claim_number"] == fnol["claim_number"]]
    if existing:
        case_id = existing[0]["case_id"]
        print("Using existing case:", case_id)
    else:
        case_id = req("POST", "/cases", fnol, auth)["case_id"]
        print("Created case:", case_id)

    for kind, name in UPLOADS:
        fp = DIR / name
        if not fp.exists():
            continue
        res = upload(case_id, kind, fp, auth)
        print(f"Uploaded {name:24s} ({kind:18s}) -> {res['evidence_id']} dup={res['duplicate_of']}")

    print("Running worker...")
    print("Worker:", req("POST", "/admin/run-worker", headers=auth))
    time.sleep(3)
    req("POST", "/admin/run-worker", headers=auth)

    idx = req("GET", f"/cases/{case_id}/index", headers=auth)
    print("\n=== RAG INDEX ===")
    print("Embedding:", idx["embedding"])
    print("Dimensions:", idx["dimensions"])
    print("Total chunks:", idx["total_chunks"])
    print("Store:", idx["store"])
    for f in idx["files"]:
        print(f"  {f['filename']:25s} kind={f['kind']:18s} chunks={f['chunks']}")

    issues = req("GET", f"/cases/{case_id}/issues", headers=auth)
    print(f"\n=== OPEN ISSUES ({len(issues)}) ===")
    for i in issues:
        print(f"  [{i['severity'].upper():6s}] {i['title']}")

    clauses = req("GET", f"/cases/{case_id}/policy-clauses", headers=auth)["policy_clauses"]
    print(f"\n=== RETRIEVED POLICY CLAUSES ({len(clauses)}) ===")
    for c in clauses:
        print(f"  Clause {c['clause']} ({c['topic']}) p.{c['page']} score={c['score']}")

    hyps = req("GET", f"/cases/{case_id}/hypotheses", headers=auth)
    print(f"\n=== HYPOTHESES ({len(hyps)}) ===")
    for h in hyps:
        print(f"  {h['id']} {h['title']}: {h['level']} (+{h['supports']} / -{h['weakens']})")


if __name__ == "__main__":
    main()
