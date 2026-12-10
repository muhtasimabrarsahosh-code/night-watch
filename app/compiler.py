from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Any

try:
    from app.models import (
        BUILTIN_FACT_KEYWORDS,
        AllOf,
        AnyOf,
        CompiledRule,
        CompiledRuleset,
        Condition,
        Decision,
        DefaultOutcome,
        ErrorCode,
        FRAUD_REASON_CODES,
        Leaf,
        NotOf,
        Operator,
        ReasonCode,
        RuleOutcome,
        VALID_EVENT_KEYWORDS,
        VALID_OPERATORS,
    )
except ImportError:
    from models import (
        BUILTIN_FACT_KEYWORDS,
        AllOf,
        AnyOf,
        CompiledRule,
        CompiledRuleset,
        Condition,
        Decision,
        DefaultOutcome,
        ErrorCode,
        FRAUD_REASON_CODES,
        Leaf,
        NotOf,
        Operator,
        ReasonCode,
        RuleOutcome,
        VALID_EVENT_KEYWORDS,
        VALID_OPERATORS,
    )

try:
    from app.fraud_engine import FEATURE_SPECS
except ImportError:
    try:
        from fraud_engine import FEATURE_SPECS
    except ImportError:
        FEATURE_SPECS = None


# --- Official Rule Language Constants & Fact Registry ---

MAX_CONDITION_DEPTH = 5
DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
DEFAULT_TIMEOUT_MS = int(os.getenv("COMPILER_TIMEOUT_MS", "5500"))

VALID_RULE_DECISIONS: frozenset[str] = frozenset(
    {
        Decision.APPROVE.value,
        Decision.HOLD.value,
        Decision.DECLINE.value,
    }
)

NUMERIC_OPERATORS: frozenset[str] = frozenset(
    {
        Operator.GT.value,
        Operator.GTE.value,
        Operator.LT.value,
        Operator.LTE.value,
    }
)

EQUALITY_OPERATORS: frozenset[str] = frozenset(
    {
        Operator.EQ.value,
        Operator.NEQ.value,
    }
)

MEMBERSHIP_OPERATORS: frozenset[str] = frozenset(
    {
        Operator.IN.value,
        Operator.NOT_IN.value,
    }
)

EVENT_FACT_TYPES: dict[str, str] = {
    "event.type": "str",
    "event.amount": "int",
    "event.account_id": "str",
    "event.customer.id": "str",
    "event.customer.segment": "str",
    "event.customer.age_band": "str",
    "event.customer.account_age_days": "int",
    "event.customer.last_active_days": "int",
    "event.customer.avg_monthly_out": "int",
    "event.customer.home_geo": "str",
    "event.geo": "str",
    "event.device_id": "str",
    "event.rail": "str",
    "event.memo": "str",
    "event.counterparty.account_id": "str",
    "event.counterparty.bank": "str",
    "event.counterparty.name": "str",
    "event.counterparty.first_seen": "str",
    "event.agent_id": "str",
    "event.card_id": "str",
    "event.merchant.id": "str",
    "event.merchant.category": "str",
    "event.merchant.country": "str",
    "event.entry_mode": "str",
    "event.biller_category": "str",
    "event.source": "str",
    "event.source_country": "str",
    "event.success": "bool",
    "event.old_device_id": "str",
    "event.new_device_id": "str",
    "event.method": "str",
    "event.beneficiary.account_id": "str",
    "event.beneficiary.bank": "str",
    "event.beneficiary.name": "str",
    "event.ref_seq": "int",
    "event.verdict": "str",
}

BUILTIN_FACT_TYPES: dict[str, str] = {
    "account.balance": "int",
    "txn.hour": "int",
    "txn.geo_is_home": "bool",
    "txn.amount_pct_of_monthly_avg": "int",
    "counterparty.is_new": "bool",
    "counterparty.first_seen_days": "int",
    "counterparty.confirmed_fraud": "bool",
    "counterparty.mins_since_beneficiary_add": "int",
}

FEATURE_FACT_TYPES: dict[str, str] = {
    "f.agents_90m": "int",
    "f.bills_20m": "int",
    "f.card_30m": "int",
    "f.card_cnt_5m": "int",
    "f.card_count_10m": "int",
    "f.card_max_120m": "int",
    "f.card_max_30m": "int",
    "f.card_txn_15m": "int",
    "f.cash_count_60m": "int",
    "f.cash_max_45m": "int",
    "f.cashouts_10m": "int",
    "f.cp_senders_30m": "int",
    "f.cust_amt_60m": "int",
    "f.dev_big_60m": "int",
    "f.dev_fail_30m": "int",
    "f.dev_people_60m": "int",
    "f.devices_60m": "int",
    "f.failed_25m": "int",
    "f.last_memo": "str",
    "f.last_out_memo": "str",
    "f.last_reset_method": "str",
    "f.mins_since_device_change": "int",
    "f.mins_since_fail": "int",
    "f.mins_since_login": "int",
    "f.mins_since_out": "int",
    "f.mins_since_reset": "int",
    "f.mins_since_sim_swap": "int",
    "f.new_device": "str",
    "f.out_cnt_60m": "int",
    "f.out_new_sum_90m": "int",
    "f.out_sum_30m_inc": "int",
    "f.payers_60m": "int",
    "f.senders_15m": "int",
    "f.senders_to_cp_60m": "int",
    "f.small_card_10m": "int",
    "f.tr_max_60m": "int",
    "f.failed_logins_20m": "int",
    "f.failed_logins_30m": "int",
    "f.failed_logins_45m": "int",
    "f.failed_logins_60m": "int",
    "f.out_count_10m": "int",
    "f.out_count_15m": "int",
    "f.out_count_20m": "int",
    "f.out_count_25m": "int",
    "f.out_count_30m": "int",
    "f.out_sum_15m": "int",
    "f.out_sum_30m": "int",
    "f.out_sum_60m": "int",
    "f.out_sum_90m": "int",
}

