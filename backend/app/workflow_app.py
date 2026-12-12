"""Durable payment workflow + activities (Dapr Workflow Python SDK).

Rules followed:
  * The orchestrator is deterministic: no DB reads, no clock, no randomness. All I/O is in activities.
  * Orchestrator-level audit writes are guarded with `ctx.is_replaying` so replays don't duplicate them.
  * Activities are AT-LEAST-ONCE. Durable execution does not make external effects exactly-once, so
    process_payment / update_ledger are idempotent (UNIQUE keys in the business DB).
"""
import hashlib
import os
import sys
from datetime import timedelta

import dapr.ext.workflow as wf

from . import db, risk
from .config import APPROVAL_TIMEOUT_SECONDS, BOOT_ID

wfr = wf.WorkflowRuntime()

STEPS = ["validate_customer", "check_balance", "assess_fraud", "request_approval",
         "process_payment", "update_ledger", "notify", "generate_report"]
CRASH_STAGES = STEPS + ["after_payment_commit"]

RETRY = wf.RetryPolicy(first_retry_interval=timedelta(seconds=1), max_number_of_attempts=3,
                       backoff_coefficient=2.0, max_retry_interval=timedelta(seconds=10))


# ----------------------------------------------------------------------------------------------
# Failure injection (operator-armed; consumed exactly once so the restarted worker does not re-crash)
# ----------------------------------------------------------------------------------------------
def maybe_inject(txn_id: str, stage: str):
    with db.tx() as c:
        plan = c.execute("SELECT * FROM crash_plan WHERE txn_id=? AND stage=?", (txn_id, stage)).fetchone()
        if plan:
            c.execute("DELETE FROM crash_plan WHERE txn_id=?", (txn_id,))
    if not plan:
        return
    if plan["mode"] == "crash":
        db.audit(txn_id, "failure-injection", "process_crash", stage,
                 {"note": f"os._exit(137) at stage '{stage}' — process killed without cleanup"})
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(137)  # hard kill: no finally blocks, no atexit, no graceful gRPC shutdown
    db.audit(txn_id, "failure-injection", "transient_error", stage, {"note": "one-shot exception, retry should succeed"})
    raise RuntimeError(f"Injected transient failure at '{stage}'")


def activity(name):
    """Register an activity and record start / completion / failure in the audit log."""
    def deco(fn):
        @wfr.activity(name=name)  # NB: no functools.wraps — the SDK inspects the signature (ctx, input)
        def wrapper(ctx, inp):
            txn = inp["txn_id"]
            db.audit(txn, "activity", "started", name)
            try:
                maybe_inject(txn, name)
                out = fn(inp)
            except Exception as e:
                db.audit(txn, "activity", "failed", name, {"error": str(e)})
                raise
            db.audit(txn, "activity", "completed", name, out)
            return out
        return wrapper
    return deco


def set_status(c, txn_id, status, **extra):
    sets = ["status=?", "updated_at=?"]
    args = [status, db.now()]
    for k, v in extra.items():
        sets.append(f"{k}=?"); args.append(v)
    c.execute(f"UPDATE transactions SET {', '.join(sets)} WHERE id=?", (*args, txn_id))


# ----------------------------------------------------------------------------------------------
# Activities
# ----------------------------------------------------------------------------------------------
@activity("validate_customer")
def validate_customer(inp):
    t = db.one("SELECT * FROM transactions WHERE id=?", (inp["txn_id"],))
    cust = db.one("SELECT * FROM customers WHERE id=?", (t["customer_id"],))
    ok = cust is not None and cust["status"] == "ACTIVE" and t["amount"] > 0
    with db.tx() as c:
        set_status(c, t["id"], "PROCESSING" if ok else "FAILED")
    return {"ok": ok, "customer": cust["name"], "reason": None if ok else f"Customer status is {cust['status']}"}


@activity("check_balance")
def check_balance(inp):
    t = db.one("SELECT * FROM transactions WHERE id=?", (inp["txn_id"],))
    acct = db.one("SELECT * FROM accounts WHERE customer_id=?", (t["customer_id"],))
    ok = acct["balance"] >= t["amount"]
    return {"ok": ok, "balance": acct["balance"], "reason": None if ok else "Insufficient balance"}


