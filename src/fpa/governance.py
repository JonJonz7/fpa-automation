"""Roles, masking, approvals, and an append-only, hash-chained audit log.

Roles decide what a person can see and do. Masking happens before data leaves the warehouse
(exports, the Excel pack), not in the viewer. A forecast can be approved only by a manager who
did not create it. Every action is a row whose hash covers the previous row, so an edited or
deleted row breaks the chain."""
from __future__ import annotations

import datetime as dt
import hashlib
import json

ROLES = {
    "analyst": {"see_payroll_detail": False, "see_bank": False, "approve": False, "create_forecast": True},
    "manager": {"see_payroll_detail": False, "see_bank": False, "approve": True, "create_forecast": True},
    "controller": {"see_payroll_detail": True, "see_bank": False, "approve": True, "create_forecast": True},
    "treasury": {"see_payroll_detail": False, "see_bank": True, "approve": False, "create_forecast": False},
    "viewer": {"see_payroll_detail": False, "see_bank": False, "approve": False, "create_forecast": False},
}


class Denied(PermissionError):
    pass


def mask_bank(v: str) -> str:
    v = str(v or "")
    return "****" + v[-4:] if len(v) > 4 else "****"


def mask_name(employee_id: str) -> str:
    return "Employee " + hashlib.sha256(employee_id.encode()).hexdigest()[:6]


def masked_rows(rows: list[dict], role: str) -> list[dict]:
    r = ROLES[role]
    out = []
    for row in rows:
        row = dict(row)
        if not r["see_payroll_detail"] and "employee_name" in row:
            row["employee_name"] = mask_name(row.get("employee_id", ""))
            row.pop("bank_last4", None)
        if not r["see_bank"]:
            for k in ("bank_account", "routing", "bank_last4", "old_last4", "new_last4"):
                if k in row:
                    row[k] = mask_bank(row[k])
        out.append(row)
    return out


def _ensure(con):
    con.execute("""CREATE TABLE IF NOT EXISTS ops.audit (seq INTEGER, at_utc TIMESTAMP, actor VARCHAR, role VARCHAR, action VARCHAR,
                   object_id VARCHAR, detail VARCHAR, prev_hash VARCHAR, hash VARCHAR)""")
    con.execute("""CREATE TABLE IF NOT EXISTS ops.approvals (object_id VARCHAR, created_by VARCHAR, approved_by VARCHAR,
                   approved_at_utc TIMESTAMP, note VARCHAR)""")


def log(con, actor, role, action, object_id, detail=None):
    _ensure(con)
    last = con.execute("SELECT seq, hash FROM ops.audit ORDER BY seq DESC LIMIT 1").fetchone()
    seq, prev = (last[0] + 1, last[1]) if last else (1, "genesis")
    at = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, microsecond=0)
    d = json.dumps(detail or {}, sort_keys=True, default=str)
    h = hashlib.sha256(f"{seq}|{at.isoformat()}|{actor}|{role}|{action}|{object_id}|{d}|{prev}".encode()).hexdigest()
    con.execute("INSERT INTO ops.audit VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", [seq, at, actor, role, action, object_id, d, prev, h])
    return h


def verify_chain(con) -> tuple[bool, int | None]:
    _ensure(con)
    prev = "genesis"
    for seq, at, actor, role, action, oid, d, p, h in con.execute("SELECT * FROM ops.audit ORDER BY seq").fetchall():
        calc = hashlib.sha256(f"{seq}|{at.isoformat()}|{actor}|{role}|{action}|{oid}|{d}|{prev}".encode()).hexdigest()
        if p != prev or h != calc:
            return False, seq
        prev = h
    return True, None


def record_creation(con, version_id, actor, role):
    if not ROLES[role]["create_forecast"]:
        raise Denied(f"{role} cannot create forecasts")
    _ensure(con)
    con.execute("INSERT INTO ops.approvals VALUES (?, ?, NULL, NULL, NULL)", [version_id, actor])
    log(con, actor, role, "create_forecast", version_id)


def approve(con, version_id, actor, role, note=""):
    _ensure(con)
    if not ROLES[role]["approve"]:
        log(con, actor, role, "approve_denied", version_id, {"reason": "role"})
        raise Denied(f"{role} cannot approve")
    row = con.execute("SELECT created_by, approved_by FROM ops.approvals WHERE object_id = ?", [version_id]).fetchone()
    if row is None:
        raise KeyError(f"{version_id} has no recorded creator")
    if row[0] == actor:
        log(con, actor, role, "approve_denied", version_id, {"reason": "self-approval"})
        raise Denied("the person who built a forecast cannot approve it")
    if row[1]:
        raise Denied(f"already approved by {row[1]}")
    con.execute("UPDATE ops.approvals SET approved_by = ?, approved_at_utc = ?, note = ? WHERE object_id = ?",
                [actor, dt.datetime.now(dt.timezone.utc).replace(tzinfo=None), note, version_id])
    con.execute("UPDATE ops.forecast_versions SET status = 'approved' WHERE version_id = ?", [version_id])
    log(con, actor, role, "approve", version_id, {"note": note})
