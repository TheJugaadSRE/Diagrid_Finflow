"""FinFlow API. One process hosts the FastAPI app AND the Dapr workflow worker, so killing the process
kills both — exactly what a real crash looks like. Workflow state survives in Dapr/Diagrid."""
import json
import os
import threading
from contextlib import asynccontextmanager

import dapr.ext.workflow as wf
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import agent, db, risk
from .config import BOOT_ID, CORS_ORIGINS, OPERATOR_TOKEN, AGENT_MODE
from .workflow_app import CRASH_STAGES, STEPS, payment_workflow, wfr

state = {"dapr_connected": False, "dapr_error": None, "client": None}


@asynccontextmanager
async def lifespan(app):
    db.init_db()
    db.audit(None, "worker", "app_started", detail={"note": "FastAPI + workflow worker booting"})
    try:
        wfr.start()  # blocks until the worker opens its stream to the Dapr sidecar
        state["client"] = wf.DaprWorkflowClient()
        state["dapr_connected"] = True
        db.audit(None, "worker", "worker_connected", detail={"note": "connected to Dapr sidecar; pending work is redelivered now"})
    except Exception as e:
        state["dapr_error"] = f"{type(e).__name__}: {e}"
        db.audit(None, "worker", "worker_connect_failed", detail={"error": state["dapr_error"]})
    yield
    try:
        wfr.shutdown()
    except Exception:
        pass


app = FastAPI(title="FinFlow", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


def client() -> wf.DaprWorkflowClient:
    if not state["client"]:
        raise HTTPException(503, f"Dapr workflow engine not connected: {state['dapr_error']}")
    return state["client"]


@app.get("/api/health")
def health():
    return {"ok": True, "boot_id": BOOT_ID, "pid": os.getpid(), "dapr_connected": state["dapr_connected"],
            "dapr_error": state["dapr_error"], "agent_mode": AGENT_MODE, "risk_threshold": risk.threshold(),
            "crash_stages": CRASH_STAGES, "steps": STEPS}


# ---------------------------------------------------------------- transactions
@app.get("/api/transactions")
def list_transactions():
    return db.rows("""SELECT t.id,t.customer_id,c.name customer,t.amount,t.beneficiary,t.description,t.status,t.risk_score,
                      t.workflow_id,t.created_at,t.updated_at,
                      (SELECT status FROM approvals a WHERE a.txn_id=t.id) approval
                      FROM transactions t JOIN customers c ON c.id=t.customer_id
                      WHERE t.id NOT LIKE 'TXN-2026-H%' ORDER BY t.id""")


@app.get("/api/overview")
def overview():
    ts = db.rows("SELECT status, amount FROM transactions")
    ok = [t for t in ts if t["status"] in ("COMPLETED", "SUCCESS")]
    return {"total": len(ts), "successful": len(ok),
            "failed": sum(t["status"] in ("FAILED", "REJECTED") for t in ts),
            "pending_approvals": db.one("SELECT COUNT(*) n FROM approvals WHERE status='PENDING'")["n"],
            "in_flight": sum(t["status"] in ("PROCESSING", "AWAITING_APPROVAL", "PAID", "LEDGER_UPDATED") for t in ts),
            "volume": sum(t["amount"] for t in ok),
            "by_status": {s: sum(t["status"] == s for t in ts) for s in sorted({t["status"] for t in ts})}}


class NewTxn(BaseModel):
    customer_id: str
    amount: float
    beneficiary: str
    beneficiary_known: bool = False
    international: bool = False
    description: str = "Simulated payment"


@app.post("/api/transactions")
def create_transaction(b: NewTxn):
    if not db.one("SELECT 1 x FROM customers WHERE id=?", (b.customer_id,)):
        raise HTTPException(404, "unknown customer")
    n = db.one("SELECT COUNT(*) n FROM transactions WHERE id LIKE 'TXN-2026-0__'")["n"] + 1
    tid = f"TXN-2026-{n:03d}"
    now = db.now()
    with db.tx() as c:
        c.execute("INSERT INTO transactions(id,customer_id,amount,beneficiary,beneficiary_known,international,description,"
                  "status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,'CREATED',?,?)",
                  (tid, b.customer_id, b.amount, b.beneficiary, int(b.beneficiary_known), int(b.international),
                   b.description, now, now))
    return {"id": tid}


@app.post("/api/transactions/{txn_id}/start")
def start_payment(txn_id: str):
    t = db.one("SELECT * FROM transactions WHERE id=?", (txn_id,))
    if not t:
        raise HTTPException(404, "unknown transaction")
    if t["status"] != "CREATED":
        raise HTTPException(409, f"transaction is {t['status']}; reset it to run again")
    seq = t["run_seq"] + 1
    instance_id = f"wf-{txn_id}-r{seq}"
    with db.tx() as c:
        c.execute("UPDATE transactions SET status='PROCESSING', workflow_id=?, run_seq=? WHERE id=?", (instance_id, seq, txn_id))
    db.audit(txn_id, "api", "payment_request_received", detail={"amount": t["amount"], "workflow_id": instance_id})
    client().schedule_new_workflow(workflow=payment_workflow, input={"txn_id": txn_id}, instance_id=instance_id)
    return {"workflow_id": instance_id}


@app.post("/api/transactions/{txn_id}/reset")
def reset(txn_id: str):
    """Demo helper: wipe the business-side effects of a run so the scenario can be repeated.
    (Workflow history in Dapr/Diagrid is untouched; each rerun gets a fresh instance id.)"""
    with db.tx() as c:
        for tbl in ("payments", "payment_attempts", "ledger", "approvals", "assessments", "notifications", "crash_plan"):
            if tbl == "payments":
                # refund the simulated balance so the scenario is repeatable
                for p in c.execute("SELECT * FROM payments WHERE txn_id=?", (txn_id,)).fetchall():
                    cid = c.execute("SELECT customer_id FROM transactions WHERE id=?", (txn_id,)).fetchone()[0]
                    c.execute("UPDATE accounts SET balance=balance+? WHERE customer_id=?", (p["amount"], cid))
            c.execute(f"DELETE FROM {tbl} WHERE txn_id=?", (txn_id,))
        c.execute("UPDATE transactions SET status='CREATED', risk_score=NULL, report=NULL, updated_at=? WHERE id=?", (db.now(), txn_id))
    db.audit(txn_id, "api", "reset", detail={"note": "business records cleared for a fresh run"})
    return {"ok": True}


# ---------------------------------------------------------------- failure injection
class Inject(BaseModel):
    stage: str
    mode: str = "crash"  # crash = kill the whole process; fail = one-shot transient exception


@app.post("/api/transactions/{txn_id}/inject")
def inject(txn_id: str, b: Inject):
    if b.stage not in CRASH_STAGES or b.mode not in ("crash", "fail"):
        raise HTTPException(400, f"stage must be one of {CRASH_STAGES}, mode crash|fail")
    with db.tx() as c:
        c.execute("INSERT OR REPLACE INTO crash_plan VALUES(?,?,?,?)", (txn_id, b.stage, b.mode, db.now()))
    db.audit(txn_id, "failure-injection", "armed", b.stage, {"mode": b.mode})
    return {"armed": b.stage, "mode": b.mode}


@app.delete("/api/transactions/{txn_id}/inject")
def disarm(txn_id: str):
    with db.tx() as c:
        c.execute("DELETE FROM crash_plan WHERE txn_id=?", (txn_id,))
    return {"ok": True}


# ---------------------------------------------------------------- workflow view
def _history(instance_id):
    try:
        evs = client().get_workflow_history(instance_id)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}", "events": []}
    out = []
    for e in evs:
        out.append({"id": getattr(e, "event_id", None), "type": e.event_type.name, "name": getattr(e, "name", None),
                    "timestamp": str(getattr(e, "timestamp", "") or "")})
    return {"events": out}


