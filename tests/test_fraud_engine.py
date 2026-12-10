from __future__ import annotations
import json
from pathlib import Path
from typing import Any

try:
    from app.models import CompiledRuleset, compiled_ruleset_from_dict
    from app.fraud_engine import FEATURE_SPECS, MISSING, NightWatchEngine
except ImportError:
    from models import CompiledRuleset, compiled_ruleset_from_dict
    from fraud_engine import FEATURE_SPECS, MISSING, NightWatchEngine


def _base_config(hold_cap: int = 5, accounts: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "night_start": "2026-12-10T22:00:00+06:00",
        "night_end": "2026-12-11T04:00:00+06:00",
        "hold_capacity_per_hour": hold_cap,
        "gap_timeout_ms": 1500,
        "accounts": accounts
        if accounts is not None
        else [
            {"account_id": "A-1", "customer_id": "C-1", "balance": 10000},
            {"account_id": "A-2", "customer_id": "C-2", "balance": 5000},
        ],
    }


def _customer(cid: str = "C-1", home_geo: str = "Dhaka", avg_out: int = 20000) -> dict[str, Any]:
    return {
        "id": cid,
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 500,
        "last_active_days": 1,
        "avg_monthly_out": avg_out,
        "home_geo": home_geo,
    }


def _transfer(
    sid: str,
    seq: int,
    ts: str,
    amount: int,
    acc_id: str = "A-1",
    cid: str = "C-1",
    rail: str = "NPSB",
    cp_acc: str = "X-1",
    first_seen: str | None = None,
    geo: str = "Dhaka",
    memo: str | None = None,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "session_id": sid,
        "seq": seq,
        "type": "TRANSFER",
        "ts": ts,
        "received_at": ts,
        "customer": _customer(cid=cid),
        "account_id": acc_id,
        "amount": amount,
        "rail": rail,
        "device_id": "D-1",
        "geo": geo,
        "counterparty": {
            "account_id": cp_acc,
            "bank": "Byte City" if rail == "INTERNAL" else "Other Bank",
            "name": "Payee",
            "first_seen": first_seen,
        },
    }
    if memo is not None:
        ev["memo"] = memo
    return ev


def _find_night0_path() -> Path:
    here = Path(__file__).resolve().parent
    candidates = [
        here / "Night_Watch_Night_0.json",
        here.parent / "Night_Watch_Night_0.json",
        here.parent / "problem_set" / "Night_Watch_Night_0.json",
        here / "fixtures" / "Night_Watch_Night_0.json",
        here.parent / "fixtures" / "Night_Watch_Night_0.json",
        Path.cwd() / "Night_Watch_Night_0.json",
        Path.cwd() / "problem_set" / "Night_Watch_Night_0.json",
    ]
    for path in candidates:
        if path.exists():
            return path
    raise FileNotFoundError("Could not locate Night_Watch_Night_0.json fixture")


# 1. Public interface contract: init_session, update_rules, process_event, has_session, is_known_account
def test_public_interfaces_and_failed_compilation_default():
    eng = NightWatchEngine()
    assert eng.has_session("S-1") is False
    assert eng.is_known_account("S-1", "A-1") is False

    # Failed SESSION_START compilation (compiled_rules=None) must preserve config.rules.default with no rules
    cfg = _base_config()
    cfg["rules"] = {"version": "R-BAD", "default": {"decision": "HOLD", "reason": "NONE"}}
    state = eng.init_session("S-1", cfg, compiled_rules=None)
    assert eng.has_session("S-1") is True
    assert eng.is_known_account("S-1", "A-1") is True
    assert eng.is_known_account("S-1", "A-999") is False
    assert isinstance(state.ruleset, CompiledRuleset)
    assert state.ruleset.default.decision == "HOLD"
    assert state.ruleset.rules == []

    # First money-out hits default HOLD
    r2 = eng.process_event("S-1", _transfer("S-1", 2, "2026-12-10T22:05:00+06:00", 1000))
    assert r2["decision"] == "HOLD" and r2["reason_codes"] == ["NONE"] and r2["balance_after"] == 9000

    # update_rules replaces active ruleset cleanly
    new_rs = compiled_ruleset_from_dict({
        "version": "R-2",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [],
    })
    eng.update_rules("S-1", new_rs)
    r3 = eng.process_event("S-1", _transfer("S-1", 3, "2026-12-10T22:10:00+06:00", 1000))
    assert r3["decision"] == "APPROVE" and r3["balance_after"] == 8000

    # process_event must reject SESSION_START, RULES_UPDATE, and unknown sessions
    for bad_type in ("SESSION_START", "RULES_UPDATE"):
        raised = False
        try:
            eng.process_event("S-1", {"session_id": "S-1", "seq": 4, "type": bad_type, "ts": "2026-12-10T22:15:00+06:00"})
        except ValueError:
            raised = True
        assert raised, f"Expected ValueError for {bad_type}"

    raised_key = False
    try:
        eng.process_event("S-UNKNOWN", _transfer("S-UNKNOWN", 2, "2026-12-10T22:15:00+06:00", 100))
    except KeyError:
        raised_key = True
    assert raised_key


