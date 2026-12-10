from __future__ import annotations

import json
from pathlib import Path

import pytest

try:
    from app.compiler import (
        ALL_VALID_FACTS,
        MAX_CONDITION_DEPTH,
        CompileError,
        compile_rules,
        compiled_ruleset_to_dict,
        condition_depth,
        fallback_ruleset,
        verify_fact_registries,
    )
    from app.fraud_engine import FEATURE_SPECS, NightWatchEngine
    from app.models import (
        BUILTIN_FACT_KEYWORDS,
        VALID_EVENT_KEYWORDS,
        AllOf,
        AnyOf,
        CompiledRuleset,
        Leaf,
        NotOf,
    )
except ImportError:
    from compiler import (
        ALL_VALID_FACTS,
        MAX_CONDITION_DEPTH,
        CompileError,
        compile_rules,
        compiled_ruleset_to_dict,
        condition_depth,
        fallback_ruleset,
        verify_fact_registries,
    )
    from fraud_engine import FEATURE_SPECS, NightWatchEngine
    from models import (
        BUILTIN_FACT_KEYWORDS,
        VALID_EVENT_KEYWORDS,
        AllOf,
        AnyOf,
        CompiledRuleset,
        Leaf,
        NotOf,
    )


def _find_night0_path() -> Path:
    here = Path(__file__).resolve().parent
    for p in (
        here / "Night_Watch_Night_0.json",
        here.parent / "Night_Watch_Night_0.json",
        here.parent / "problem_set" / "Night_Watch_Night_0.json",
        Path.cwd() / "Night_Watch_Night_0.json",
    ):
        if p.exists():
            return p
    raise FileNotFoundError("Could not locate Night_Watch_Night_0.json")


def test_registry_consistency_and_depth_constant():
    assert MAX_CONDITION_DEPTH == 5
    verify_fact_registries()
    assert len(VALID_EVENT_KEYWORDS) == 36
    assert len(BUILTIN_FACT_KEYWORDS) == 8
    assert len(FEATURE_SPECS) == 49
    assert len(ALL_VALID_FACTS) == 93


def test_official_night_0_r1_and_r2_ast_exact_match():
    data = json.loads(_find_night0_path().read_text(encoding="utf-8"))
    raw_r1 = data["deliveries"][0]["event"]["config"]["rules"]
    raw_r2 = data["deliveries"][4]["event"]["rules"]

    c_r1 = compile_rules(raw_r1)
    c_r2 = compile_rules(raw_r2)

    assert isinstance(c_r1, CompiledRuleset)
    assert isinstance(c_r2, CompiledRuleset)

    expected_ato_02 = {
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

    expected_ato_03 = {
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
    }

    assert compiled_ruleset_to_dict(c_r1)["rules"] == [expected_ato_02]
    assert compiled_ruleset_to_dict(c_r2)["rules"] == [expected_ato_02, expected_ato_03]


def test_end_to_end_compiler_into_night_watch_engine_night_0():
    """Demonstrate compiled output passed directly to init_session() and update_rules()."""
    data = json.loads(_find_night0_path().read_text(encoding="utf-8"))
    engine = NightWatchEngine()

    for delivery in data["deliveries"]:
        ev = delivery["event"]
        expected = delivery["body"]
        sid = ev["session_id"]

        if ev["type"] == "SESSION_START":
            compiled = compile_rules(ev["config"]["rules"])
            engine.init_session(sid, ev["config"], compiled)
            actual = engine._ack_response()
        elif ev["type"] == "RULES_UPDATE":
            compiled = compile_rules(ev["rules"])
            engine.update_rules(sid, compiled)
            actual = engine._ack_response()
        else:
            actual = engine.process_event(sid, ev)

        for field in ("decision", "reason_codes", "matched_rules", "actions", "balance_after", "facts"):
            if field in expected:
                assert actual.get(field) == expected[field], (
                    f"seq {ev['seq']} field {field}: expected {expected[field]!r}, got {actual.get(field)!r}"
                )


def test_rule_language_1_7_conventions_and_edge_cases():
    raw = {
        "version": "R-EDGE",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-1-BANGLA-LISTS",
                "priority": 10,
                "enabled": True,
                "text": (
                    'If both the memo contains any of these, ignoring case: "Cash", "বোনাস" '
                    'and the merchant\'s country is none of these: "BD", '
                    "then hold it for the analysts as a social engineering scam, and keep checking the rest."
                ),
            },
            {
                "id": "R-2-TYPED-MISMATCH-AND-NOT",
                "priority": 20,
                "enabled": True,
                "text": (
                    "If it is not the case that whether the payee is new equals the number 1, "
                    "then decline it as mule activity, and don't check any further rules."
                ),
            },
            {
                "id": "R-3-ENUMS-AND-MISSING",
                "priority": 30,
                "enabled": True,
                "text": (
                    "Approve it with no fraud reason when all of these: "
                    "the customer is aged 60 or more, the transfer was sent by RTGS, "
                    "and the memo is missing or null. Once that matches, keep checking the rest."
                ),
            },
            {
                "id": "R-4-EMPTY-GROUPS-AND-LISTS",
                "priority": 40,
                "enabled": True,
                "text": (
                    "If both all of an empty list of conditions are met, which is always true "
                    "and it is not the case that the memo is one of an empty list of values, which is never true, "
                    "then hold it as a dormant reactivation, and keep checking the rest."
                ),
            },
            {
                "id": "R-5-UNKNOWN-FACT",
                "priority": 50,
                "enabled": True,
                "text": (
                    "If the customer's risk score is more than 80, "
                    "then decline it as card testing, and keep checking the rest."
                ),
            },
        ],
    }

    compiled = compile_rules(raw)
    by_id = {r.id: r for r in compiled.rules}

    assert by_id["R-1-BANGLA-LISTS"].when == AllOf(
        all=[
            Leaf(fact="event.memo", op="contains_any", value=["Cash", "বোনাস"]),
            Leaf(fact="event.merchant.country", op="not_in", value=["BD"]),
        ]
    )
    assert by_id["R-2-TYPED-MISMATCH-AND-NOT"].when == NotOf(
        not_=Leaf(fact="counterparty.is_new", op="eq", value=1)
    )
    assert by_id["R-3-ENUMS-AND-MISSING"].when == AllOf(
        all=[
            Leaf(fact="event.customer.age_band", op="eq", value="60+"),
            Leaf(fact="event.rail", op="eq", value="RTGS"),
            Leaf(fact="event.memo", op="is_missing", value=None),
        ]
    )
    assert by_id["R-4-EMPTY-GROUPS-AND-LISTS"].when == AllOf(
        all=[
            AllOf(all=[]),
            NotOf(not_=Leaf(fact="event.memo", op="in", value=[])),
        ]
    )
    assert by_id["R-5-UNKNOWN-FACT"].when.fact.startswith("unknown.")
    assert by_id["R-5-UNKNOWN-FACT"].when.op == "gt"
    assert by_id["R-5-UNKNOWN-FACT"].when.value == 80