VALID_FEATURE_KEYWORDS: frozenset[str] = frozenset(FEATURE_FACT_TYPES.keys())
ALL_VALID_FACTS: frozenset[str] = frozenset(
    VALID_EVENT_KEYWORDS | BUILTIN_FACT_KEYWORDS | VALID_FEATURE_KEYWORDS
)
FACT_TYPE_MAP: dict[str, str] = {
    **EVENT_FACT_TYPES,
    **BUILTIN_FACT_TYPES,
    **FEATURE_FACT_TYPES,
}
def verify_fact_registries() -> None:
    """Verify compiler fact registries against shared models and fraud engine."""
    if set(EVENT_FACT_TYPES) != set(VALID_EVENT_KEYWORDS):
        raise RuntimeError("Event fact registry mismatch")

    if set(BUILTIN_FACT_TYPES) != set(BUILTIN_FACT_KEYWORDS):
        raise RuntimeError("Built-in fact registry mismatch")

    if FEATURE_SPECS is None or set(FEATURE_FACT_TYPES) != set(FEATURE_SPECS):
        raise RuntimeError("Feature fact registry mismatch")

    if len(ALL_VALID_FACTS) != 93:
        raise RuntimeError("Expected exactly 93 registered facts")


# --- Strict JSON Type Helpers ---

def _is_json_bool(val: Any) -> bool:
    return isinstance(val, bool)


def _is_json_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_json_str(val: Any) -> bool:
    return isinstance(val, str)


def _json_scalar_type(val: Any) -> str | None:
    if _is_json_bool(val):
        return "bool"
    if _is_json_int(val):
        return "int"
    if _is_json_str(val):
        return "str"
    return None


# --- Compilation Exception (API Contract: 422 COMPILATION_FAILED) ---

class CompileError(Exception):
    """Raised when a ruleset cannot be compiled."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        self.code: str = ErrorCode.COMPILATION_FAILED.value
        self.message: str = message
        self.errors: list[str] = list(errors) if errors is not None else [message]
        super().__init__(message)


def condition_depth(cond: Condition) -> int:
    """Return nesting depth of a Condition tree (Leaf has depth 1)."""
    if isinstance(cond, Leaf):
        return 1
    if isinstance(cond, NotOf):
        return 1 + condition_depth(cond.not_)
    if isinstance(cond, AllOf):
        return 1 + max((condition_depth(c) for c in cond.all), default=0)
    if isinstance(cond, AnyOf):
        return 1 + max((condition_depth(c) for c in cond.any), default=0)
    raise CompileError(f"Unsupported condition node: {type(cond).__name__}")


# --- Complete Rule Language §1.7 & §2 System Instruction for Gemini ---

_COMPILER_SYSTEM_PROMPT = """You are an exact compiler for the BYTE CITY Night Watch Fraud Rule Language.
You receive a JSON array of rules: [{"index": 0, "text": "<natural English rule>"}, ...].
Return ONLY a valid JSON object matching this exact schema:
{
  "compiled": [
    {
      "index": 0,
      "when": <condition>,
      "then": {
        "decision": "APPROVE" | "HOLD" | "DECLINE",
        "reason": "ACCOUNT_TAKEOVER" | "MULE_ACTIVITY" | "SOCIAL_ENGINEERING_SCAM" | "CARD_TESTING" | "DORMANT_REACTIVATION" | "NONE",
        "freeze": true | false
      },
      "stop": true | false
    }
  ]
}

CONDITION SCHEMA (Rule Language §1.1-§1.4):
- Leaf: {"fact": "<keyword>", "op": "<op>", "value": <val>} (for "is_missing", omit "value" or set null)
- All: {"all": [<cond>, ...]} (empty [] is valid and always true)
- Any: {"any": [<cond>, ...]} (empty [] is valid and always false)
- Not: {"not": <cond>}

OPERATORS (exact strings):
- "eq" / "neq": equal / not equal ("is not equal to", "is something other than")
- "gt": "more than X"
- "gte": "X or more", "at least X"
- "lt": "less than X"
- "lte": "X or less", "no more than X"
- "in": "is one of" (value is JSON array, even for 1 item; empty [] allowed)
- "not_in": "is none of" (value is JSON array, even for 1 item; empty [] allowed)
- "contains_any": "contains any of these, ignoring case" (value is JSON array of strings; empty [] allowed)
- "is_missing": "is missing or null"
- Negation: "it is not the case that ..." -> {"not": <inner>}

CRITICAL CONVENTIONS (§1.4, §1.6, §1.7):
1. Strict JSON types: preserve exact type stated in text. If text says "the number 1", use integer 1 even for a boolean fact. If text says 'the string "7000"', use string "7000". Never convert types.
2. Unknown/undefined facts: If a rule mentions a metric or window NOT in the Keyword Table below (e.g. "risk score", or failed logins in 120 minutes, or outgoing payments in 5 minutes), NEVER substitute a different window or keyword! Emit "fact": "unknown.<short_snake_name>".
3. Exact open strings: Keep exact case, spacing, punctuation, and Bangla characters from quoted strings.
4. Enums:
   - Event types (event.type): LOGIN, DEVICE_CHANGE, SIM_SWAP, PASSWORD_RESET, BENEFICIARY_ADD, TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY, SALARY_CREDIT, REMITTANCE_IN, ANALYST_VERDICT
   - Rails (event.rail): NPSB, BEFTN, RTGS, INTERNAL
   - Segments (event.customer.segment): STUDENT, SALARIED, BUSINESS, ELDERLY, EXPAT_FAMILY, GENERAL
   - Age bands (event.customer.age_band): "18-25", "26-35", "36-45", "46-59", "60+" ("aged 60 or more" -> "60+")
   - Entry modes (event.entry_mode): ONLINE, POS
   - Verdicts (event.verdict): FRAUD, LEGIT