# 2. APPROVE, HOLD, and DECLINE balance effects
def test_approve_hold_decline_balance_effects():
    eng = NightWatchEngine()
    rs = compiled_ruleset_from_dict({
        "version": "R-BAL",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-DECLINE",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gte", "value": 5000},
                "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
                "stop": True,
            },
            {
                "id": "R-HOLD",
                "priority": 20,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gte", "value": 2000},
                "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False},
                "stop": True,
            },
        ],
    })
    eng.init_session("S-BAL", _base_config(), rs)

    # APPROVE debits 1000 -> 9000
    r2 = eng.process_event("S-BAL", _transfer("S-BAL", 2, "2026-12-10T22:05:00+06:00", 1000))
    assert r2["decision"] == "APPROVE" and r2["balance_after"] == 9000

    # HOLD reserves 3000 -> 6000
    r3 = eng.process_event("S-BAL", _transfer("S-BAL", 3, "2026-12-10T22:10:00+06:00", 3000))
    assert r3["decision"] == "HOLD" and r3["balance_after"] == 6000

    # DECLINE changes nothing -> still 6000
    r4 = eng.process_event("S-BAL", _transfer("S-BAL", 4, "2026-12-10T22:15:00+06:00", 5500))
    assert r4["decision"] == "DECLINE" and r4["balance_after"] == 6000 and r4["actions"] == []


# 3. Insufficient funds & frozen account pipeline precedence (Step 2 before Step 3 before Step 4)
def test_insufficient_funds_and_frozen_accounts():
    eng = NightWatchEngine()
    rs = compiled_ruleset_from_dict({
        "version": "R-FREEZE",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-FRZ",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "eq", "value": 1000},
                "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
                "stop": True,
            }
        ],
    })
    eng.init_session("S-FRZ", _base_config(), rs)

    # Step 3: Insufficient funds before rules (balance 10000 < 20000)
    r2 = eng.process_event("S-FRZ", _transfer("S-FRZ", 2, "2026-12-10T22:05:00+06:00", 20000))
    assert r2["decision"] == "DECLINE"
    assert r2["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert r2["matched_rules"] == []
    assert r2["actions"] == []
    assert r2["balance_after"] == 10000
    assert "facts" not in r2

    # Trigger qualifying DECLINE with freeze=True -> freezes A-1
    r3 = eng.process_event("S-FRZ", _transfer("S-FRZ", 3, "2026-12-10T22:10:00+06:00", 1000))
    assert r3["decision"] == "DECLINE"
    assert r3["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert "A-1" in eng.sessions["S-FRZ"].frozen_accounts

    # Step 2 beats Step 3: frozen account + insufficient funds must report ACCOUNT_FROZEN
    r4 = eng.process_event("S-FRZ", _transfer("S-FRZ", 4, "2026-12-10T22:15:00+06:00", 999999))
    assert r4["decision"] == "DECLINE"
    assert r4["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert r4["matched_rules"] == []
    assert r4["actions"] == []
    assert r4["balance_after"] == 10000
    assert "facts" not in r4


# 4. Account freezing ONLY after a qualifying DECLINE
def test_freeze_only_on_qualifying_decline():
    eng = NightWatchEngine()
    rs = compiled_ruleset_from_dict({
        "version": "R-FCHECK",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-NO-FREEZE",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "eq", "value": 500},
                "then": {"decision": "DECLINE", "reason": "CARD_TESTING", "freeze": False},
                "stop": True,
            },
            {
                "id": "R-HOLD-RULE",
                "priority": 20,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "eq", "value": 600},
                "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
                "stop": True,
            },
        ],
    })
    eng.init_session("S-FC", _base_config(), rs)

    r2 = eng.process_event("S-FC", _transfer("S-FC", 2, "2026-12-10T22:05:00+06:00", 500))
    assert r2["decision"] == "DECLINE" and r2["actions"] == []
    assert "A-1" not in eng.sessions["S-FC"].frozen_accounts

    r3 = eng.process_event("S-FC", _transfer("S-FC", 3, "2026-12-10T22:10:00+06:00", 600))
    assert r3["decision"] == "HOLD" and r3["actions"] == []
    assert "A-1" not in eng.sessions["S-FC"].frozen_accounts


