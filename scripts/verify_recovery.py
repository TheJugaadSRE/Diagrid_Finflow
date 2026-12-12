"""End-to-end crash/recovery experiment against a REAL Dapr sidecar (no mocks, no UI state changes).

  python scripts/verify_recovery.py [--stage update_ledger|after_payment_commit]

Prereq: placement + scheduler running (scripts/start-control-plane.ps1). The script starts/stops the backend
itself using scripts/run-backend.ps1. It exits non-zero if any assertion fails.
"""
import argparse, json, os, sqlite3, subprocess, sys, time, urllib.request, urllib.error

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DB = os.path.join(ROOT, "backend", "data", "finflow.db")
BASE = "http://localhost:8000/api"
ap = argparse.ArgumentParser(); ap.add_argument("--stage", default="update_ledger"); ap.add_argument("--txn", default="TXN-2026-001")
ap.add_argument("--runner", choices=["local", "catalyst"], default="local", help="local = dapr run + local sidecar; catalyst = diagrid dev run (needs diagrid login + org)")
ap.add_argument("--project", default="finflow")
args = ap.parse_args(); T = args.txn


def call(method, path, body=None, timeout=5):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def up():
    try: return call("GET", "/health", timeout=2)["dapr_connected"]
    except Exception: return False


def wait(cond, secs, what):
    t = time.time()
    while time.time() - t < secs:
        if cond(): return time.time() - t
        time.sleep(0.5)
    sys.exit(f"TIMEOUT waiting for {what}")


def start_backend(tag):
    log = open(os.path.join(ROOT, ".dapr-data", f"verify-{args.runner}-{tag}.log"), "w")
    env = dict(os.environ, PYTHONUTF8="1")
    if args.runner == "local":
        cmd = ["powershell", "-NoProfile", "-File", os.path.join(ROOT, "scripts", "run-backend.ps1")]; cwd = ROOT
    else:
        cli = os.path.join(ROOT, ".diagrid-cli", "node_modules", ".bin", "diagrid.cmd")
        cmd = [cli, "dev", "run", "--project", args.project, "--id", "finflow", "--app-port", "8000", "--approve", "--",
               os.path.join(ROOT, "backend", ".venv", "Scripts", "python.exe"), "-W", "ignore", "-m", "uvicorn", "app.main:app", "--port", "8000"]
        cwd = os.path.join(ROOT, "backend")
    p = subprocess.Popen(cmd, stdout=log, stderr=log, cwd=cwd, env=env)
    wait(up, 120, "backend + workflow engine to connect"); return p


def kill_tree(p):
    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)


def q(sql, *a):
    c = sqlite3.connect(DB); r = c.execute(sql, a).fetchall(); c.close(); return r


def check(ok, msg):
    print(("  PASS  " if ok else "  FAIL  ") + msg)
    if not ok: global failed; failed = True
failed = False

print("1. start backend"); p1 = start_backend("1")
if q("select status from transactions where id=?", T)[0][0] != "CREATED": call("POST", f"/transactions/{T}/reset")
print(f"2. arm CRASH before '{args.stage}', start payment {T}")
call("POST", f"/transactions/{T}/inject", {"stage": args.stage, "mode": "crash"}); wf_id = call("POST", f"/transactions/{T}/start")["workflow_id"]
print(f"   instance id: {wf_id}")
wait(lambda: not up(), 30, "process to die"); kill_tree(p1)  # also reap the dead run's wrapper (diagrid/dapr CLI)
print("3. backend process is DEAD (hard os._exit). State at the moment of death:")
pay = q("select count(*) from payments where txn_id=?", T)[0][0]; led = q("select count(*) from ledger where txn_id=?", T)[0][0]
print(f"   payments={pay} ledger_entries={led}")
check(q("select status from transactions where id=?", T)[0][0] != "COMPLETED", "transaction NOT completed when crashed")
if args.stage in ("update_ledger", "after_payment_commit"): check(pay == 1 and led == 0, "payment executed once, ledger still empty")
print("4. restart with the same command; send nothing else"); p2 = start_backend("2")
dt = wait(lambda: q("select status from transactions where id=?", T)[0][0] == "COMPLETED", 60, "recovered workflow to complete")
print(f"   workflow completed {dt:.1f}s after the restarted worker connected")
print("5. verify")
w = call("GET", f"/transactions/{T}/workflow")
check(w["engine"]["runtime_status"] == "COMPLETED", "engine reports COMPLETED for the SAME instance id " + wf_id)
check(len(w["payment_evidence"]["payments"]) == 1, "exactly ONE payment row (idempotency key idem-" + T + ")")
check(len(w["payment_evidence"]["ledger"]) == 2, "ledger has DEBIT + CREDIT exactly once")
runs = q("select activity, count(*), count(distinct boot_id) from audit_events where txn_id=? and id>=? and source='activity' and event='started' group by activity",
         T, q("select max(id) from audit_events where txn_id=? and event='payment_request_received'", T)[0][0])
d = {a: (n, b) for a, n, b in runs}
for a in ("validate_customer", "check_balance", "assess_fraud"): check(d[a][0] == 1, f"{a} NOT re-executed after restart (started x{d[a][0]})")
if args.stage == "update_ledger": check(d["process_payment"][0] == 1, "process_payment NOT re-executed (completed activity replayed from history)")
interrupted = "process_payment" if args.stage == "after_payment_commit" else args.stage
check(d[interrupted][0] >= 2, f"interrupted activity '{interrupted}' re-ran after restart (started x{d[interrupted][0]})")
att = [r[0] for r in q("select outcome from payment_attempts where txn_id=? order by id", T)]
print("   payment attempts:", att)
check(att.count("EXECUTED") == 1, "payment provider executed exactly once")
rep = json.loads(q("select report from transactions where id=?", T)[0][0]); check(rep["recovered_across_restart"], "report shows >1 worker process: " + " -> ".join(rep["worker_processes_involved"]))
call("GET", "/health")
kill_tree(p2)
if args.runner == "local": subprocess.run(["powershell", "-NoProfile", "-File", os.path.join(ROOT, "scripts", "stop-backend.ps1")])
print("\nRESULT:", "FAILED" if failed else "ALL CHECKS PASSED"); sys.exit(1 if failed else 0)
