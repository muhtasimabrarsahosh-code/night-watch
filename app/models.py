from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Protocol, Union


# --- Enums (Problem Statement §7.3-§8.4 & Rule Language §1.4) ---

class EventType(str, Enum):
    SESSION_START = "SESSION_START"
    SESSION_END = "SESSION_END"
    RULES_UPDATE = "RULES_UPDATE"
    ANALYST_VERDICT = "ANALYST_VERDICT"
    LOGIN = "LOGIN"
    DEVICE_CHANGE = "DEVICE_CHANGE"
    SIM_SWAP = "SIM_SWAP"
    PASSWORD_RESET = "PASSWORD_RESET"
    BENEFICIARY_ADD = "BENEFICIARY_ADD"
    SALARY_CREDIT = "SALARY_CREDIT"
    REMITTANCE_IN = "REMITTANCE_IN"
    TRANSFER = "TRANSFER"
    MFS_CASHOUT = "MFS_CASHOUT"
    CARD_TXN = "CARD_TXN"
    BILL_PAY = "BILL_PAY"


class Decision(str, Enum):
    APPROVE = "APPROVE"
    HOLD = "HOLD"
    DECLINE = "DECLINE"
    ACK = "ACK"


class ReasonCode(str, Enum):
    # Fraud families (used by rules)
    ACCOUNT_TAKEOVER = "ACCOUNT_TAKEOVER"
    MULE_ACTIVITY = "MULE_ACTIVITY"
    SOCIAL_ENGINEERING_SCAM = "SOCIAL_ENGINEERING_SCAM"
    CARD_TESTING = "CARD_TESTING"
    DORMANT_REACTIVATION = "DORMANT_REACTIVATION"
    NONE = "NONE"
    # System codes (set by pipeline only)
    ACCOUNT_FROZEN = "ACCOUNT_FROZEN"
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
    HOLD_CAPACITY_EXCEEDED = "HOLD_CAPACITY_EXCEEDED"


class ErrorCode(str, Enum):
    MALFORMED_JSON = "MALFORMED_JSON"
    MISSING_FIELD = "MISSING_FIELD"
    INVALID_FIELD = "INVALID_FIELD"
    UNKNOWN_TYPE = "UNKNOWN_TYPE"
    UNKNOWN_SESSION = "UNKNOWN_SESSION"
    UNKNOWN_ACCOUNT = "UNKNOWN_ACCOUNT"
    PAYLOAD_MISMATCH = "PAYLOAD_MISMATCH"
    STALE_SEQ = "STALE_SEQ"
    COMPILATION_FAILED = "COMPILATION_FAILED"


class Operator(str, Enum):
    EQ = "eq"
    NEQ = "neq"
    GT = "gt"
    GTE = "gte"
    LT = "lt"
    LTE = "lte"
    IN = "in"
    NOT_IN = "not_in"
    CONTAINS_ANY = "contains_any"
    IS_MISSING = "is_missing"


class Rail(str, Enum):
    NPSB = "NPSB"
    BEFTN = "BEFTN"
    RTGS = "RTGS"
    INTERNAL = "INTERNAL"


class EntryMode(str, Enum):
    ONLINE = "ONLINE"
    POS = "POS"


class Verdict(str, Enum):
    FRAUD = "FRAUD"
    LEGIT = "LEGIT"


class Segment(str, Enum):
    STUDENT = "STUDENT"
    SALARIED = "SALARIED"
    BUSINESS = "BUSINESS"
    ELDERLY = "ELDERLY"
    EXPAT_FAMILY = "EXPAT_FAMILY"
    GENERAL = "GENERAL"


class AgeBand(str, Enum):
    AGE_18_25 = "18-25"
    AGE_26_35 = "26-35"
    AGE_36_45 = "36-45"
    AGE_46_59 = "46-59"
    AGE_60_PLUS = "60+"


# --- Constants ---

MONEY_IN_TYPES: set[str] = {
    EventType.SALARY_CREDIT.value,
    EventType.REMITTANCE_IN.value,
}

MONEY_OUT_TYPES: set[str] = {
    EventType.TRANSFER.value,
    EventType.MFS_CASHOUT.value,
    EventType.CARD_TXN.value,
    EventType.BILL_PAY.value,
}

MONEY_TYPES: set[str] = MONEY_IN_TYPES | MONEY_OUT_TYPES

NON_MONEY_TYPES: set[str] = {
    EventType.SESSION_START.value,
    EventType.SESSION_END.value,
    EventType.RULES_UPDATE.value,
    EventType.ANALYST_VERDICT.value,
    EventType.LOGIN.value,
    EventType.DEVICE_CHANGE.value,
    EventType.SIM_SWAP.value,
    EventType.PASSWORD_RESET.value,
    EventType.BENEFICIARY_ADD.value,
}