@activity("assess_fraud")
def assess_fraud(inp):
    r = risk.compute_signals(inp["txn_id"])
    th = risk.threshold()
    requires = r["score"] >= th
    with db.tx() as c:
        c.execute("INSERT OR REPLACE INTO assessments VALUES(?,?,?,?,?)",
                  (inp["txn_id"], r["score"], db_json(r), int(requires), db.now()))
        set_status(c, inp["txn_id"], db.one("SELECT status FROM transactions WHERE id=?", (inp["txn_id"],))["status"],
                   risk_score=r["score"])
    return {"score": r["score"], "threshold": th, "requires_approval": requires,
            "top_factors": [f["factor"] for f in r["factors"]]}


@activity("request_approval")
def request_approval(inp):
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO approvals(txn_id,status,risk_score,reasons,requested_at) VALUES(?,?,?,?,?)",
                  (inp["txn_id"], "PENDING", inp["risk"]["score"], db_json(inp["risk"]["top_factors"]), db.now()))
        set_status(c, inp["txn_id"], "AWAITING_APPROVAL")
    return {"approval": "requested", "risk_score": inp["risk"]["score"]}


@activity("record_approval_decision")
def record_approval_decision(inp):
    with db.tx() as c:
        c.execute("UPDATE approvals SET status=?, decided_at=COALESCE(decided_at,?), decided_by=COALESCE(decided_by,?), "
                  "note=COALESCE(note,?) WHERE txn_id=?",
                  ("APPROVED" if inp["approved"] else "REJECTED", db.now(), inp.get("by", "system"),
                   inp.get("note"), inp["txn_id"]))
        set_status(c, inp["txn_id"], "PROCESSING" if inp["approved"] else "REJECTED")
    return {"approved": inp["approved"], "by": inp.get("by", "system")}


@activity("process_payment")
def process_payment(inp):
    """External financial effect. Protected by an idempotency key + UNIQUE constraint, because the
    activity may run more than once (crash after commit but before the result is recorded)."""
    txn = inp["txn_id"]
    key = f"idem-{txn}"
    with db.tx() as c:
        t = c.execute("SELECT * FROM transactions WHERE id=?", (txn,)).fetchone()
        existing = c.execute("SELECT * FROM payments WHERE idempotency_key=?", (key,)).fetchone()
        if existing:
            c.execute("INSERT INTO payment_attempts(idempotency_key,txn_id,outcome,at,boot_id) VALUES(?,?,?,?,?)",
                      (key, txn, "DUPLICATE_SUPPRESSED", db.now(), BOOT_ID))
            result = {"provider_ref": existing["provider_ref"], "idempotency_key": key, "duplicate_suppressed": True}
        else:
            ref = "PSP-" + hashlib.sha1(key.encode()).hexdigest()[:10].upper()
            bal = c.execute("UPDATE accounts SET balance=balance-? WHERE customer_id=? AND balance>=?",
                            (t["amount"], t["customer_id"], t["amount"])).rowcount
            if not bal:
                raise ValueError("Insufficient balance at execution time")
            c.execute("INSERT INTO payments(idempotency_key,txn_id,amount,provider_ref,executed_at,boot_id) VALUES(?,?,?,?,?,?)",
                      (key, txn, t["amount"], ref, db.now(), BOOT_ID))
            c.execute("INSERT INTO payment_attempts(idempotency_key,txn_id,outcome,at,boot_id) VALUES(?,?,?,?,?)",
                      (key, txn, "EXECUTED", db.now(), BOOT_ID))
            set_status(c, txn, "PAID")
            result = {"provider_ref": ref, "idempotency_key": key, "duplicate_suppressed": False}
    # Crash window: payment is committed, but the workflow has not yet recorded this activity as done.
    maybe_inject(txn, "after_payment_commit")
    return result


@activity("update_ledger")
def update_ledger(inp):
    txn = inp["txn_id"]
    t = db.one("SELECT * FROM transactions WHERE id=?", (txn,))
    inserted = 0
    with db.tx() as c:
        for entry, who in (("DEBIT", t["customer_id"]), ("CREDIT", t["beneficiary"])):
            inserted += c.execute("INSERT OR IGNORE INTO ledger(txn_id,entry_type,customer_id,amount,payment_ref,created_at) "
                                  "VALUES(?,?,?,?,?,?)", (txn, entry, who, t["amount"], inp["payment"]["provider_ref"], db.now())).rowcount
        set_status(c, txn, "LEDGER_UPDATED")
    return {"entries_written": inserted, "entries_total": 2}