def _steps(txn_id, wf_running):
    ev = db.rows("SELECT * FROM audit_events WHERE txn_id=? AND id>=? AND source IN ('activity','failure-injection') ORDER BY id", (txn_id, db.run_start_id(txn_id)))
    t = db.one("SELECT * FROM transactions WHERE id=?", (txn_id,))
    needs_approval = db.one("SELECT 1 x FROM approvals WHERE txn_id=?", (txn_id,)) is not None
    out = []
    names = STEPS if needs_approval else [s for s in STEPS if s != "request_approval"]
    for name in names:
        mine = [e for e in ev if e["activity"] == name]
        started = [e for e in mine if e["event"] == "started"]
        done = [e for e in mine if e["event"] == "completed"]
        failed = [e for e in mine if e["event"] == "failed"]
        crashed = [e for e in mine if e["event"] == "process_crash"]
        boots = {e["boot_id"] for e in started}
        interrupted = len(started) > len(done) + len(failed)
        if done:
            # Recovered = this activity was started in one process, never finished, and finished in another.
            status = "recovered" if (len(boots) > 1 or (crashed and done)) else "completed"
        elif failed and (not wf_running or t["status"] == "FAILED"):
            status = "failed"
        elif started and wf_running:
            status = "running"
        else:
            status = "pending"
        out.append({"name": name, "status": status, "attempts": len(started), "processes": sorted(boots),
                    "crashed_here": bool(crashed), "detail": json.loads(done[-1]["detail"]) if done and done[-1]["detail"] else None,
                    "error": json.loads(failed[-1]["detail"]).get("error") if failed else None})
    return out


