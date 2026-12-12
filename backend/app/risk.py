"""Deterministic risk engine. This is what the workflow uses for the approval gate.
The Strands agent reads the same signals but never decides authorisation."""
from datetime import datetime, timedelta, timezone

from . import db


def _parse(ts):
    return datetime.fromisoformat(ts)


def compute_signals(txn_id: str) -> dict:
    t = db.one("SELECT * FROM transactions WHERE id=?", (txn_id,))
    if not t:
        raise KeyError(txn_id)
    cust = db.one("SELECT * FROM customers WHERE id=?", (t["customer_id"],))
    hist = db.rows("SELECT * FROM transactions WHERE customer_id=? AND id<>? AND status='SUCCESS' ORDER BY created_at DESC",
                   (t["customer_id"], txn_id))
    now = datetime.now(timezone.utc)
    last24 = [h for h in hist if _parse(h["created_at"]) >= now - timedelta(hours=24)]
    last30 = [h for h in hist if _parse(h["created_at"]) >= now - timedelta(days=30)]
    avg = sum(h["amount"] for h in last30) / len(last30) if last30 else 0.0
    age_days = (now - _parse(cust["created_at"])).days
    amount = t["amount"]
    ratio = round(amount / avg, 1) if avg else None

    pts, reasons = 0, []

    def add(p, why, evidence):
        nonlocal pts
        pts += p
        reasons.append({"points": p, "factor": why, "evidence": evidence})

    if ratio is not None and ratio >= 5:
        add(25, "Amount far above customer's norm", f"₹{amount:,.0f} is {ratio}x the 30-day average of ₹{avg:,.0f}")
    elif ratio is not None and ratio >= 3:
        add(15, "Amount above customer's norm", f"₹{amount:,.0f} is {ratio}x the 30-day average of ₹{avg:,.0f}")
    elif ratio is None:
        add(10, "No transaction history to compare against", "0 prior successful transactions in 30 days")
    if amount >= 100000:
        add(30, "Very high absolute amount", f"₹{amount:,.0f} ≥ ₹1,00,000")
    elif amount >= 50000:
        add(20, "High absolute amount", f"₹{amount:,.0f} ≥ ₹50,000")
    if len(last24) >= 5:
        add(25, "Very high velocity", f"{len(last24)} successful transactions in the last 24h")
    elif len(last24) >= 3:
        add(15, "Elevated velocity", f"{len(last24)} successful transactions in the last 24h")
    if not t["beneficiary_known"]:
        add(15, "New beneficiary", f"'{t['beneficiary']}' has never been paid by this customer")
    if age_days < 30:
        add(20, "New customer", f"Account is {age_days} days old")
    if t["international"]:
        add(15, "International transfer", "Cross-border payment")

    return {
        "txn_id": txn_id, "customer_id": t["customer_id"], "customer_name": cust["name"], "amount": amount,
        "beneficiary": t["beneficiary"], "score": min(pts, 100), "factors": reasons,
        "context": {"transactions_24h": len(last24), "transactions_30d": len(last30),
                    "avg_30d": round(avg, 2), "amount_vs_avg": ratio, "account_age_days": age_days,
                    "customer_status": cust["status"], "international": bool(t["international"]),
                    "beneficiary_known": bool(t["beneficiary_known"])},
        "engine": "rules-v1 (deterministic)",
    }


def threshold() -> int:
    return int(db.get_setting("risk_threshold", "70"))