def test_ambiguous_boolean_and_invalid_syntax_raise_compile_error():
    ambiguous = {
        "version": "R-AMB",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-BAD-BOOL",
                "priority": 10,
                "enabled": True,
                "text": (
                    "If the amount is at least 50000 Taka and the customer's SIM was swapped 60 minutes ago or less "
                    "or it's a transfer, then decline it as an account takeover, and don't check any further rules."
                ),
            }
        ],
    }
    with pytest.raises(CompileError) as exc:
        compile_rules(ambiguous)
    assert exc.value.code == "COMPILATION_FAILED"

    missing_stop = {
        "version": "R-NOSTOP",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-1",
                "priority": 10,
                "enabled": True,
                "text": "If the amount is at least 50000 Taka, then decline it as an account takeover.",
            }
        ],
    }
    with pytest.raises(CompileError):
        compile_rules(missing_stop)

    vague = {
        "version": "R-VAGUE",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-1",
                "priority": 10,
                "enabled": True,
                "text": "If the amount is around 50000 Taka, then hold it as an account takeover, and keep checking the rest.",
            }
        ],
    }
    with pytest.raises(CompileError):
        compile_rules(vague)


def test_strict_freeze_validation():
    # English: freeze on HOLD must fail
    eng_bad = {
        "version": "R-FRZ-1",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-1",
                "priority": 10,
                "enabled": True,
                "text": "If the amount is at least 50000 Taka, then hold it as an account takeover, freeze the account, and keep checking the rest.",
            }
        ],
    }
    with pytest.raises(CompileError):
        compile_rules(eng_bad)

    # Structured: freeze=True on APPROVE must fail
    struct_bad = {
        "version": "R-FRZ-2",
        "default": {"decision": "APPROVE", "reason": "NONE"},
        "rules": [
            {
                "id": "R-1",
                "priority": 10,
                "enabled": True,
                "when": {"fact": "event.amount", "op": "gte", "value": 50000},
                "then": {"decision": "APPROVE", "reason": "NONE", "freeze": True},
                "stop": True,
            }
        ],
    }
    with pytest.raises(CompileError):
        compile_rules(struct_bad)


def test_max_condition_depth_enforced_at_5():
    # Depth 5 (valid): Not -> All -> Any -> Not -> Leaf
    depth5 = {"not": {"all": [{"any": [{"not": {"fact": "event.amount", "op": "gt", "value": 10}}]}]}}
    rs5 = compile_rules(
        {
            "version": "R-D5",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-1",
                    "priority": 1,
                    "enabled": True,
                    "when": depth5,
                    "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
                    "stop": False,
                }
            ],
        }
    )
    assert condition_depth(rs5.rules[0].when) == 5

    # Depth 6 (invalid): exceeds MAX_CONDITION_DEPTH = 5
    depth6 = {"not": depth5}
    with pytest.raises(CompileError):
        compile_rules(
            {
                "version": "R-D6",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [
                    {
                        "id": "R-1",
                        "priority": 1,
                        "enabled": True,
                        "when": depth6,
                        "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": False},
                        "stop": False,
                    }
                ],
            }
        )


def test_fallback_ruleset_preserves_default():
    fb = fallback_ruleset({"version": "R-FAIL", "default": {"decision": "HOLD", "reason": "NONE"}})
    assert fb.version == "R-FAIL"
    assert fb.default.decision == "HOLD"
    assert fb.rules == []


if __name__ == "__main__":
    raise SystemExit(pytest.main(["-v", __file__]))