5. Outcome words:
   - Decision: "approve" -> APPROVE, "hold" -> HOLD, "decline" -> DECLINE
   - Reason: "account takeover" -> ACCOUNT_TAKEOVER, "mule activity" -> MULE_ACTIVITY, "social engineering scam" -> SOCIAL_ENGINEERING_SCAM, "card testing" -> CARD_TESTING, "dormant reactivation" -> DORMANT_REACTIVATION, "no fraud reason" -> NONE
   - Freeze: "freeze the account" -> freeze: true (ONLY on DECLINE; otherwise freeze: false)
   - Stop: "don't check any further rules" -> stop: true; "keep checking the rest" -> stop: false
6. Notice when a phrase implies ONE built-in fact vs two leaves:
   - "it's a transfer to a payee they have never paid before" -> {"fact": "counterparty.is_new", "op": "eq", "value": true} (do NOT add an extra event.type == TRANSFER leaf unless the text separately states "the event is a transfer"!).
   - "it's a transfer" alone -> {"fact": "event.type", "op": "eq", "value": "TRANSFER"}.

COMPLETE KEYWORD TABLE (Rule Language §2):

A. EVENT FIELDS (36):
- event.type: event type
- event.amount: amount in whole Taka
- event.account_id: customer's own account
- event.customer.id: customer id
- event.customer.segment: STUDENT|SALARIED|BUSINESS|ELDERLY|EXPAT_FAMILY|GENERAL
- event.customer.age_band: "18-25"|"26-35"|"36-45"|"46-59"|"60+"
- event.customer.account_age_days: days since account opened
- event.customer.last_active_days: days since customer last active before tonight
- event.customer.avg_monthly_out: customer's average monthly outgoing amount in Taka
- event.customer.home_geo: customer's usual city/district
- event.geo: city/district where event was made
- event.device_id: device used
- event.rail: NPSB|BEFTN|RTGS|INTERNAL
- event.memo: free text memo on transfer or MFS cash-out
- event.counterparty.account_id: payee account
- event.counterparty.bank: payee bank
- event.counterparty.name: payee name
- event.counterparty.first_seen: date customer first paid payee (or null)
- event.agent_id: MFS agent who paid cash out
- event.card_id: card used
- event.merchant.id: merchant id
- event.merchant.category: merchant category (e.g. GROCERY)
- event.merchant.country: merchant country (e.g. BD)
- event.entry_mode: ONLINE|POS
- event.biller_category: biller category (e.g. ELECTRICITY)
- event.source: salary payer
- event.source_country: incoming remittance country
- event.success: whether login succeeded (bool)
- event.old_device_id: device before change
- event.new_device_id: device after change
- event.method: password reset method (e.g. SMS_OTP, CALL_CENTER)
- event.beneficiary.account_id: saved beneficiary account
- event.beneficiary.bank: saved beneficiary bank
- event.beneficiary.name: saved beneficiary name
- event.ref_seq: seq referenced by analyst verdict
- event.verdict: FRAUD|LEGIT

B. BUILT-IN FACTS (8):
- account.balance: available balance just before this event
- txn.hour: Dhaka clock hour 0-23 when event happened
- txn.geo_is_home: bool, whether geo == customer.home_geo
- txn.amount_pct_of_monthly_avg: floor(amount * 100 / max(1, avg_monthly_out))
- counterparty.is_new: bool, transfer to a payee this customer has never paid before (first_seen is null)
- counterparty.first_seen_days: days ago (Dhaka calendar) customer first paid this payee
- counterparty.confirmed_fraud: bool, payee confirmed by analysts as a fraudster
- counterparty.mins_since_beneficiary_add: full minutes since customer last added this payee as a beneficiary