# 5. HOLD capacity per Dhaka hour (overflow, no mid-hour refill after verdict, next-hour reset, zero cap)
def test_hold_capacity_per_dhaka_hour():
    eng = NightWatchEngine()
    rs = compiled_ruleset_from_dict({
        "version": "R-CAP",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-H",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gte", "value": 100},
                "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
                "stop": True,
            }
        ],
    })
    eng.init_session("S-CAP", _base_config(hold_cap=1), rs)

    # First HOLD in hour 22 succeeds (uses capacity 1/1)
    r2 = eng.process_event("S-CAP", _transfer("S-CAP", 2, "2026-12-10T22:10:00+06:00", 1000))
    assert r2["decision"] == "HOLD" and r2["reason_codes"] == ["ACCOUNT_TAKEOVER"] and r2["balance_after"] == 9000

    # Resolve the hold via ANALYST_VERDICT -> capacity MUST NOT return in hour 22
    eng.process_event("S-CAP", {
        "session_id": "S-CAP", "seq": 3, "type": "ANALYST_VERDICT",
        "ts": "2026-12-10T22:20:00+06:00", "ref_seq": 2, "verdict": "FRAUD",
    })
    assert eng.sessions["S-CAP"].balances["A-1"] == 10000

    # Second HOLD in hour 22 overflows -> APPROVE + HOLD_CAPACITY_EXCEEDED, matched_rules preserved
    r4 = eng.process_event("S-CAP", _transfer("S-CAP", 4, "2026-12-10T22:59:59+06:00", 1000))
    assert r4["decision"] == "APPROVE"
    assert r4["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert r4["matched_rules"] == ["R-H"]
    assert r4["balance_after"] == 9000

    # Next Dhaka hour (23:00:00+06:00) has fresh capacity -> HOLD succeeds again
    r5 = eng.process_event("S-CAP", _transfer("S-CAP", 5, "2026-12-10T23:00:00+06:00", 1000))
    assert r5["decision"] == "HOLD" and r5["reason_codes"] == ["ACCOUNT_TAKEOVER"] and r5["balance_after"] == 8000

    # Zero capacity per hour immediately overflows on first HOLD
    eng.init_session("S-CAP0", _base_config(hold_cap=0), rs)
    r0 = eng.process_event("S-CAP0", _transfer("S-CAP0", 2, "2026-12-10T22:05:00+06:00", 500))
    assert r0["decision"] == "APPROVE" and r0["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]


# 6. SALARY_CREDIT and REMITTANCE_IN (including into frozen accounts, bypassing rules)
def test_salary_credit_and_remittance_in():
    eng = NightWatchEngine()
    rs = compiled_ruleset_from_dict({
        "version": "R-IN",
        "default": {"decision": "DECLINE", "reason": "NONE"},
        "rules": [],
    })
    eng.init_session("S-IN", _base_config(), rs)
    eng.sessions["S-IN"].frozen_accounts.add("A-1")

    r2 = eng.process_event("S-IN", {
        "session_id": "S-IN", "seq": 2, "type": "SALARY_CREDIT",
        "ts": "2026-12-10T22:05:00+06:00", "customer": _customer(),
        "account_id": "A-1", "amount": 25000, "source": "ByteCorp",
    })
    assert r2["decision"] == "APPROVE" and r2["reason_codes"] == ["NONE"]
    assert r2["matched_rules"] == [] and r2["actions"] == [] and r2["balance_after"] == 35000

    r3 = eng.process_event("S-IN", {
        "session_id": "S-IN", "seq": 3, "type": "REMITTANCE_IN",
        "ts": "2026-12-10T22:10:00+06:00", "customer": _customer(),
        "account_id": "A-1", "amount": 15000, "source_country": "UAE",
    })
    assert r3["decision"] == "APPROVE" and r3["reason_codes"] == ["NONE"]
    assert r3["balance_after"] == 50000


# 7. INTERNAL transfers (APPROVE, HOLD + LEGIT, HOLD + FRAUD, confirmed-fraud internal payee)
def test_internal_transfers_and_analyst_verdicts():
    eng = NightWatchEngine()
    rs = compiled_ruleset_from_dict({
        "version": "R-INT",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-CF",
                "priority": 5,
                "enabled": True,
                "when": {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True},
                "then": {"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": True},
                "stop": True,
            },
            {
                "id": "R-HOLD-2K",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gte", "value": 2000},
                "then": {"decision": "HOLD", "reason": "MULE_ACTIVITY", "freeze": False},
                "stop": True,
            },
        ],
    })
    eng.init_session("S-INT", _base_config(hold_cap=5), rs)

    # 1. Approved INTERNAL transfer credits A-2 immediately (A-1: 10000->9000, A-2: 5000->6000)
    r2 = eng.process_event("S-INT", _transfer("S-INT", 2, "2026-12-10T22:05:00+06:00", 1000, rail="INTERNAL", cp_acc="A-2"))
    assert r2["decision"] == "APPROVE" and r2["balance_after"] == 9000
    assert eng.sessions["S-INT"].balances["A-2"] == 6000

    # 2. Held INTERNAL transfer reserves from A-1 (9000->7000) and does NOT credit A-2 yet
    r3 = eng.process_event("S-INT", _transfer("S-INT", 3, "2026-12-10T22:10:00+06:00", 2000, rail="INTERNAL", cp_acc="A-2"))
    assert r3["decision"] == "HOLD" and r3["balance_after"] == 7000
    assert eng.sessions["S-INT"].balances["A-2"] == 6000

    # 3. LEGIT verdict captures hold and credits A-2 (6000->8000)
    v4 = eng.process_event("S-INT", {
        "session_id": "S-INT", "seq": 4, "type": "ANALYST_VERDICT",
        "ts": "2026-12-10T22:15:00+06:00", "ref_seq": 3, "verdict": "LEGIT",
    })
    assert v4 == {"decision": "ACK", "reason_codes": ["NONE"], "matched_rules": [], "actions": []}
    assert eng.sessions["S-INT"].balances["A-1"] == 7000
    assert eng.sessions["S-INT"].balances["A-2"] == 8000

    # 4. Second held INTERNAL transfer (7000->4000), then FRAUD verdict refunds A-1 (4000->7000),
    # does NOT credit A-2, AND marks A-2 as confirmed_fraud
    r5 = eng.process_event("S-INT", _transfer("S-INT", 5, "2026-12-10T22:20:00+06:00", 3000, rail="INTERNAL", cp_acc="A-2"))
    assert r5["decision"] == "HOLD" and r5["balance_after"] == 4000
    eng.process_event("S-INT", {
        "session_id": "S-INT", "seq": 6, "type": "ANALYST_VERDICT",
        "ts": "2026-12-10T22:25:00+06:00", "ref_seq": 5, "verdict": "FRAUD",
    })
    assert eng.sessions["S-INT"].balances["A-1"] == 7000
    assert eng.sessions["S-INT"].balances["A-2"] == 8000
    assert "A-2" in eng.sessions["S-INT"].confirmed_fraud_payees

    # 5. Subsequent transfer to A-2 sees counterparty.confirmed_fraud == True -> DECLINE + FREEZE
    r7 = eng.process_event("S-INT", _transfer("S-INT", 7, "2026-12-10T22:30:00+06:00", 500, rail="INTERNAL", cp_acc="A-2"))
    assert r7["decision"] == "DECLINE"
    assert r7["matched_rules"] == ["R-CF"]
    assert r7["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert r7["facts"] == {"counterparty.confirmed_fraud": True}


# 8. Repeated / duplicate verdicts & verdicts on non-held / non-existent / non-money events
def test_repeated_and_edge_analyst_verdicts():
    eng = NightWatchEngine()
    rs = compiled_ruleset_from_dict({
        "version": "R-V",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-H",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gte", "value": 2000},
                "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
                "stop": True,
            }
        ],
    })
    eng.init_session("S-V", _base_config(hold_cap=5), rs)

    # Approved transfer at seq 2 (to X-APPROVED)
    eng.process_event("S-V", _transfer("S-V", 2, "2026-12-10T22:05:00+06:00", 500, cp_acc="X-APPROVED"))
    # Held internal transfer at seq 3 (to A-2)
    eng.process_event("S-V", _transfer("S-V", 3, "2026-12-10T22:10:00+06:00", 2000, rail="INTERNAL", cp_acc="A-2"))
    # Non-money event at seq 4
    eng.process_event("S-V", {
        "session_id": "S-V", "seq": 4, "type": "LOGIN", "ts": "2026-12-10T22:12:00+06:00",
        "customer": _customer(), "device_id": "D-1", "geo": "Dhaka", "success": True,
    })

    # FRAUD verdict on APPROVED seq 2: no balance refund, BUT marks X-APPROVED as confirmed_fraud
    eng.process_event("S-V", {
        "session_id": "S-V", "seq": 5, "type": "ANALYST_VERDICT",
        "ts": "2026-12-10T22:15:00+06:00", "ref_seq": 2, "verdict": "FRAUD",
    })
    assert eng.sessions["S-V"].balances["A-1"] == 7500
    assert "X-APPROVED" in eng.sessions["S-V"].confirmed_fraud_payees

    # FRAUD verdict on held seq 3 refunds 2000 -> 9500
    eng.process_event("S-V", {
        "session_id": "S-V", "seq": 6, "type": "ANALYST_VERDICT",
        "ts": "2026-12-10T22:16:00+06:00", "ref_seq": 3, "verdict": "FRAUD",
    })
    assert eng.sessions["S-V"].balances["A-1"] == 9500

    # Repeated FRAUD and conflicting LEGIT verdicts on already-resolved seq 3 -> ZERO effect!
    eng.process_event("S-V", {
        "session_id": "S-V", "seq": 7, "type": "ANALYST_VERDICT",
        "ts": "2026-12-10T22:17:00+06:00", "ref_seq": 3, "verdict": "FRAUD",
    })
    eng.process_event("S-V", {
        "session_id": "S-V", "seq": 8, "type": "ANALYST_VERDICT",
        "ts": "2026-12-10T22:18:00+06:00", "ref_seq": 3, "verdict": "LEGIT",
    })
    assert eng.sessions["S-V"].balances["A-1"] == 9500
    assert eng.sessions["S-V"].balances["A-2"] == 5000

    # Verdict on non-money seq 4, missing seq 99, or future seq 500 -> ZERO effect!
    for idx, ref in enumerate((4, 99, 500), start=9):
        res = eng.process_event("S-V", {
            "session_id": "S-V", "seq": idx, "type": "ANALYST_VERDICT",
            "ts": f"2026-12-10T22:{10 + idx}:00+06:00", "ref_seq": ref, "verdict": "FRAUD",
        })
        assert res["decision"] == "ACK"
    assert eng.sessions["S-V"].balances["A-1"] == 9500


