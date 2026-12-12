"""Risk-investigation agent (AWS Strands Agents SDK).

* mode=bedrock : a real Strands Agent backed by Amazon Bedrock. Output is LLM-generated.
* mode=mock    : NO LLM. Calls the same tools deterministically and templates a report. Labelled as such.

The agent only has READ tools. It cannot pay, approve, reject or raise workflow events.
"""
import json
from datetime import datetime, timezone

from . import db, risk
from .config import AGENT_MODE, AWS_REGION, BEDROCK_MODEL_ID

# ---- read-only tool implementations ----------------------------------------------------------
def _get_transaction(txn_id: str) -> dict:
    t = db.one("SELECT id,customer_id,amount,beneficiary,beneficiary_known,international,description,status,created_at "
               "FROM transactions WHERE id=?", (txn_id,))
    return t or {"error": f"unknown transaction {txn_id}"}


def _get_customer_history(customer_id: str) -> dict:
    h = db.rows("SELECT id,amount,beneficiary,created_at FROM transactions WHERE customer_id=? AND status='SUCCESS' "
                "ORDER BY created_at DESC LIMIT 10", (customer_id,))
    c = db.one("SELECT id,name,status,created_at,country FROM customers WHERE id=?", (customer_id,))
    return {"customer": c, "recent_successful_transactions": h}


def _get_risk_signals(txn_id: str) -> dict:
    return risk.compute_signals(txn_id)


SYSTEM_PROMPT = (
    "You are a financial-risk investigator for a SIMULATED payments sandbox. Use the tools to retrieve the "
    "transaction, the customer's history and the computed risk signals. Cite concrete numbers as evidence. "
    "End with a line 'RECOMMENDATION: HUMAN_REVIEW_REQUIRED' or 'RECOMMENDATION: NO_ADDITIONAL_REVIEW' "
    "and a one-sentence rationale. You have no ability to approve, reject or execute payments; you only advise."
)


def _bedrock_investigate(txn_id: str, prompt: str) -> dict:
    from strands import Agent, tool
    from strands.models import BedrockModel

    @tool
    def get_transaction(txn_id: str) -> dict:
        """Fetch a transaction's details by id (e.g. TXN-2026-001)."""
        return _get_transaction(txn_id)

    @tool
    def get_customer_history(customer_id: str) -> dict:
        """Fetch a customer's profile and most recent successful transactions."""
        return _get_customer_history(customer_id)

    @tool
    def get_risk_signals(txn_id: str) -> dict:
        """Compute deterministic risk signals and a rules-based score for a transaction."""
        return _get_risk_signals(txn_id)

    kwargs = {"region_name": AWS_REGION}
    if BEDROCK_MODEL_ID:
        kwargs["model_id"] = BEDROCK_MODEL_ID
    agent = Agent(model=BedrockModel(**kwargs), tools=[get_transaction, get_customer_history, get_risk_signals],
                  system_prompt=SYSTEM_PROMPT)
    text = str(agent(prompt))
    return {"mode": "bedrock", "model": BEDROCK_MODEL_ID or "strands-default", "llm_generated": True, "text": text}


def _mock_investigate(txn_id: str) -> dict:
    t = _get_transaction(txn_id)
    hist = _get_customer_history(t["customer_id"])
    s = _get_risk_signals(txn_id)
    th = risk.threshold()
    ctx = s["context"]
    needs_review = s["score"] >= 40 or ctx["transactions_24h"] >= 3
    lines = [f"Investigation of {txn_id}: ₹{t['amount']:,.0f} to {t['beneficiary']} by {s['customer_name']}.",
             f"Rules-engine score: {s['score']}/100 (workflow approval threshold: {th})."]
    lines += [f"- {f['factor']}: {f['evidence']} (+{f['points']})" for f in s["factors"]] or ["- No elevated risk factors."]
    lines.append(f"Customer has {ctx['transactions_24h']} successful transactions in 24h and {ctx['transactions_30d']} in 30 days.")
    if s["score"] >= th:
        lines.append("This transaction exceeds the approval threshold; the workflow will pause for a human decision.")
    lines.append("RECOMMENDATION: " + ("HUMAN_REVIEW_REQUIRED" if needs_review else "NO_ADDITIONAL_REVIEW"))
    lines.append("Rationale: " + ("elevated velocity/amount signals warrant a second look even if below the hard threshold."
                                  if needs_review and s["score"] < th else
                                  "signals exceed policy and need an authorised operator." if needs_review else
                                  "signals are consistent with the customer's normal behaviour."))
    return {"mode": "mock", "model": "deterministic-template (no LLM)", "llm_generated": False, "text": "\n".join(lines),
            "tools_called": ["get_transaction", "get_customer_history", "get_risk_signals"],
            "evidence": s["factors"], "history_sample": hist["recent_successful_transactions"][:5]}


def investigate(txn_id: str) -> dict:
    t = _get_transaction(txn_id)
    if "error" in t:
        raise KeyError(txn_id)
    prompt = (f"Investigate transaction {txn_id}. The transaction amount is ₹{t['amount']:,.0f}. The customer has made "
              "several transactions recently. Assess whether this transaction requires additional review.")
    warning = None
    if AGENT_MODE == "bedrock":
        try:
            res = _bedrock_investigate(txn_id, prompt)
            res["evidence"] = _get_risk_signals(txn_id)["factors"]
        except Exception as e:  # missing creds, no model access, etc. — never silently pretend it was an LLM
            warning = f"Bedrock call failed ({type(e).__name__}: {e}); fell back to MOCK engine."
            res = _mock_investigate(txn_id)
    else:
        res = _mock_investigate(txn_id)
    res.update({"txn_id": txn_id, "prompt": prompt, "warning": warning,
                "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "authority": "advisory only — cannot approve, reject or execute payments"})
    with db.conn() as c:
        c.execute("INSERT INTO agent_reports(txn_id,mode,model,report,created_at) VALUES(?,?,?,?,?)",
                  (txn_id, res["mode"], res["model"], json.dumps(res, default=str), db.now()))
    return res