C. HISTORICAL FEATURES (49 — match EXACT window, key, and whether current event counts!):
- f.agents_90m: distinct agent_id among MFS_CASHOUT of same account in 90m (INCLUDES current)
- f.bills_20m: count earlier BILL_PAY of same account in 20m (excludes current)
- f.card_cnt_5m: count earlier CARD_TXN of same card in 5m (excludes current)
- f.card_count_10m: count earlier CARD_TXN of same card in 10m (excludes current)
- f.card_txn_15m: count earlier CARD_TXN of same card in 15m (excludes current)
- f.card_30m: count earlier CARD_TXN of same card in 30m (excludes current)
- f.card_max_30m: max amount among earlier CARD_TXN of same card in 30m (excludes current)
- f.card_max_120m: max amount among CARD_TXN of same card in 120m (INCLUDES current)
- f.small_card_10m: count earlier CARD_TXN of same card with amount <= 100 in 10m (excludes current)
- f.cashouts_10m: count earlier MFS_CASHOUT of same account in 10m (excludes current)
- f.cash_count_60m: count earlier MFS_CASHOUT of same customer in 60m (excludes current)
- f.cash_max_45m: max amount among earlier MFS_CASHOUT of same account in 45m (excludes current)
- f.cp_senders_30m: distinct account_id among TRANSFER to same payee account in 30m (INCLUDES current)
- f.senders_15m: distinct account_id among TRANSFER to same payee account in 15m (INCLUDES current)
- f.senders_to_cp_60m: distinct account_id among TRANSFER to same payee account in 60m (INCLUDES current)
- f.payers_60m: distinct account_id among earlier TRANSFER to same payee account in 60m (excludes current)
- f.cust_amt_60m: sum of amount over earlier TRANSFER or LOGIN of same customer in 60m (excludes current)
- f.dev_big_60m: count earlier TRANSFER or MFS_CASHOUT of same device with amount >= 10000 in 60m (excludes current)
- f.dev_fail_30m: count earlier failed LOGIN of same device in 30m (excludes current)
- f.dev_people_60m: distinct customer.id among earlier LOGIN or TRANSFER of same device in 60m (excludes current)
- f.devices_60m: distinct device_id among earlier LOGIN of same customer in 60m (excludes current)
- f.failed_25m: count earlier failed LOGIN of same customer in 25m (excludes current)
- f.failed_logins_20m: count earlier failed LOGIN of same customer in 20m (excludes current)
- f.failed_logins_30m: count earlier failed LOGIN of same customer in 30m (excludes current)
- f.failed_logins_45m: count earlier failed LOGIN of same customer in 45m (excludes current)
- f.failed_logins_60m: count earlier failed LOGIN of same customer in 60m (excludes current)
- f.last_memo: memo of latest earlier TRANSFER of same account
- f.last_out_memo: memo of latest earlier TRANSFER or MFS_CASHOUT of same account
- f.last_reset_method: method of latest earlier PASSWORD_RESET of same customer
- f.new_device: new_device_id of latest earlier DEVICE_CHANGE of same customer
- f.mins_since_device_change: whole minutes since latest earlier DEVICE_CHANGE of same customer
- f.mins_since_fail: whole minutes since latest earlier failed LOGIN of same customer
- f.mins_since_login: whole minutes since latest earlier successful LOGIN of same customer
- f.mins_since_out: whole minutes since latest earlier outgoing payment (TRANSFER/MFS_CASHOUT/CARD_TXN/BILL_PAY) of same account
- f.mins_since_reset: whole minutes since latest earlier PASSWORD_RESET of same customer
- f.mins_since_sim_swap: whole minutes since latest earlier SIM_SWAP of same customer
- f.out_count_10m: count earlier outgoing payments (4 kinds) of same account in 10m (excludes current)
- f.out_count_15m: count earlier outgoing payments (4 kinds) of same account in 15m (excludes current)
- f.out_count_20m: count earlier outgoing payments (4 kinds) of same account in 20m (excludes current)
- f.out_count_25m: count earlier outgoing payments (4 kinds) of same account in 25m (excludes current)
- f.out_count_30m: count earlier outgoing payments (4 kinds) of same account in 30m (excludes current)
- f.out_cnt_60m: count earlier outgoing payments (4 kinds) of same account in 60m (excludes current)
- f.out_sum_15m: sum amount of earlier outgoing payments (4 kinds) of same account in 15m (excludes current)
- f.out_sum_30m: sum amount of earlier outgoing payments (4 kinds) of same account in 30m (excludes current)
- f.out_sum_30m_inc: sum amount of outgoing payments (4 kinds) of same account in 30m (INCLUDES current)
- f.out_sum_60m: sum amount of earlier outgoing payments (4 kinds) of same account in 60m (excludes current)
- f.out_sum_90m: sum amount of earlier outgoing payments (4 kinds) of same account in 90m (excludes current)
- f.out_new_sum_90m: sum amount of earlier TRANSFER to new payee (first_seen missing/null) of same account in 90m (excludes current)
- f.tr_max_60m: max amount among earlier TRANSFER of same account in 60m (excludes current)