# 9. Session isolation (balances, freezes, hold capacity, confirmed_fraud, history, rulesets)
def test_session_isolation():
    eng = NightWatchEngine()
    rs_strict = compiled_ruleset_from_dict({
        "version": "R-STRICT",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-1",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
                "stop": True,
            }
        ],
    })
    eng.init_session("S-ISO-A", _base_config(hold_cap=1), rs_strict)
    eng.init_session("S-ISO-B", _base_config(hold_cap=1), rs_strict)

    # Trigger SIM_SWAP + freeze + confirmed_fraud in S-ISO-A ONLY
    eng.process_event("S-ISO-A", {
        "session_id": "S-ISO-A", "seq": 2, "type": "SIM_SWAP",
        "ts": "2026-12-10T22:05:00+06:00", "customer": _customer(),
    })
    r_a = eng.process_event("S-ISO-A", _transfer("S-ISO-A", 3, "2026-12-10T22:10:00+06:00", 1000, cp_acc="X-BAD"))
    assert r_a["decision"] == "DECLINE" and r_a["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    eng.process_event("S-ISO-A", {
        "session_id": "S-ISO-A", "seq": 4, "type": "ANALYST_VERDICT",
        "ts": "2026-12-10T22:12:00+06:00", "ref_seq": 3, "verdict": "FRAUD",
    })

    # S-ISO-B with identical A-1 / C-1 / X-BAD must be completely unaffected
    r_b = eng.process_event("S-ISO-B", _transfer("S-ISO-B", 2, "2026-12-10T22:10:00+06:00", 1000, cp_acc="X-BAD"))
    assert r_b["decision"] == "APPROVE"
    assert r_b["balance_after"] == 9000
    assert r_b["facts"] == {"f.mins_since_sim_swap": None}
    assert "A-1" not in eng.sessions["S-ISO-B"].frozen_accounts
    assert "X-BAD" not in eng.sessions["S-ISO-B"].confirmed_fraud_payees


