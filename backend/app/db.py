"""Business database (SQLite). Deliberately separate from workflow state, which lives in
Dapr / Diagrid. Nothing in here is the source of truth for workflow progress."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from .config import BOOT_ID, DB_PATH, RISK_THRESHOLD_DEFAULT


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


@contextmanager
def conn():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=15000")
    try:
        yield c
    finally:
        c.close()


@contextmanager
def tx():
    """Explicit transaction (commits on success, rolls back on error)."""
    with conn() as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            yield c
            c.execute("COMMIT")
        except BaseException:
            c.execute("ROLLBACK")
            raise


SCHEMA = """
CREATE TABLE IF NOT EXISTS customers(
  id TEXT PRIMARY KEY, name TEXT, status TEXT, created_at TEXT, country TEXT);
CREATE TABLE IF NOT EXISTS accounts(
  customer_id TEXT PRIMARY KEY, balance REAL, currency TEXT DEFAULT 'INR');
CREATE TABLE IF NOT EXISTS transactions(
  id TEXT PRIMARY KEY, customer_id TEXT, amount REAL, beneficiary TEXT, beneficiary_known INTEGER,
  international INTEGER DEFAULT 0, description TEXT,
  status TEXT, risk_score INTEGER, workflow_id TEXT, run_seq INTEGER DEFAULT 0,
  created_at TEXT, updated_at TEXT, report TEXT);
-- Payment "provider": UNIQUE idempotency key is what actually prevents a double payment.
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY AUTOINCREMENT, idempotency_key TEXT UNIQUE, txn_id TEXT, amount REAL,
  provider_ref TEXT, executed_at TEXT, boot_id TEXT);
CREATE TABLE IF NOT EXISTS payment_attempts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, idempotency_key TEXT, txn_id TEXT, outcome TEXT, at TEXT, boot_id TEXT);
CREATE TABLE IF NOT EXISTS ledger(
  id INTEGER PRIMARY KEY AUTOINCREMENT, txn_id TEXT, entry_type TEXT, customer_id TEXT, amount REAL,
  payment_ref TEXT, created_at TEXT, UNIQUE(txn_id, entry_type));
CREATE TABLE IF NOT EXISTS audit_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, txn_id TEXT, source TEXT, event TEXT, activity TEXT,
  detail TEXT, boot_id TEXT, pid INTEGER);
CREATE TABLE IF NOT EXISTS crash_plan(
  txn_id TEXT PRIMARY KEY, stage TEXT, mode TEXT, armed_at TEXT);
CREATE TABLE IF NOT EXISTS approvals(
  txn_id TEXT PRIMARY KEY, status TEXT, risk_score INTEGER, reasons TEXT, requested_at TEXT,
  decided_at TEXT, decided_by TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS assessments(
  txn_id TEXT PRIMARY KEY, score INTEGER, signals TEXT, requires_approval INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS agent_reports(
  id INTEGER PRIMARY KEY AUTOINCREMENT, txn_id TEXT, mode TEXT, model TEXT, report TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY AUTOINCREMENT, txn_id TEXT, message TEXT, created_at TEXT, UNIQUE(txn_id));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""


def init_db():
    with conn() as c:
        c.executescript(SCHEMA)
        c.execute("INSERT OR IGNORE INTO settings VALUES('risk_threshold', ?)", (str(RISK_THRESHOLD_DEFAULT),))
        if c.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 0:
            seed(c)


def get_setting(key, default=None):
    with conn() as c:
        r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return r[0] if r else default


def audit(txn_id, source, event, activity=None, detail=None):
    with conn() as c:
        c.execute(
            "INSERT INTO audit_events(ts,txn_id,source,event,activity,detail,boot_id,pid) VALUES(?,?,?,?,?,?,?,?)",
            (now(), txn_id, source, event, activity,
             json.dumps(detail, default=str) if detail is not None else None, BOOT_ID, os.getpid()),
        )


def seed(c):
    """Synthetic data only. No real customers, accounts or money."""
    t0 = datetime.now(timezone.utc)
    iso = lambda dt: dt.isoformat(timespec="milliseconds")
    customers = [
        ("C-1001", "Aarav Mehta", "ACTIVE", iso(t0 - timedelta(days=900)), "IN"),
        ("C-1002", "Priya Nair", "ACTIVE", iso(t0 - timedelta(days=400)), "IN"),
        ("C-1003", "Rohan Gupta", "ACTIVE", iso(t0 - timedelta(days=4)), "IN"),
        ("C-1004", "Meera Iyer", "SUSPENDED", iso(t0 - timedelta(days=700)), "IN"),
    ]
    c.executemany("INSERT INTO customers VALUES(?,?,?,?,?)", customers)
    c.executemany("INSERT INTO accounts VALUES(?,?, 'INR')",
                  [("C-1001", 250000.0), ("C-1002", 12000.0), ("C-1003", 400000.0), ("C-1004", 90000.0)])
    # Recent history for C-1001: 4 transfers within 24h (the "several recent transactions"), 2 older.
    hist = [(f"TXN-2026-H0{i}", "C-1001", amt, "Landlord", 1, 0, "recent transfer", "SUCCESS", 10,
             iso(t0 - timedelta(hours=h)))
            for i, (amt, h) in enumerate([(3200, 2), (4100, 5), (2800, 9), (4500, 18), (3900, 120), (4200, 300)], 1)]
    for h in hist:
        c.execute("INSERT INTO transactions(id,customer_id,amount,beneficiary,beneficiary_known,international,"
                  "description,status,risk_score,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                  (*h, h[-1]))
    new = [
        ("TXN-2026-001", "C-1001", 25000, "Vendor Alpha Pvt Ltd", 1, 0, "Supplier payment"),
        ("TXN-2026-002", "C-1002", 8000, "Rent - Sunrise Apartments", 1, 0, "Monthly rent"),
        ("TXN-2026-003", "C-1003", 90000, "Global Trade FZE", 0, 1, "International wire, new beneficiary"),
        ("TXN-2026-004", "C-1002", 45000, "Electronics Hub", 0, 0, "Exceeds available balance"),
        ("TXN-2026-005", "C-1004", 5000, "Utility Co", 1, 0, "Customer account suspended"),
    ]
    for t in new:
        c.execute("INSERT INTO transactions(id,customer_id,amount,beneficiary,beneficiary_known,international,"
                  "description,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,'CREATED',?,?)",
                  (*t, iso(t0), iso(t0)))


def rows(sql, args=()):
    with conn() as c:
        return [dict(r) for r in c.execute(sql, args).fetchall()]


def one(sql, args=()):
    with conn() as c:
        r = c.execute(sql, args).fetchone()
        return dict(r) if r else None


def run_start_id(txn_id) -> int:
    """Audit-log id where the CURRENT workflow run of a transaction began (reruns reuse the txn id)."""
    r = one("SELECT MAX(id) m FROM audit_events WHERE txn_id=? AND event='payment_request_received'", (txn_id,))
    return (r or {}).get("m") or 0