ALL_EVENT_TYPES: set[str] = MONEY_TYPES | NON_MONEY_TYPES

VALID_RAILS: set[str] = {r.value for r in Rail}
VALID_ENTRY_MODES: set[str] = {e.value for e in EntryMode}
VALID_VERDICTS: set[str] = {v.value for v in Verdict}
VALID_SEGMENTS: set[str] = {s.value for s in Segment}
VALID_AGE_BANDS: set[str] = {a.value for a in AgeBand}
VALID_OPERATORS: set[str] = {o.value for o in Operator}

FRAUD_REASON_CODES: set[str] = {
    ReasonCode.ACCOUNT_TAKEOVER.value,
    ReasonCode.MULE_ACTIVITY.value,
    ReasonCode.SOCIAL_ENGINEERING_SCAM.value,
    ReasonCode.CARD_TESTING.value,
    ReasonCode.DORMANT_REACTIVATION.value,
    ReasonCode.NONE.value,
}

SYSTEM_REASON_CODES: set[str] = {
    ReasonCode.ACCOUNT_FROZEN.value,
    ReasonCode.INSUFFICIENT_FUNDS.value,
    ReasonCode.HOLD_CAPACITY_EXCEEDED.value,
}

ALL_REASON_CODES: set[str] = FRAUD_REASON_CODES | SYSTEM_REASON_CODES

VALID_EVENT_KEYWORDS: set[str] = {
    "event.type",
    "event.amount",
    "event.account_id",
    "event.customer.id",
    "event.customer.segment",
    "event.customer.age_band",
    "event.customer.account_age_days",
    "event.customer.last_active_days",
    "event.customer.avg_monthly_out",
    "event.customer.home_geo",
    "event.geo",
    "event.device_id",
    "event.rail",
    "event.memo",
    "event.counterparty.account_id",
    "event.counterparty.bank",
    "event.counterparty.name",
    "event.counterparty.first_seen",
    "event.agent_id",
    "event.card_id",
    "event.merchant.id",
    "event.merchant.category",
    "event.merchant.country",
    "event.entry_mode",
    "event.biller_category",
    "event.source",
    "event.source_country",
    "event.success",
    "event.old_device_id",
    "event.new_device_id",
    "event.method",
    "event.beneficiary.account_id",
    "event.beneficiary.bank",
    "event.beneficiary.name",
    "event.ref_seq",
    "event.verdict",
}

BUILTIN_FACT_KEYWORDS: set[str] = {
    "account.balance",
    "txn.hour",
    "txn.geo_is_home",
    "txn.amount_pct_of_monthly_avg",
    "counterparty.is_new",
    "counterparty.first_seen_days",
    "counterparty.confirmed_fraud",
    "counterparty.mins_since_beneficiary_add",
}


# --- Compiled Rule Dataclasses (Rule Language §1.1) ---

@dataclass
class Leaf:
    fact: str
    op: str
    value: Any = None


@dataclass
class AllOf:
    all: list[Condition] = field(default_factory=list)


@dataclass
class AnyOf:
    any: list[Condition] = field(default_factory=list)


@dataclass
class NotOf:
    # Named `not_` because `not` is a reserved Python keyword
    not_: Condition


Condition = Union[Leaf, AllOf, AnyOf, NotOf]


@dataclass
class DefaultOutcome:
    decision: str = Decision.APPROVE.value
    reason: str = ReasonCode.NONE.value


@dataclass
class RuleOutcome:
    decision: str
    reason: str
    freeze: bool = False


@dataclass
class CompiledRule:
    id: str
    priority: int
    enabled: bool
    when: Condition
    then: RuleOutcome
    stop: bool


@dataclass
class CompiledRuleset:
    version: str
    default: DefaultOutcome = field(default_factory=DefaultOutcome)
    rules: list[CompiledRule] = field(default_factory=list)


# --- Accounts, Holds & Session Ledger Models (Problem Statement §7.7 & §10) ---

@dataclass
class AccountConfig:
    account_id: str
    customer_id: str
    balance: int


@dataclass
class HoldRecord:
    seq: int
    account_id: str
    amount: int
    is_internal: bool
    counterparty_account_id: str | None
    status: str = "OPEN"  # "OPEN", "FRAUD", or "LEGIT"


