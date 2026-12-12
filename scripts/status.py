"""Print a compact view of a transaction's workflow + payment evidence. Usage: python scripts/status.py TXN-2026-001"""
import json, sys, urllib.request
txn = sys.argv[1] if len(sys.argv) > 1 else "TXN-2026-001"
get = lambda p: json.load(urllib.request.urlopen(f"http://localhost:8000/api{p}", timeout=5))
try:
    w = get(f"/transactions/{txn}/workflow")
except Exception as e:
    print(f"BACKEND DOWN: {e}"); sys.exit(2)
print(f"{txn}  txn_status={w['transaction']['status']}  engine={(w['engine'] or {}).get('runtime_status')}  process={w['current_process']['boot_id']}")
for s in w["steps"]:
    print(f"  {s['name']:<18} {s['status']:<10} attempts={s['attempts']} processes={','.join(s['processes'])}{'  <-- crashed here' if s['crashed_here'] else ''}")
e = w["payment_evidence"]
print(f"  payments rows={len(e['payments'])} attempts={[a['outcome']+'@'+a['boot_id'] for a in e['attempts']]} ledger={[l['entry_type'] for l in e['ledger']]} balance={e['balance']}")