@app.get("/api/transactions/{txn_id}/workflow")
def workflow_view(txn_id: str):
    t = db.one("SELECT * FROM transactions WHERE id=?", (txn_id,))
    if not t:
        raise HTTPException(404)
    status = None
    if t["workflow_id"] and state["client"]:
        try:
            s = state["client"].get_workflow_state(t["workflow_id"])
            if s:
                status = {"runtime_status": s.runtime_status.name, "created_at": str(s.created_at),
                          "last_updated_at": str(s.last_updated_at), "failure": str(s.failure_details) if s.failure_details else None}
        except Exception as e:
            status = {"error": f"{type(e).__name__}: {e}"}
    running = bool(status and status.get("runtime_status") in ("RUNNING", "PENDING", "SUSPENDED"))
    plan = db.one("SELECT stage, mode FROM crash_plan WHERE txn_id=?", (txn_id,))
    pays = db.rows("SELECT idempotency_key, provider_ref, amount, executed_at, boot_id FROM payments WHERE txn_id=?", (txn_id,))
    return {
        "transaction": t, "workflow_id": t["workflow_id"], "engine": status, "steps": _steps(txn_id, running),
        "armed_failure": plan, "current_process": {"boot_id": BOOT_ID, "pid": os.getpid()},
        "payment_evidence": {"payments": pays, "attempts": db.rows("SELECT outcome, at, boot_id FROM payment_attempts WHERE txn_id=? ORDER BY id", (txn_id,)),
                             "ledger": db.rows("SELECT entry_type, amount, payment_ref FROM ledger WHERE txn_id=?", (txn_id,)),
                             "balance": (db.one("SELECT balance FROM accounts WHERE customer_id=?", (t["customer_id"],)) or {}).get("balance")},
        "approval": db.one("SELECT * FROM approvals WHERE txn_id=?", (txn_id,)),
        "report": json.loads(t["report"]) if t["report"] else None,
    }


@app.get("/api/transactions/{txn_id}/history")
def engine_history(txn_id: str):
    t = db.one("SELECT workflow_id FROM transactions WHERE id=?", (txn_id,))
    if not t or not t["workflow_id"]:
        return {"events": []}
    return _history(t["workflow_id"])


@app.get("/api/transactions/{txn_id}/audit")
def audit_log(txn_id: str):
    rows = db.rows("SELECT ts,source,event,activity,detail,boot_id,pid FROM audit_events WHERE txn_id=? OR txn_id IS NULL ORDER BY id", (txn_id,))
    for r in rows:
        r["detail"] = json.loads(r["detail"]) if r["detail"] else None
    return rows


# ---------------------------------------------------------------- AI + approval
@app.get("/api/transactions/{txn_id}/risk")
def risk_view(txn_id: str):
    try:
        return risk.compute_signals(txn_id) | {"threshold": risk.threshold()}
    except KeyError:
        raise HTTPException(404)


@app.post("/api/transactions/{txn_id}/investigate")
def investigate(txn_id: str):
    try:
        return agent.investigate(txn_id)
    except KeyError:
        raise HTTPException(404)


@app.get("/api/transactions/{txn_id}/investigations")
def investigations(txn_id: str):
    rs = db.rows("SELECT report FROM agent_reports WHERE txn_id=? ORDER BY id DESC LIMIT 1", (txn_id,))
    return json.loads(rs[0]["report"]) if rs else None


@app.get("/api/approvals")
def approvals():
    return db.rows("SELECT a.*, t.amount, t.beneficiary, t.customer_id, t.workflow_id FROM approvals a JOIN transactions t ON t.id=a.txn_id ORDER BY requested_at DESC")


class Decision(BaseModel):
    approved: bool
    note: str | None = None


@app.post("/api/approvals/{txn_id}/decision")
def decide(txn_id: str, b: Decision, x_operator_token: str = Header(default="")):
    if x_operator_token != OPERATOR_TOKEN:
        raise HTTPException(403, "operator token required")  # the AI agent has no such credential
    a = db.one("SELECT * FROM approvals WHERE txn_id=?", (txn_id,))
    t = db.one("SELECT workflow_id FROM transactions WHERE id=?", (txn_id,))
    if not a or a["status"] != "PENDING":
        raise HTTPException(409, "no pending approval for this transaction")
    db.audit(txn_id, "operator", "approval_decision_submitted", detail={"approved": b.approved, "note": b.note})
    client().raise_workflow_event(instance_id=t["workflow_id"], event_name="approval_decision",
                                  data={"approved": b.approved, "by": "demo-operator", "note": b.note})
    return {"sent": True}


class Settings(BaseModel):
    risk_threshold: int


@app.put("/api/settings")
def put_settings(b: Settings):
    with db.tx() as c:
        c.execute("INSERT OR REPLACE INTO settings VALUES('risk_threshold', ?)", (str(b.risk_threshold),))
    return {"risk_threshold": b.risk_threshold}