@dataclass
class SessionState:
    session_id: str
    night_start: datetime
    night_end: datetime
    hold_capacity_per_hour: int
    gap_timeout_ms: int
    balances: dict[str, int] = field(default_factory=dict)
    account_owner: dict[str, str] = field(default_factory=dict)
    frozen_accounts: set[str] = field(default_factory=set)
    # Key: "YYYY-MM-DD HH" in Dhaka time -> count of final HOLDs placed in that hour
    holds_per_hour: dict[str, int] = field(default_factory=dict)
    holds_by_seq: dict[int, HoldRecord] = field(default_factory=dict)
    confirmed_fraud_payees: set[str] = field(default_factory=set)
    history: list[dict[str, Any]] = field(default_factory=list)
    events_by_seq: dict[int, dict[str, Any]] = field(default_factory=dict)
    ruleset: CompiledRuleset = field(
        default_factory=lambda: CompiledRuleset(version="DEFAULT", default=DefaultOutcome(), rules=[])
    )


# --- API Decision & Error Response Models (Problem Statement §8) ---

@dataclass
class FreezeAction:
    account_id: str
    type: str = "FREEZE"

    def to_dict(self) -> dict[str, str]:
        return {"type": self.type, "account_id": self.account_id}


@dataclass
class DecisionResponse:
    decision: str
    reason_codes: list[str]
    matched_rules: list[str]
    actions: list[dict[str, str]] = field(default_factory=list)
    balance_after: int | None = None
    facts: dict[str, Any] | None = None
    explanation: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "decision": self.decision,
            "reason_codes": self.reason_codes,
            "matched_rules": self.matched_rules,
            "actions": self.actions,
        }
        if self.balance_after is not None:
            out["balance_after"] = self.balance_after
        if self.facts is not None:
            out["facts"] = self.facts
        if self.explanation is not None:
            out["explanation"] = self.explanation
        return out


@dataclass
class ErrorResponse:
    error: str

    def to_dict(self) -> dict[str, str]:
        return {"error": self.error}


@dataclass
class HealthResponse:
    status: str = "ok"

    def to_dict(self) -> dict[str, str]:
        return {"status": self.status}


# --- Helper to convert compiled rule JSON dicts into dataclasses ---

def condition_from_dict(data: dict[str, Any]) -> Condition:
    if not isinstance(data, dict):
        raise ValueError("Condition must be a dict")
    if "fact" in data and "op" in data:
        op = data["op"]
        if op not in VALID_OPERATORS:
            raise ValueError(f"Unknown operator: {op}")
        return Leaf(fact=str(data["fact"]), op=op, value=data.get("value"))
    if "all" in data and isinstance(data["all"], list):
        return AllOf(all=[condition_from_dict(c) for c in data["all"]])
    if "any" in data and isinstance(data["any"], list):
        return AnyOf(any=[condition_from_dict(c) for c in data["any"]])
    if "not" in data:
        return NotOf(not_=condition_from_dict(data["not"]))
    raise ValueError(f"Invalid condition shape: {data}")


def compiled_ruleset_from_dict(data: dict[str, Any]) -> CompiledRuleset:
    raw_default = data.get("default") or {}
    default_decision = raw_default.get("decision", Decision.APPROVE.value)
    default_reason = raw_default.get("reason", ReasonCode.NONE.value)
    if default_decision not in {Decision.APPROVE.value, Decision.HOLD.value, Decision.DECLINE.value}:
        raise ValueError(f"Invalid default decision: {default_decision}")
    if default_reason not in FRAUD_REASON_CODES:
        raise ValueError(f"Invalid default reason: {default_reason}")

    compiled_rules: list[CompiledRule] = []
    for r in data.get("rules", []):
        then_raw = r["then"]
        dec = then_raw["decision"]
        rsn = then_raw["reason"]
        if dec not in {Decision.APPROVE.value, Decision.HOLD.value, Decision.DECLINE.value}:
            raise ValueError(f"Invalid rule decision: {dec}")
        if rsn not in FRAUD_REASON_CODES:
            raise ValueError(f"Invalid rule reason: {rsn}")
        freeze = bool(then_raw.get("freeze", False)) if dec == Decision.DECLINE.value else False
        compiled_rules.append(
            CompiledRule(
                id=str(r["id"]),
                priority=int(r["priority"]),
                enabled=bool(r["enabled"]),
                when=condition_from_dict(r["when"]),
                then=RuleOutcome(decision=dec, reason=rsn, freeze=freeze),
                stop=bool(r["stop"]),
            )
        )

    return CompiledRuleset(
        version=str(data.get("version", "UNKNOWN")),
        default=DefaultOutcome(decision=default_decision, reason=default_reason),
        rules=compiled_rules,
    )


# --- Fraud Engine Interface Contract ---

class FraudEngineProtocol(Protocol):
    def init_session(
        self,
        session_id: str,
        config: dict[str, Any],
        compiled_rules: CompiledRuleset | None = None,
    ) -> SessionState:
        ...

    def update_rules(
        self,
        session_id: str,
        compiled_rules: CompiledRuleset,
    ) -> None:
        ...

    def process_event(
        self,
        session_id: str,
        event: dict[str, Any],
    ) -> dict[str, Any]:
        ...