# 10. Rule language semantics: strict types, missing facts, NFC Bangla, priority/id sort, stop, multi-rule precedence
def test_rule_semantics_and_strict_typing():
    eng = NightWatchEngine()
    rs = compiled_ruleset_from_dict({
        "version": "R-SEM",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            # Disabled rule must be skipped and its fact excluded from facts output
            {
                "id": "R-OFF",
                "priority": 1,
                "enabled": False,
                "when": {"fact": "f.bills_20m", "op": "gte", "value": 0},
                "then": {"decision": "DECLINE", "reason": "CARD_TESTING", "freeze": True},
                "stop": True,
            },
            # Priority 10 tie-break: R-B runs AFTER R-A; stop=False allows R-C to run
            {
                "id": "R-B",
                "priority": 10,
                "enabled": True,
                "when": {
                    "all": [
                        {"not": {"fact": "counterparty.is_new", "op": "eq", "value": 1}},  # bool != int -> False -> not -> True
                        {"fact": "event.memo", "op": "contains_any", "value": ["বোনাস"]},
                    ]
                },
                "then": {"decision": "HOLD", "reason": "SOCIAL_ENGINEERING_SCAM", "freeze": False},
                "stop": False,
            },
            {
                "id": "R-A",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "f.nonexistent_feature", "op": "not_in", "value": [1, 2]},  # missing -> False even on not_in!
                "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
                "stop": True,
            },
            # Priority 20: also matches with DECLINE (strictest wins over HOLD), freeze=False
            {
                "id": "R-C",
                "priority": 20,
                "enabled": True,
                "when": {"all": []},  # empty all is True
                "then": {"decision": "DECLINE", "reason": "MULE_ACTIVITY", "freeze": False},
                "stop": True,
            },
            # Priority 30: skipped because R-C has stop=True
            {
                "id": "R-D",
                "priority": 30,
                "enabled": True,
                "when": {"not": {"any": []}},  # empty any is False -> not -> True
                "then": {"decision": "DECLINE", "reason": "DORMANT_REACTIVATION", "freeze": True},
                "stop": False,
            },
        ],
    })
    eng.init_session("S-SEM", _base_config(), rs)
    r = eng.process_event("S-SEM", _transfer("S-SEM", 2, "2026-12-10T22:15:00+06:00", 500, memo="urgent বোনাস"))
    assert r["decision"] == "DECLINE"
    assert r["matched_rules"] == ["R-B", "R-C"]
    assert r["reason_codes"] == ["SOCIAL_ENGINEERING_SCAM", "MULE_ACTIVITY"]
    assert r["actions"] == []  # R-D was stopped by R-C so freeze stays False
    assert r["facts"] == {"counterparty.is_new": True}