EXAMPLES (official Night 0):
Input: [{"index": 0, "text": "If the customer's SIM was swapped 60 minutes ago or less, and it's a transfer to a payee they have never paid before, and on top of both of those either the amount is 50000 Taka or more or the account has already sent 1 or more outgoing payments (transfers, MFS cash-outs, card payments or bill payments) in the 10 minutes before this one, then decline it as an account takeover, freeze the account, and don't check any further rules."}, {"index": 1, "text": "If the customer has failed to log in 2 or more times in the 45 minutes before this event, and their SIM was swapped 60 minutes ago or less, hold it for the analysts as an account takeover, and keep checking the rest."}]
Output: {"compiled": [{"index": 0, "when": {"all": [{"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}, {"fact": "counterparty.is_new", "op": "eq", "value": true}, {"any": [{"fact": "event.amount", "op": "gte", "value": 50000}, {"fact": "f.out_count_10m", "op": "gte", "value": 1}]}]}, "then": {"decision": "DECLINE", "reason": "ACCOUNT_TAKEOVER", "freeze": true}, "stop": true}, {"index": 1, "when": {"all": [{"fact": "f.failed_logins_45m", "op": "gte", "value": 2}, {"fact": "f.mins_since_sim_swap", "op": "lte", "value": 60}]}, "then": {"decision": "HOLD", "reason": "ACCOUNT_TAKEOVER", "freeze": false}, "stop": false}]}
"""


# --- Thread-Safe In-Memory Cache for Compiled English Rule Texts ---

_CACHE_LOCK = threading.Lock()
_RULE_TEXT_CACHE: dict[str, tuple[Condition, RuleOutcome, bool]] = {}


def clear_compiler_cache() -> None:
    """Clear the compiled rule-text cache (useful in tests)."""
    with _CACHE_LOCK:
        _RULE_TEXT_CACHE.clear()


def _extract_json_text(raw_text: str) -> str:
    """Strip optional markdown code fences around JSON output."""
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


# --- Main Ruleset Compiler ---

class RuleCompiler:
    """
    Compiles BYTE CITY Night Watch rulesets (both natural English `text` rules via Gemini
    and pre-structured AST dicts) into validated `CompiledRuleset` dataclasses from models.py.
    """

    def __init__(
        self,
        strict_facts: bool = False,
        strict_types: bool = False,
        max_depth: int = MAX_CONDITION_DEPTH,
        model: str | None = None,
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
        api_key: str | None = None,
    ) -> None:
        # Per Rule Language §1.1, §1.4 & §1.6 #5, unknown facts and type mismatches are ALLOWED
        # in valid rules and evaluate to MISSING / False at runtime, so defaults are False.
        self.strict_facts = strict_facts
        self.strict_types = strict_types
        self.max_depth = max_depth
        self.model = model or os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)
        self.timeout_ms = timeout_ms
        self._api_key = api_key
        self._client: Any = None
        self._client_lock = threading.Lock()

    def _get_genai_client(self) -> Any:
        with self._client_lock:
            if self._client is not None:
                return self._client
            api_key = self._api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
            if not api_key:
                raise CompileError("GEMINI_API_KEY environment variable is not set")
            try:
                from google import genai
                from google.genai import types
            except ImportError as exc:
                raise CompileError("google-genai package is not installed; add 'google-genai' to requirements.txt") from exc

            self._client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(timeout=self.timeout_ms),
            )
            return self._client

    def _compile_english_batch_with_gemini(
        self,
        items: list[tuple[int, str]],
    ) -> dict[int, dict[str, Any]]:
        """Compile a batch of uncached natural-English rule texts in ONE fast Gemini call."""
        from google.genai import types

        client = self._get_genai_client()
        payload = [{"index": idx, "text": text} for idx, text in items]
        user_prompt = json.dumps(payload, ensure_ascii=False)

        start = time.monotonic()
        last_err: Exception | None = None

        # At most 2 attempts if total elapsed time stays comfortably inside the 8s /decide budget
        for attempt in range(2):
            if attempt > 0 and (time.monotonic() - start) > 3.0:
                break
            try:
                response = client.models.generate_content(
                    model=self.model,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(
                        system_instruction=_COMPILER_SYSTEM_PROMPT,
                        response_mime_type="application/json",
                    ),
                )
                raw_out = getattr(response, "text", None)
                if not raw_out or not isinstance(raw_out, str):
                    raise CompileError("Gemini returned an empty response")

                parsed = json.loads(_extract_json_text(raw_out))
                if not isinstance(parsed, dict) or not isinstance(parsed.get("compiled"), list):
                    raise CompileError("Gemini response JSON missing 'compiled' array")

                by_index: dict[int, dict[str, Any]] = {}
                for entry in parsed["compiled"]:
                    if isinstance(entry, dict) and _is_json_int(entry.get("index")):
                        by_index[entry["index"]] = entry

                missing = [idx for idx, _ in items if idx not in by_index]
                if missing:
                    raise CompileError(f"Gemini omitted rule indices: {missing}")

                return by_index
            except Exception as exc:
                last_err = exc

        raise CompileError(f"LLM rule compilation failed: {last_err}")

    def compile(self, raw_rules: Any) -> CompiledRuleset:
        """Compile a raw ruleset JSON string, dict, or CompiledRuleset into a validated CompiledRuleset."""
        if isinstance(raw_rules, CompiledRuleset):
            return self.validate_compiled(raw_rules)

        if isinstance(raw_rules, str):
            raw_str = raw_rules.strip()
            if not raw_str:
                raise CompileError("Ruleset JSON string is empty")
            try:
                parsed = json.loads(raw_str)
            except json.JSONDecodeError as exc:
                raise CompileError(f"Malformed ruleset JSON: {exc}") from exc
            return self.compile(parsed)

        if not isinstance(raw_rules, dict):
            raise CompileError(f"Ruleset must be a JSON object, got {type(raw_rules).__name__}")

        return self._compile_ruleset_dict(raw_rules)

    def _compile_ruleset_dict(self, data: dict[str, Any]) -> CompiledRuleset:
        errors: list[str] = []

        # 1. Version
        version = data.get("version")
        if not _is_json_str(version) or not version.strip():
            errors.append("Ruleset 'version' must be a non-empty string")
            version_str = "UNKNOWN"
        else:
            version_str = version.strip()

        # 2. Default outcome
        default_outcome = self._compile_default(data, errors)

        # 3. Rules array
        if "rules" not in data or not isinstance(data["rules"], list):
            errors.append("Ruleset 'rules' must be a JSON array")
            raise CompileError("; ".join(errors), errors=errors)

        raw_rule_list = data["rules"]
        seen_ids: set[str] = set()
        rule_meta: list[dict[str, Any]] = []
        uncached_english: list[tuple[int, str]] = []

        # Pass 1: validate rule envelopes & identify uncached enabled natural-English rules
        for idx, raw_rule in enumerate(raw_rule_list):
            prefix = f"rules[{idx}]"
            if not isinstance(raw_rule, dict):
                errors.append(f"{prefix} must be a JSON object")
                continue

            rule_id = raw_rule.get("id")
            if not _is_json_str(rule_id) or not rule_id.strip():
                errors.append(f"{prefix}.id must be a non-empty string")
                continue
            if rule_id in seen_ids:
                errors.append(f"{prefix}.id {rule_id!r} is duplicated")
                continue
            seen_ids.add(rule_id)

            priority = raw_rule.get("priority")
            if not _is_json_int(priority):
                errors.append(f"{prefix}.priority must be a JSON integer")
                continue

            enabled = raw_rule.get("enabled")
            if not _is_json_bool(enabled):
                errors.append(f"{prefix}.enabled must be a JSON boolean")
                continue

            has_text = "text" in raw_rule
            has_structured = "when" in raw_rule or "then" in raw_rule

            if has_text and has_structured:
                errors.append(f"{prefix} cannot mix 'text' with structured 'when'/'then'")
                continue
            if not has_text and not has_structured:
                errors.append(f"{prefix} must have 'text' or structured 'when'/'then'")
                continue

            if has_text:
                raw_text = raw_rule.get("text")
                if not _is_json_str(raw_text) or not raw_text.strip():
                    errors.append(f"{prefix}.text must be a non-empty string")
                    continue
                norm_text = raw_text.strip()
                rule_meta.append(
                    {
                        "idx": idx,
                        "mode": "text",
                        "id": rule_id,
                        "priority": priority,
                        "enabled": enabled,
                        "text": norm_text,
                        "raw": raw_rule,
                    }
                )
                # Skip LLM calls for disabled rules (Rule Language §1.2: skipped completely)
                if enabled:
                    with _CACHE_LOCK:
                        is_cached = norm_text in _RULE_TEXT_CACHE
                    if not is_cached:
                        uncached_english.append((idx, norm_text))
            else:
                rule_meta.append(
                    {
                        "idx": idx,
                        "mode": "structured",
                        "id": rule_id,
                        "priority": priority,
                        "enabled": enabled,
                        "raw": raw_rule,
                    }
                )

        if errors:
            raise CompileError("; ".join(errors[:5]), errors=errors)

        # Pass 2: Compile all uncached English rules in a SINGLE batched Gemini API call
        llm_results: dict[int, dict[str, Any]] = {}
        if uncached_english:
            # Deduplicate identical texts within the same batch
            unique_texts: dict[str, int] = {}
            dedup_batch: list[tuple[int, str]] = []
            for idx, txt in uncached_english:
                if txt not in unique_texts:
                    unique_texts[txt] = idx
                    dedup_batch.append((idx, txt))
            batch_out = self._compile_english_batch_with_gemini(dedup_batch)
            for idx, txt in uncached_english:
                rep_idx = unique_texts[txt]
                llm_results[idx] = batch_out[rep_idx]

        # Pass 3: Build & validate CompiledRule dataclasses and populate cache
        compiled_rules: list[CompiledRule] = []
        for meta in rule_meta:
            idx = meta["idx"]
            prefix = f"rules[{idx}]"

            if meta["mode"] == "structured":
                raw = meta["raw"]
                if "stop" not in raw or not _is_json_bool(raw["stop"]):
                    errors.append(f"{prefix}.stop must be a JSON boolean")
                    continue
                when_cond = self._compile_condition(raw.get("when"), f"{prefix}.when", errors, depth=1)
                then_out = self._compile_outcome(raw.get("then"), f"{prefix}.then", errors)
                if when_cond is not None and then_out is not None:
                    compiled_rules.append(
                        CompiledRule(
                            id=meta["id"],
                            priority=meta["priority"],
                            enabled=meta["enabled"],
                            when=when_cond,
                            then=then_out,
                            stop=raw["stop"],
                        )
                    )
            else:
                # Disabled text rules are never evaluated or echoed in facts (§1.2, §8.2)
                if not meta["enabled"]:
                    compiled_rules.append(
                        CompiledRule(
                            id=meta["id"],
                            priority=meta["priority"],
                            enabled=False,
                            when=AllOf(all=[]),
                            then=RuleOutcome(
                                decision=Decision.APPROVE.value,
                                reason=ReasonCode.NONE.value,
                                freeze=False,
                            ),
                            stop=False,
                        )
                    )
                    continue

                norm_text = meta["text"]
                with _CACHE_LOCK:
                    cached = _RULE_TEXT_CACHE.get(norm_text)

                if cached is not None:
                    when_cond, then_out, stop_flag = cached
                else:
                    entry = llm_results.get(idx)
                    if not isinstance(entry, dict):
                        errors.append(f"{prefix}: missing compiled output from LLM")
                        continue
                    when_cond = self._compile_condition(entry.get("when"), f"{prefix}.when", errors, depth=1)
                    then_out = self._compile_outcome(entry.get("then"), f"{prefix}.then", errors)
                    raw_stop = entry.get("stop")
                    if not _is_json_bool(raw_stop):
                        errors.append(f"{prefix}.stop must be a JSON boolean")
                        continue
                    if when_cond is None or then_out is None:
                        continue
                    stop_flag = raw_stop
                    with _CACHE_LOCK:
                        _RULE_TEXT_CACHE[norm_text] = (when_cond, then_out, stop_flag)

                compiled_rules.append(
                    CompiledRule(
                        id=meta["id"],
                        priority=meta["priority"],
                        enabled=True,
                        when=when_cond,
                        then=then_out,
                        stop=stop_flag,
                    )
                )

        if errors:
            raise CompileError(
                f"Ruleset compilation failed with {len(errors)} error(s): {'; '.join(errors[:5])}",
                errors=errors,
            )

        compiled_rules.sort(key=lambda r: (r.priority, r.id))
        return CompiledRuleset(
            version=version_str,
            default=default_outcome,
            rules=compiled_rules,
        )

    def _compile_default(self, data: dict[str, Any], errors: list[str]) -> DefaultOutcome:
        raw_default = data.get("default")
        if not isinstance(raw_default, dict):
            errors.append("Ruleset 'default' must be a JSON object")
            return DefaultOutcome()

        decision = raw_default.get("decision")
        if not _is_json_str(decision) or decision not in VALID_RULE_DECISIONS:
            errors.append(f"Invalid default.decision {decision!r}")
            decision = Decision.APPROVE.value

        reason = raw_default.get("reason")
        if not _is_json_str(reason) or reason not in FRAUD_REASON_CODES:
            errors.append(f"Invalid default.reason {reason!r}")
            reason = ReasonCode.NONE.value

        return DefaultOutcome(decision=decision, reason=reason)

    def _compile_outcome(
        self,
        raw_then: Any,
        path: str,
        errors: list[str],
    ) -> RuleOutcome | None:
        if not isinstance(raw_then, dict):
            errors.append(f"{path} must be a JSON object")
            return None

        decision = raw_then.get("decision")
        reason = raw_then.get("reason")
        ok = True

        if not _is_json_str(decision) or decision not in VALID_RULE_DECISIONS:
            errors.append(f"{path}.decision {decision!r} is invalid")
            ok = False

        if not _is_json_str(reason) or reason not in FRAUD_REASON_CODES:
            errors.append(f"{path}.reason {reason!r} is invalid")
            ok = False

        raw_freeze = raw_then.get("freeze", False)
        if not _is_json_bool(raw_freeze):
            errors.append(f"{path}.freeze must be a JSON boolean")
            ok = False
            freeze = False
        else:
            freeze = raw_freeze if decision == Decision.DECLINE.value else False

        if not ok:
            return None

        return RuleOutcome(decision=decision, reason=reason, freeze=freeze)

    def _compile_condition(
        self,
        raw_cond: Any,
        path: str,
        errors: list[str],
        depth: int,
    ) -> Condition | None:
        if depth > self.max_depth:
            errors.append(f"{path} exceeds maximum condition depth ({self.max_depth})")
            return None

        if isinstance(raw_cond, (Leaf, AllOf, AnyOf, NotOf)):
            return self._validate_condition_node(raw_cond, path, errors, depth)

        if not isinstance(raw_cond, dict):
            errors.append(f"{path} must be a condition object, got {type(raw_cond).__name__}")
            return None

        keys = set(raw_cond.keys())
        markers = [
            "leaf" if ("fact" in keys or "op" in keys) else None,
            "all" if "all" in keys else None,
            "any" if "any" in keys else None,
            "not" if "not" in keys else None,
        ]
        active = [m for m in markers if m is not None]
        if len(active) != 1:
            errors.append(f"{path} must be one of leaf/all/any/not; got keys {sorted(keys)}")
            return None

        kind = active[0]

        if kind == "all":
            raw_children = raw_cond["all"]
            if not isinstance(raw_children, list):
                errors.append(f"{path}.all must be a list")
                return None
            # Empty all [] is explicitly valid and evaluates to True (Rule Language §1.3)
            children: list[Condition] = []
            for i, child in enumerate(raw_children):
                c = self._compile_condition(child, f"{path}.all[{i}]", errors, depth + 1)
                if c is not None:
                    children.append(c)
            return AllOf(all=children) if len(children) == len(raw_children) else None

        if kind == "any":
            raw_children = raw_cond["any"]
            if not isinstance(raw_children, list):
                errors.append(f"{path}.any must be a list")
                return None
            # Empty any [] is explicitly valid and evaluates to False (Rule Language §1.3)
            children = []
            for i, child in enumerate(raw_children):
                c = self._compile_condition(child, f"{path}.any[{i}]", errors, depth + 1)
                if c is not None:
                    children.append(c)
            return AnyOf(any=children) if len(children) == len(raw_children) else None

        if kind == "not":
            child = self._compile_condition(raw_cond["not"], f"{path}.not", errors, depth + 1)
            return NotOf(not_=child) if child is not None else None

        if "fact" not in raw_cond or "op" not in raw_cond:
            errors.append(f"{path} leaf requires both 'fact' and 'op'")
            return None

        return self._validate_leaf(
            raw_cond["fact"],
            raw_cond["op"],
            raw_cond.get("value"),
            "value" in raw_cond,
            path,
            errors,
        )

    def _validate_condition_node(
        self,
        node: Condition,
        path: str,
        errors: list[str],
        depth: int,
    ) -> Condition | None:
        if depth > self.max_depth:
            errors.append(f"{path} exceeds maximum condition depth ({self.max_depth})")
            return None
        if isinstance(node, Leaf):
            has_value = node.op != Operator.IS_MISSING.value
            return self._validate_leaf(node.fact, node.op, node.value, has_value, path, errors)
        if isinstance(node, AllOf):
            if not isinstance(node.all, list):
                errors.append(f"{path}.all must be a list")
                return None
            out = [
                self._validate_condition_node(c, f"{path}.all[{i}]", errors, depth + 1)
                for i, c in enumerate(node.all)
            ]
            return AllOf(all=[c for c in out if c is not None]) if all(c is not None for c in out) else None
        if isinstance(node, AnyOf):
            if not isinstance(node.any, list):
                errors.append(f"{path}.any must be a list")
                return None
            out = [
                self._validate_condition_node(c, f"{path}.any[{i}]", errors, depth + 1)
                for i, c in enumerate(node.any)
            ]
            return AnyOf(any=[c for c in out if c is not None]) if all(c is not None for c in out) else None
        if isinstance(node, NotOf):
            inner = self._validate_condition_node(node.not_, f"{path}.not", errors, depth + 1)
            return NotOf(not_=inner) if inner is not None else None
        errors.append(f"{path} has unsupported condition type {type(node).__name__}")
        return None

    def _validate_leaf(
        self,
        fact: Any,
        op: Any,
        value: Any,
        has_value: bool,
        path: str,
        errors: list[str],
    ) -> Leaf | None:
        start_errs = len(errors)

        if not _is_json_str(fact) or not fact.strip():
            errors.append(f"{path}.fact must be a non-empty string")
            fact_str = ""
        else:
            fact_str = fact.strip()
            if self.strict_facts and fact_str not in ALL_VALID_FACTS:
                errors.append(f"{path}.fact {fact_str!r} is unknown")

        if not _is_json_str(op) or op not in VALID_OPERATORS:
            errors.append(f"{path}.op {op!r} is invalid")
            return None

        expected_fact_type = FACT_TYPE_MAP.get(fact_str)

        if op == Operator.IS_MISSING.value:
            value = None

        elif op in NUMERIC_OPERATORS:
            if not has_value or not _is_json_int(value):
                errors.append(f"{path}.value must be a JSON integer for operator {op!r}")
            if self.strict_types and expected_fact_type is not None and expected_fact_type != "int":
                errors.append(f"{path}: {op!r} requires int fact, got {expected_fact_type}")

        elif op in EQUALITY_OPERATORS:
            if not has_value:
                errors.append(f"{path}.value is required for operator {op!r}")
            elif value is not None:
                val_type = _json_scalar_type(value)
                if val_type is None:
                    errors.append(f"{path}.value must be a JSON scalar or null for {op!r}")
                elif self.strict_types and expected_fact_type is not None and val_type != expected_fact_type:
                    errors.append(f"{path}: type mismatch {expected_fact_type} vs {val_type}")

        elif op in MEMBERSHIP_OPERATORS:
            if not has_value or not isinstance(value, list):
                errors.append(f"{path}.value must be a JSON array for operator {op!r}")
            else:
                for i, elem in enumerate(value):
                    if elem is None:
                        continue
                    elem_type = _json_scalar_type(elem)
                    if elem_type is None:
                        errors.append(f"{path}.value[{i}] must be a JSON scalar or null")
                    elif self.strict_types and expected_fact_type is not None and elem_type != expected_fact_type:
                        errors.append(f"{path}.value[{i}]: type mismatch {expected_fact_type} vs {elem_type}")

        elif op == Operator.CONTAINS_ANY.value:
            if self.strict_types and expected_fact_type is not None and expected_fact_type != "str":
                errors.append(f"{path}: contains_any requires str fact, got {expected_fact_type}")
            # Empty array [] is explicitly valid and evaluates to False (Rule Language §1.4)
            if not has_value or not isinstance(value, list):
                errors.append(f"{path}.value must be a JSON array of strings for 'contains_any'")
            else:
                for i, elem in enumerate(value):
                    if not _is_json_str(elem):
                        errors.append(f"{path}.value[{i}] must be a string for 'contains_any'")

        if len(errors) > start_errs:
            return None

        return Leaf(fact=fact_str, op=op, value=value)

    def validate_compiled(self, ruleset: CompiledRuleset) -> CompiledRuleset:
        """Validate an already-constructed CompiledRuleset dataclass instance."""
        return self._compile_ruleset_dict(compiled_ruleset_to_dict(ruleset))


# --- Serialization & Rule Language §1.8 Fallback Helpers ---

def condition_to_dict(cond: Condition) -> dict[str, Any]:
    if isinstance(cond, Leaf):
        out: dict[str, Any] = {"fact": cond.fact, "op": cond.op}
        if cond.op != Operator.IS_MISSING.value:
            out["value"] = cond.value
        return out
    if isinstance(cond, AllOf):
        return {"all": [condition_to_dict(c) for c in cond.all]}
    if isinstance(cond, AnyOf):
        return {"any": [condition_to_dict(c) for c in cond.any]}
    if isinstance(cond, NotOf):
        return {"not": condition_to_dict(cond.not_)}
    raise CompileError(f"Unsupported condition node: {type(cond).__name__}")


def compiled_ruleset_to_dict(ruleset: CompiledRuleset) -> dict[str, Any]:
    return {
        "version": ruleset.version,
        "default": {
            "decision": ruleset.default.decision,
            "reason": ruleset.default.reason,
        },
        "rules": [
            {
                "id": r.id,
                "priority": r.priority,
                "enabled": r.enabled,
                "when": condition_to_dict(r.when),
                "then": {
                    "decision": r.then.decision,
                    "reason": r.then.reason,
                    "freeze": r.then.freeze,
                },
                "stop": r.stop,
            }
            for r in ruleset.rules
        ],
    }


def fallback_ruleset(raw_rules: Any) -> CompiledRuleset:
    """
    Rule Language §1.8 fallback for SESSION_START: if initial rule compilation fails,
    keep the ruleset's valid default outcome with an empty rule list.
    """
    version = "DEFAULT"
    decision = Decision.APPROVE.value
    reason = ReasonCode.NONE.value

    if isinstance(raw_rules, dict):
        raw_version = raw_rules.get("version")
        if _is_json_str(raw_version) and raw_version.strip():
            version = raw_version.strip()
        raw_default = raw_rules.get("default")
        if isinstance(raw_default, dict):
            raw_dec = raw_default.get("decision")
            raw_rsn = raw_default.get("reason")
            if _is_json_str(raw_dec) and raw_dec in VALID_RULE_DECISIONS:
                decision = raw_dec
            if _is_json_str(raw_rsn) and raw_rsn in FRAUD_REASON_CODES:
                reason = raw_rsn

    return CompiledRuleset(
        version=version,
        default=DefaultOutcome(decision=decision, reason=reason),
        rules=[],
    )


# --- Module-Level Convenience Entrypoints ---

_DEFAULT_COMPILER = RuleCompiler()


def compile_rules(
    raw_rules: Any,
    *,
    strict_facts: bool = False,
    strict_types: bool = False,
    max_depth: int = MAX_CONDITION_DEPTH,
) -> CompiledRuleset:
    if not strict_facts and not strict_types and max_depth == MAX_CONDITION_DEPTH:
        return _DEFAULT_COMPILER.compile(raw_rules)
    return RuleCompiler(
        strict_facts=strict_facts,
        strict_types=strict_types,
        max_depth=max_depth,
    ).compile(raw_rules)


def compile_ruleset(
    raw_rules: Any,
    *,
    strict_facts: bool = False,
    strict_types: bool = False,
    max_depth: int = MAX_CONDITION_DEPTH,
) -> CompiledRuleset:
    return compile_rules(
        raw_rules,
        strict_facts=strict_facts,
        strict_types=strict_types,
        max_depth=max_depth,
    )