@activity("notify")
def notify(inp):
    t = db.one("SELECT * FROM transactions WHERE id=?", (inp["txn_id"],))
    with db.tx() as c:
        c.execute("INSERT OR IGNORE INTO notifications(txn_id,message,created_at) VALUES(?,?,?)",
                  (t["id"], f"[simulated SMS/email] Payment of ₹{t['amount']:,.0f} to {t['beneficiary']} succeeded.", db.now()))
    return {"sent": True, "channel": "simulated"}


@activity("generate_report")
def generate_report(inp):
    txn = inp["txn_id"]
    pays = db.rows("SELECT * FROM payments WHERE txn_id=?", (txn,))
    attempts = db.rows("SELECT outcome FROM payment_attempts WHERE txn_id=?", (txn,))
    boots = [r["boot_id"] for r in db.rows("SELECT DISTINCT boot_id FROM audit_events WHERE txn_id=? AND source='activity' AND id>=?", (txn, db.run_start_id(txn)))]
    led = db.rows("SELECT entry_type FROM ledger WHERE txn_id=?", (txn,))
    report = {
        "transaction": txn, "workflow_id": inp.get("workflow_id"),
        "payments_executed": len(pays), "payment_attempts": len(attempts),
        "duplicate_payments_suppressed": sum(a["outcome"] == "DUPLICATE_SUPPRESSED" for a in attempts),
        "ledger_entries": [l["entry_type"] for l in led],
        "worker_processes_involved": boots, "recovered_across_restart": len(boots) > 1,
        "payment_ref": pays[0]["provider_ref"] if pays else None,
    }
    with db.tx() as c:
        set_status(c, txn, "COMPLETED", report=db_json(report))
    return report


@activity("finalize_failed")
def finalize_failed(inp):
    with db.tx() as c:
        set_status(c, inp["txn_id"], inp.get("status", "FAILED"), report=db_json({"reason": inp.get("reason")}))
    return {"status": inp.get("status", "FAILED"), "reason": inp.get("reason")}


def db_json(o):
    import json
    return json.dumps(o, default=str)


# ----------------------------------------------------------------------------------------------
# Orchestrator
# ----------------------------------------------------------------------------------------------
@wfr.workflow(name="payment_workflow")
def payment_workflow(ctx: wf.DaprWorkflowContext, inp: dict):
    txn = inp["txn_id"]
    base = {"txn_id": txn, "workflow_id": ctx.instance_id}

    def log(event, **detail):
        if not ctx.is_replaying:
            db.audit(txn, "workflow", event, detail=detail or None)

    def call(name, **extra):
        log("schedule_activity", activity=name)
        return ctx.call_activity(name, input={**base, **extra}, retry_policy=RETRY)

    log("workflow_running", instance_id=ctx.instance_id)
    try:
        cust = yield call("validate_customer")
        if not cust["ok"]:
            return (yield call("finalize_failed", status="FAILED", reason=cust["reason"]))

        # Independent checks run in parallel (fan-out / fan-in).
        bal, rsk = yield wf.when_all([call("check_balance"), call("assess_fraud")])
        if not bal["ok"]:
            return (yield call("finalize_failed", status="FAILED", reason=bal["reason"]))

        if rsk["requires_approval"]:
            yield call("request_approval", risk=rsk)
            log("waiting_for_human_approval", risk_score=rsk["score"], threshold=rsk["threshold"])
            approval = ctx.wait_for_external_event("approval_decision")
            timeout = ctx.create_timer(timedelta(seconds=APPROVAL_TIMEOUT_SECONDS))
            winner = yield wf.when_any([approval, timeout])
            if winner == approval:
                decision = approval.get_result()
            else:
                decision = {"approved": False, "by": "system", "note": "Approval timed out"}
            yield call("record_approval_decision", **decision)
            if not decision["approved"]:
                return (yield call("finalize_failed", status="REJECTED", reason=decision.get("note") or "Rejected by operator"))

        # Sequential, state-changing section.
        pay = yield call("process_payment")
        led = yield call("update_ledger", payment=pay)
        yield call("notify")
        report = yield call("generate_report")
        log("workflow_completed")
        return {"status": "COMPLETED", "payment": pay, "ledger": led, "report": report}
    except Exception as e:  # activity failed after all retries
        log("workflow_failed", error=str(e))
        return (yield call("finalize_failed", status="FAILED", reason=f"Activity failed after retries: {e}"))
