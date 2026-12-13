"""Roles, masking, approvals, and an append-only, hash-chained audit log.

Roles decide what a person can see and do. Masking happens before data leaves the warehouse
(exports, the Excel pack), not in the viewer. A forecast can be approved only by a manager who
did not create it. Every action is a row whose hash covers the previous row, so an edited or
deleted row breaks the chain."""
from __future__ import annotations

import datetime as dt
import hashlib
import json

ROLES = {   # what each role may do; "see_*" decide masking before data leaves the warehouse
    "analyst":        {"prepare": True,  "review": False, "approve": False, "lock": False, "see_payroll_detail": False, "see_bank": False},
    "senior_analyst": {"prepare": True,  "review": True,  "approve": False, "lock": False, "see_payroll_detail": False, "see_bank": False},
    "manager":        {"prepare": True,  "review": True,  "approve": True,  "lock": False, "see_payroll_detail": False, "see_bank": False},
    "budget_owner":   {"prepare": False, "review": False, "approve": False, "lock": False, "see_payroll_detail": False, "see_bank": False},
    "controller":     {"prepare": False, "review": True,  "approve": True,  "lock": True,  "see_payroll_detail": True,  "see_bank": False},
    "hr_payroll":     {"prepare": False, "review": False, "approve": False, "lock": False, "see_payroll_detail": True,  "see_bank": False},
    "treasury":       {"prepare": False, "review": False, "approve": False, "lock": False, "see_payroll_detail": False, "see_bank": True},
    "auditor":        {"prepare": False, "review": False, "approve": False, "lock": False, "see_payroll_detail": True,  "see_bank": False},
    "admin":          {"prepare": False, "review": False, "approve": False, "lock": False, "see_payroll_detail": False, "see_bank": False},
}
# auditor is read-only: every role above without prepare/review/approve/lock can only read.
# admin manages access in production and is deliberately unable to prepare, review, or approve anything.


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
    con.execute("""CREATE TABLE IF NOT EXISTS ops.approvals (object_id VARCHAR, preparer VARCHAR, prepared_at_utc TIMESTAMP,
                   reviewer VARCHAR, reviewed_at_utc TIMESTAMP, approver VARCHAR, approved_at_utc TIMESTAMP, note VARCHAR)""")


def _now():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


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


def _refuse(con, actor, role, action, object_id, reason):
    log(con, actor, role, f"{action}_denied", object_id, {"reason": reason})
    raise Denied(reason)


def record_creation(con, version_id, actor, role):
    if not ROLES[role]["prepare"]:
        raise Denied(f"{role} cannot prepare forecasts")
    _ensure(con)
    con.execute("INSERT INTO ops.approvals VALUES (?, ?, ?, NULL, NULL, NULL, NULL, NULL)", [version_id, actor, _now()])
    log(con, actor, role, "prepare", version_id)


def _row(con, version_id):
    _ensure(con)
    row = con.execute("SELECT preparer, reviewer, approver FROM ops.approvals WHERE object_id = ?", [version_id]).fetchone()
    if row is None:
        raise KeyError(f"{version_id} has no recorded preparer")
    return row


def review(con, version_id, actor, role, note=""):
    """Preparer -> reviewer -> approver: three different people, in that order."""
    preparer, reviewer, _ = _row(con, version_id)
    if not ROLES[role]["review"]:
        _refuse(con, actor, role, "review", version_id, f"{role} cannot review")
    if actor == preparer:
        _refuse(con, actor, role, "review", version_id, "the preparer cannot review their own work")
    if reviewer:
        _refuse(con, actor, role, "review", version_id, f"already reviewed by {reviewer}")
    con.execute("UPDATE ops.approvals SET reviewer = ?, reviewed_at_utc = ?, note = ? WHERE object_id = ?", [actor, _now(), note, version_id])
    con.execute("UPDATE ops.forecast_versions SET status = 'reviewed' WHERE version_id = ?", [version_id])
    log(con, actor, role, "review", version_id, {"note": note})


def approve(con, version_id, actor, role, note=""):
    preparer, reviewer, approver = _row(con, version_id)
    if not ROLES[role]["approve"]:
        _refuse(con, actor, role, "approve", version_id, f"{role} cannot approve")
    if actor == preparer:
        _refuse(con, actor, role, "approve", version_id, "the person who built a forecast cannot approve it")
    if not reviewer:
        _refuse(con, actor, role, "approve", version_id, "not reviewed yet: a reviewer signs off before the approver")
    if actor == reviewer:
        _refuse(con, actor, role, "approve", version_id, "the reviewer cannot also approve")
    if approver:
        _refuse(con, actor, role, "approve", version_id, f"already approved by {approver}")
    con.execute("UPDATE ops.approvals SET approver = ?, approved_at_utc = ? WHERE object_id = ?", [actor, _now(), version_id])
    con.execute("UPDATE ops.forecast_versions SET status = 'approved' WHERE version_id = ?", [version_id])
    log(con, actor, role, "approve", version_id, {"note": note})


def lock_budget(con, version, actor, role):
    """Snapshot a budget version. From then on the warehouse serves the snapshot, whatever later files say."""
    from .models import _budget_hash, apply_budget_lock
    if not ROLES[role]["lock"]:
        _refuse(con, actor, role, "lock_budget", version, f"{role} cannot lock a budget")
    apply_budget_lock(con)                              # make sure the tables exist
    if con.execute("SELECT count(*) FROM ops.budget_lock WHERE version = ?", [version]).fetchone()[0]:
        raise Denied(f"'{version}' is already locked")
    if not con.execute("SELECT count(*) FROM stg.budget WHERE version = ?", [version]).fetchone()[0]:
        raise KeyError(f"no budget rows for '{version}'")
    con.execute("INSERT INTO ops.budget_locked_rows SELECT version, entity, clinic, period, account, amount FROM stg.budget WHERE version = ?", [version])
    h = _budget_hash(con, "ops.budget_locked_rows", version)
    con.execute("INSERT INTO ops.budget_lock VALUES (?, ?, ?, ?)", [version, h, actor, _now()])
    log(con, actor, role, "lock_budget", version, {"rows_hash": h})
    return h
