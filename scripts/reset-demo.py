"""Reset demo transactions so a scene can be re-recorded (calls the app's own reset API).

    python scripts/reset-demo.py                    # TXN-2026-001 and TXN-2026-002
    python scripts/reset-demo.py TXN-2026-001       # one transaction

Needs the backend running (default http://localhost:8000). It clears the business-side records
(payments, ledger, attempts, audit-backed state), refunds the simulated balance and disarms any
armed failure. Workflow history in Dapr/Diagrid is not deleted; the next run gets a new instance id.
"""
import json
import sys
import urllib.error
import urllib.request

BASE = "http://localhost:8000"
DEFAULTS = ["TXN-2026-001", "TXN-2026-002"]


def call(method, path):
    req = urllib.request.Request(BASE + path, method=method, data=b"" if method == "POST" else None)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read() or b"{}")


def main():
    ids = sys.argv[1:] or DEFAULTS
    try:
        h = call("GET", "/api/health")
    except (urllib.error.URLError, OSError) as e:
        sys.exit(f"Backend not reachable at {BASE} ({e}). Start it first, then run this again.")
    print(f"backend up (dapr_connected={h.get('dapr_connected')})")
    for t in ids:
        try:
            call("DELETE", f"/api/transactions/{t}/inject")
            call("POST", f"/api/transactions/{t}/reset")
            print(f"  reset {t}")
        except urllib.error.HTTPError as e:
            print(f"  {t}: failed ({e.code} {e.reason})")
    print("Done. In the dashboard press refresh, then arm the failure and Start payment.")


if __name__ == "__main__":
    main()