# 11. Built-in facts scoping (including extra unlisted geo field on CARD_TXN) & all 49 features check
def test_builtin_facts_and_all_49_features():
    assert len(FEATURE_SPECS) == 49
    eng = NightWatchEngine()
    s = eng.init_session("S-FEAT", _base_config())

    # CARD_TXN with stray unlisted 'geo' field must still yield MISSING for txn.geo_is_home
    card_ev = {
        "session_id": "S-FEAT", "seq": 2, "type": "CARD_TXN", "ts": "2026-12-10T22:10:00+06:00",
        "customer": _customer(), "account_id": "A-1", "amount": 50, "card_id": "CARD-1",
        "merchant": {"id": "M-1", "category": "GROCERY", "country": "BD"}, "entry_mode": "ONLINE",
        "geo": "Dhaka",
    }
    assert eng._compute_builtin_fact(s, card_ev, "txn.geo_is_home") is MISSING
    assert eng._compute_builtin_fact(s, card_ev, "txn.hour") == 22
    assert eng._compute_builtin_fact(s, card_ev, "counterparty.is_new") is MISSING

    # Inclusive vs exclusive feature check
    assert eng._compute_feature(s, card_ev, "f.card_max_120m") == 50
    assert eng._compute_feature(s, card_ev, "f.card_max_30m") is MISSING
    assert eng._compute_feature(s, card_ev, "f.small_card_10m") == 0

    eng.process_event("S-FEAT", card_ev)
    card_ev2 = dict(card_ev, seq=3, ts="2026-12-10T22:20:00+06:00", amount=200)
    # Boundary [t - 10m, t] includes both endpoints (22:10 is exactly 10m before 22:20)
    assert eng._compute_feature(s, card_ev2, "f.small_card_10m") == 1
    assert eng._compute_feature(s, card_ev2, "f.card_max_30m") == 50
    assert eng._compute_feature(s, card_ev2, "f.card_max_120m") == 200


# 12. Engine processes strictly in API-supplied order with no internal locks
def test_no_internal_locks_and_mid_night_rule_lookback():
    eng = NightWatchEngine()
    assert not hasattr(eng, "_lock") and not hasattr(eng, "locks")
    eng.init_session("S-SEQ", _base_config())

    # Earlier failed login before RULES_UPDATE
    eng.process_event("S-SEQ", {
        "session_id": "S-SEQ", "seq": 2, "type": "LOGIN", "ts": "2026-12-10T22:05:00+06:00",
        "customer": _customer(), "device_id": "D-1", "geo": "Dhaka", "success": False,
    })

    # Mid-night RULES_UPDATE introduces a rule reading f.failed_logins_30m
    rs2 = compiled_ruleset_from_dict({
        "version": "R-MID",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-FAIL",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "f.failed_logins_30m", "op": "gte", "value": 1},
                "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
                "stop": True,
            }
        ],
    })
    eng.update_rules("S-SEQ", rs2)
    r3 = eng.process_event("S-SEQ", _transfer("S-SEQ", 4, "2026-12-10T22:20:00+06:00", 500))
    assert r3["decision"] == "HOLD" and r3["facts"] == {"f.failed_logins_30m": 1}


# 13. Official Night 0 fixture end-to-end verification (all 7 deliveries)
def test_night_0_fixture_end_to_end():
    data = json.loads(_find_night0_path().read_text(encoding="utf-8"))

    compiled_r1 = compiled_ruleset_from_dict({
        "version": "R-1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-ATO-02",
                "priority": 10,
                "enabled": True,
                "when": {
                    "all": [
                        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                        {"fact": "counterparty.is_new", "op": "eq", "value": True},
                        {
                            "any": [
                                {"fact": "event.amount", "op": "gte", "value": 50000},
                                {"fact": "f.out_count_10m", "op": "gte", "value": 1},
                            ]
                        },
                    ]
                },
                "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
                "stop": True,
            }
        ],
    })

    compiled_r2 = compiled_ruleset_from_dict({
        "version": "R-2",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-ATO-02",
                "priority": 10,
                "enabled": True,
                "when": {
                    "all": [
                        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                        {"fact": "counterparty.is_new", "op": "eq", "value": True},
                        {
                            "any": [
                                {"fact": "event.amount", "op": "gte", "value": 50000},
                                {"fact": "f.out_count_10m", "op": "gte", "value": 1},
                            ]
                        },
                    ]
                },
                "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": True},
                "stop": True,
            },
            {
                "id": "R-ATO-03",
                "priority": 20,
                "enabled": True,
                "when": {
                    "all": [
                        {"fact": "f.failed_logins_45m", "op": "gte", "value": 2},
                        {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60},
                    ]
                },
                "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
                "stop": False,
            },
        ],
    })

    eng = NightWatchEngine()
    for item in data["deliveries"]:
        ev = item["event"]
        expected = item["body"]
        sid = ev["session_id"]
        ev_type = ev["type"]

        if ev_type == "SESSION_START":
            eng.init_session(sid, ev["config"], compiled_r1)
            actual = eng._ack_response()
        elif ev_type == "RULES_UPDATE":
            eng.update_rules(sid, compiled_r2)
            actual = eng._ack_response()
        else:
            actual = eng.process_event(sid, ev)

        for key in ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "facts"):
            if key in expected:
                assert actual.get(key) == expected[key], (
                    f"seq {ev['seq']} mismatch on {key}: expected {expected[key]!r}, got {actual.get(key)!r}"
                )
        if "explanation" in expected:
            assert isinstance(actual.get("explanation"), str) and len(actual["explanation"]) > 0


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"PASS: {name}")
    print("ALL 13 ENGINE TESTS PASSED 100%")