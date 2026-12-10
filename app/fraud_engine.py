from __future__ import annotations
from datetime import date, datetime, timezone, timedelta
from typing import Any

try:
    from app.models import (
        ALL_EVENT_TYPES,
        BUILTIN_FACT_KEYWORDS,
        CompiledRuleset,
        Decision,
        DefaultOutcome,
        HoldRecord,
        MONEY_IN_TYPES,
        MONEY_OUT_TYPES,
        MONEY_TYPES,
        NON_MONEY_TYPES,
        ReasonCode,
        SessionState,
        VALID_EVENT_KEYWORDS,
    )
except ImportError:
    from models import (
        ALL_EVENT_TYPES,
        BUILTIN_FACT_KEYWORDS,
        CompiledRuleset,
        Decision,
        DefaultOutcome,
        HoldRecord,
        MONEY_IN_TYPES,
        MONEY_OUT_TYPES,
        MONEY_TYPES,
        NON_MONEY_TYPES,
        ReasonCode,
        SessionState,
        VALID_EVENT_KEYWORDS,
    )

# Bangladesh Standard Time (UTC+06:00) used for all night clocks and date math
DHAKA_TZ = timezone(timedelta(hours=6))

# Distinct sentinel for missing/null facts so they are never confused with 0 or False
MISSING = object()


# --- Strict JSON Type Helpers (Rule Language §1.4: bool is NOT an int in JSON) ---

def is_json_bool(val: Any) -> bool:
    return isinstance(val, bool)


def is_json_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def is_json_str(val: Any) -> bool:
    return isinstance(val, str)


def parse_ts(ts_str: str) -> datetime:
    """Parse ISO-8601 timestamp and normalize to Dhaka time (UTC+06:00)."""
    dt = datetime.fromisoformat(ts_str)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=DHAKA_TZ)
    return dt.astimezone(DHAKA_TZ)


class NightWatchEngine:
    """Stateful fraud evaluation and bank ledger engine across isolated nights."""

    def __init__(self) -> None:
        self.sessions: dict[str, SessionState] = {}

    def has_session(self, session_id: str) -> bool:
        return session_id in self.sessions

    def is_known_account(self, session_id: str, account_id: str) -> bool:
        session = self.sessions.get(session_id)
        return session is not None and account_id in session.balances

    def init_session(
        self,
        session_id: str,
        config: dict[str, Any],
        compiled_rules: CompiledRuleset | None = None,
    ) -> SessionState:
        """Initialize a brand-new night from SESSION_START config."""
        balances: dict[str, int] = {}
        account_owner: dict[str, str] = {}
        for acc in config.get("accounts", []):
            acc_id = acc["account_id"]
            balances[acc_id] = int(acc["balance"])
            account_owner[acc_id] = acc["customer_id"]

        if compiled_rules is not None:
            active_ruleset = compiled_rules
        else:
            # Rule Language §1.8: if SESSION_START compilation failed, keep ruleset's default with no rules
            raw_rules = config.get("rules") or {}
            default_raw = raw_rules.get("default") or {}
            active_ruleset = CompiledRuleset(
                version=str(raw_rules.get("version", "DEFAULT")),
                default=DefaultOutcome(
                    decision=str(default_raw.get("decision", Decision.APPROVE.value)),
                    reason=str(default_raw.get("reason", ReasonCode.NONE.value)),
                ),
                rules=[],
            )

        state = SessionState(
            session_id=session_id,
            night_start=parse_ts(config["night_start"]),
            night_end=parse_ts(config["night_end"]),
            hold_capacity_per_hour=int(config["hold_capacity_per_hour"]),
            gap_timeout_ms=int(config["gap_timeout_ms"]),
            balances=balances,
            account_owner=account_owner,
            ruleset=active_ruleset,
        )
        self.sessions[session_id] = state
        return state

    def update_rules(self, session_id: str, compiled_rules: CompiledRuleset) -> None:
        """Replace active ruleset mid-night on a valid RULES_UPDATE."""
        self.sessions[session_id].ruleset = compiled_rules

    # --- Portion 2: Bank Ledger, Hold Capacity, Freezes & Analyst Verdicts ---

    @staticmethod
    def _ack_response() -> dict[str, Any]:
        """Standard 200 response for all non-money events (Problem Statement §8.2)."""
        return {
            "decision": Decision.ACK.value,
            "reason_codes": [ReasonCode.NONE.value],
            "matched_rules": [],
            "actions": [],
        }

    @staticmethod
    def _dhaka_hour_key(ts_str: str) -> str:
        """Bucket key for analyst hourly hold capacity using Dhaka clock (UTC+06:00)."""
        dt = parse_ts(ts_str)
        return dt.strftime("%Y-%m-%d %H")

    def _can_place_hold(self, session: SessionState, ts_str: str) -> bool:
        """True if this Dhaka hour still has analyst hold capacity left (§10.3)."""
        hour_key = self._dhaka_hour_key(ts_str)
        used = session.holds_per_hour.get(hour_key, 0)
        return used < session.hold_capacity_per_hour

    def _apply_money_in(self, session: SessionState, event: dict[str, Any]) -> dict[str, Any]:
        """Step 1: Credit SALARY_CREDIT or REMITTANCE_IN immediately, even if frozen (§10.1, §10.2)."""
        acc_id = event["account_id"]
        amount = event["amount"]
        session.balances[acc_id] += amount
        balance_after = session.balances[acc_id]
        return {
            "decision": Decision.APPROVE.value,
            "reason_codes": [ReasonCode.NONE.value],
            "matched_rules": [],
            "actions": [],
            "balance_after": balance_after,
            "explanation": f"APPROVE incoming {event['type']} of {amount} Taka to {acc_id}.",
        }

    def _apply_money_out(
        self,
        session: SessionState,
        event: dict[str, Any],
        decision: str,
        freeze_account: bool = False,
    ) -> tuple[int, list[dict[str, str]]]:
        """Steps 6 & 7: Apply balance/hold/freeze side effects and return (balance_after, actions)."""
        acc_id = event["account_id"]
        amount = event["amount"]
        seq = event["seq"]
        actions: list[dict[str, str]] = []

        is_internal = (
            event["type"] == "TRANSFER"
            and event.get("rail") == "INTERNAL"
            and isinstance(event.get("counterparty"), dict)
        )
        cp_acc_id = event["counterparty"]["account_id"] if is_internal else None

        if decision == Decision.APPROVE.value:
            session.balances[acc_id] -= amount
            if is_internal and cp_acc_id in session.balances:
                session.balances[cp_acc_id] += amount

        elif decision == Decision.HOLD.value:
            # Reserve funds (reduces available balance) and consume 1 hold slot for this Dhaka hour
            session.balances[acc_id] -= amount
            hour_key = self._dhaka_hour_key(event["ts"])
            session.holds_per_hour[hour_key] = session.holds_per_hour.get(hour_key, 0) + 1
            session.holds_by_seq[seq] = HoldRecord(
                seq=seq,
                account_id=acc_id,
                amount=amount,
                is_internal=is_internal,
                counterparty_account_id=cp_acc_id,
                status="OPEN",
            )

        elif decision == Decision.DECLINE.value:
            # DECLINE never changes balance; freeze permanently only if a matched DECLINE rule had freeze=True
            if freeze_account:
                session.frozen_accounts.add(acc_id)
                actions = [{"type": "FREEZE", "account_id": acc_id}]

        return session.balances[acc_id], actions

    def _handle_analyst_verdict(self, session: SessionState, event: dict[str, Any]) -> dict[str, Any]:
        """Process ANALYST_VERDICT on ref_seq: release/capture open HOLDs & track confirmed fraud (§10.4)."""
        ref_seq = event["ref_seq"]
        verdict = event["verdict"]

        # 1. Resolve money effect ONLY if ref_seq was a HOLD and is still OPEN
        hold = session.holds_by_seq.get(ref_seq)
        if hold is not None and hold.status == "OPEN":
            if verdict == "FRAUD":
                session.balances[hold.account_id] += hold.amount
                hold.status = "FRAUD"
            elif verdict == "LEGIT":
                # Sender was already debited when held; now credit receiver if INTERNAL transfer
                if hold.is_internal and hold.counterparty_account_id in session.balances:
                    session.balances[hold.counterparty_account_id] += hold.amount
                hold.status = "LEGIT"

        # 2. FRAUD verdict on ANY earlier TRANSFER marks payee as confirmed_fraud (even if not held)
        if verdict == "FRAUD":
            ref_event = session.events_by_seq.get(ref_seq)
            if ref_event is not None and ref_event.get("type") == "TRANSFER":
                cp = ref_event.get("counterparty")
                if isinstance(cp, dict) and isinstance(cp.get("account_id"), str):
                    session.confirmed_fraud_payees.add(cp["account_id"])

        return self._ack_response()

    # --- Portion 3: Event Path Resolver & All 8 Built-in Facts (Rule Language §1.5) ---

    @staticmethod
    def _resolve_event_field(event: dict[str, Any], keyword: str) -> Any:
        """Resolve an event.<path> keyword; return MISSING if absent, null, or not in keyword table."""
        if keyword not in VALID_EVENT_KEYWORDS:
            return MISSING
        parts = keyword.split(".")[1:]  # strip leading "event"
        curr: Any = event
        for part in parts:
            if not isinstance(curr, dict) or part not in curr:
                return MISSING
            curr = curr[part]
        return MISSING if curr is None else curr

    @staticmethod
    def _compute_builtin_fact(session: SessionState, event: dict[str, Any], keyword: str) -> Any:
        """Compute one of the 8 built-in facts with exact event-type scoping (§1.5, §2)."""
        ev_type = event.get("type")

        if keyword == "account.balance":
            if ev_type not in MONEY_OUT_TYPES:
                return MISSING
            return session.balances.get(event["account_id"], MISSING)

        if keyword == "txn.hour":
            if ev_type not in MONEY_OUT_TYPES:
                return MISSING
            return parse_ts(event["ts"]).hour

        if keyword == "txn.geo_is_home":
            if ev_type not in {"TRANSFER", "MFS_CASHOUT"}:
                return MISSING
            geo = event.get("geo")
            cust = event.get("customer")
            if geo is None or not isinstance(cust, dict) or cust.get("home_geo") is None:
                return MISSING
            return geo == cust["home_geo"]

        if keyword == "txn.amount_pct_of_monthly_avg":
            if ev_type not in MONEY_OUT_TYPES:
                return MISSING
            amount = event.get("amount")
            cust = event.get("customer")
            if not is_json_int(amount) or not isinstance(cust, dict):
                return MISSING
            avg_out = cust.get("avg_monthly_out", 0)
            return (amount * 100) // max(1, int(avg_out))

        # The remaining 4 built-in facts are defined for TRANSFER only
        if ev_type != "TRANSFER":
            return MISSING

        cp = event.get("counterparty")
        if not isinstance(cp, dict):
            return MISSING

        if keyword == "counterparty.is_new":
            if "first_seen" not in cp:
                return MISSING
            return cp["first_seen"] is None

        if keyword == "counterparty.first_seen_days":
            first_seen = cp.get("first_seen")
            if first_seen is None or not isinstance(first_seen, str):
                return MISSING
            event_dhaka_date = parse_ts(event["ts"]).date()
            first_seen_date = date.fromisoformat(first_seen)
            return (event_dhaka_date - first_seen_date).days

        if keyword == "counterparty.confirmed_fraud":
            cp_acc = cp.get("account_id")
            if not isinstance(cp_acc, str):
                return MISSING
            return cp_acc in session.confirmed_fraud_payees

        if keyword == "counterparty.mins_since_beneficiary_add":
            cp_acc = cp.get("account_id")
            cust = event.get("customer")
            cust_id = cust.get("id") if isinstance(cust, dict) else None
            if not isinstance(cp_acc, str) or not isinstance(cust_id, str):
                return MISSING
            curr_ts = parse_ts(event["ts"])
            # Scan history backwards for the latest BENEFICIARY_ADD by this customer for this payee
            for past in reversed(session.history):
                if past.get("type") != "BENEFICIARY_ADD":
                    continue
                p_cust = past.get("customer")
                p_ben = past.get("beneficiary")
                if (
                    isinstance(p_cust, dict)
                    and p_cust.get("id") == cust_id
                    and isinstance(p_ben, dict)
                    and p_ben.get("account_id") == cp_acc
                ):
                    past_ts = parse_ts(past["ts"])
                    delta_secs = (curr_ts - past_ts).total_seconds()
                    if delta_secs >= 0:
                        return int(delta_secs // 60)
            return MISSING

        return MISSING
        # --- Portion 4: All 49 Historical f.* Features (Rule Language §1.6 & §2) ---

    @staticmethod
    def _extract_path(obj: dict[str, Any], path: str) -> Any:
        """Read dotted path like 'customer.id' or 'counterparty.account_id'; return MISSING if absent/null."""
        curr: Any = obj
        for part in path.split("."):
            if not isinstance(curr, dict) or part not in curr:
                return MISSING
            curr = curr[part]
        return MISSING if curr is None else curr

    @staticmethod
    def _typed_val(val: Any) -> tuple[str, Any]:
        """Tag values by JSON type so True != 1 and '1' != 1 in sets and key comparisons."""
        if isinstance(val, bool):
            return ("bool", val)
        if isinstance(val, int):
            return ("int", val)
        if isinstance(val, float):
            return ("float", val)
        if isinstance(val, str):
            return ("str", val)
        return (type(val).__name__, repr(val))

    def _compute_feature(self, session: SessionState, event: dict[str, Any], keyword: str) -> Any:
        """Compute any of the 49 official f.* features from session history; unknown names -> MISSING."""
        spec = FEATURE_SPECS.get(keyword)
        if spec is None:
            return MISSING

        curr_key = self._extract_path(event, spec.key_path)
        if curr_key is MISSING:
            return MISSING
        curr_key_tagged = self._typed_val(curr_key)
        curr_ts = parse_ts(event["ts"])

        # Case A: Latest-event lookups (mins_since_* and last_* / new_device)
        if spec.agg in ("mins_since", "latest_field"):
            for past in reversed(session.history):
                if past.get("type") not in spec.event_types:
                    continue
                p_key = self._extract_path(past, spec.key_path)
                if p_key is MISSING or self._typed_val(p_key) != curr_key_tagged:
                    continue
                if spec.filter_fn is not None and not spec.filter_fn(past):
                    continue
                if spec.agg == "mins_since":
                    delta_secs = (curr_ts - parse_ts(past["ts"])).total_seconds()
                    return int(delta_secs // 60) if delta_secs >= 0 else MISSING
                # latest_field: return target field of this latest matching event (MISSING if absent/null)
                return self._extract_path(past, spec.target_path)
            return MISSING

        # Case B: Windowed aggregations over [t - window_mins, t]
        window_secs = spec.window_mins * 60
        candidates: list[dict[str, Any]] = []

        for past in session.history:
            if past.get("type") not in spec.event_types:
                continue
            p_key = self._extract_path(past, spec.key_path)
            if p_key is MISSING or self._typed_val(p_key) != curr_key_tagged:
                continue
            delta_secs = (curr_ts - parse_ts(past["ts"])).total_seconds()
            if 0 <= delta_secs <= window_secs:
                if spec.filter_fn is None or spec.filter_fn(past):
                    candidates.append(past)

        # Only 6 official features include the current event if it qualifies
        if spec.include_current and event.get("type") in spec.event_types:
            if spec.filter_fn is None or spec.filter_fn(event):
                candidates.append(event)

        if spec.agg == "count":
            return len(candidates)

        if spec.agg == "sum":
            total = 0
            for item in candidates:
                amt = item.get("amount")
                if is_json_int(amt):
                    total += amt
            return total

        if spec.agg == "max":
            amounts = [item["amount"] for item in candidates if is_json_int(item.get("amount"))]
            return max(amounts) if amounts else MISSING

        if spec.agg == "distinct":
            distinct_vals: set[tuple[str, Any]] = set()
            for item in candidates:
                v = self._extract_path(item, spec.target_path)
                if v is not MISSING:
                    distinct_vals.add(self._typed_val(v))
            return len(distinct_vals)

        return MISSING

# --- Portion 5: Rule Evaluator & facts Output Filter (Rule Language §1.1-§1.4, §8.2) ---

    @staticmethod
    def _collect_used_facts(enabled_rules: list[Any]) -> list[str]:
        """Return ordered unique built-in facts and f.* features read by enabled rules (§8.2)."""
        ordered: list[str] = []
        seen: set[str] = set()

        def walk(cond: Any) -> None:
            if cond is None:
                return
            if hasattr(cond, "fact") and hasattr(cond, "op"):
                kw = cond.fact
                if (kw in BUILTIN_FACT_KEYWORDS or kw in FEATURE_SPECS) and kw not in seen:
                    seen.add(kw)
                    ordered.append(kw)
            elif hasattr(cond, "all"):
                for child in cond.all:
                    walk(child)
            elif hasattr(cond, "any"):
                for child in cond.any:
                    walk(child)
            elif hasattr(cond, "not_"):
                walk(cond.not_)
            elif isinstance(cond, dict):
                if "fact" in cond:
                    kw = str(cond["fact"])
                    if (kw in BUILTIN_FACT_KEYWORDS or kw in FEATURE_SPECS) and kw not in seen:
                        seen.add(kw)
                        ordered.append(kw)
                elif "all" in cond:
                    for child in cond["all"]:
                        walk(child)
                elif "any" in cond:
                    for child in cond["any"]:
                        walk(child)
                elif "not" in cond:
                    walk(cond["not"])

        for rule in enabled_rules:
            walk(rule.when)
        return ordered

    def _resolve_any_fact(
        self,
        session: SessionState,
        event: dict[str, Any],
        keyword: str,
        cache: dict[str, Any],
    ) -> Any:
        """Resolve any event.*, built-in, or f.* keyword with per-event caching."""
        if keyword in cache:
            return cache[keyword]
        if keyword.startswith("event."):
            val = self._resolve_event_field(event, keyword)
        elif keyword in BUILTIN_FACT_KEYWORDS:
            val = self._compute_builtin_fact(session, event, keyword)
        elif keyword in FEATURE_SPECS:
            val = self._compute_feature(session, event, keyword)
        else:
            val = MISSING
        cache[keyword] = val
        return val

    @staticmethod
    def _same_json_type_eq(a: Any, b: Any) -> bool:
        """Strict JSON equality: bool, int, and str never cross-match (§1.4)."""
        if is_json_bool(a) and is_json_bool(b):
            return a is b
        if is_json_int(a) and is_json_int(b):
            return a == b
        if is_json_str(a) and is_json_str(b):
            return a == b
        return False

    def _eval_leaf(
        self,
        session: SessionState,
        event: dict[str, Any],
        fact_kw: str,
        op: str,
        expected: Any,
        cache: dict[str, Any],
    ) -> bool:
        """Evaluate a single leaf condition according to Rule Language §1.4."""
        actual = self._resolve_any_fact(session, event, fact_kw, cache)

        if op == "is_missing":
            return actual is MISSING or actual is None

        # Every operator except is_missing returns False if fact is missing or null
        if actual is MISSING or actual is None:
            return False

        if op == "eq":
            return self._same_json_type_eq(actual, expected)

        if op == "neq":
            if is_json_bool(actual) and is_json_bool(expected):
                return actual is not expected
            if is_json_int(actual) and is_json_int(expected):
                return actual != expected
            if is_json_str(actual) and is_json_str(expected):
                return actual != expected
            return False

        if op in ("gt", "gte", "lt", "lte"):
            if not is_json_int(actual) or not is_json_int(expected):
                return False
            if op == "gt":
                return actual > expected
            if op == "gte":
                return actual >= expected
            if op == "lt":
                return actual < expected
            return actual <= expected

        if op in ("in", "not_in"):
            if not isinstance(expected, list):
                return False
            found = any(self._same_json_type_eq(actual, elem) for elem in expected)
            return found if op == "in" else not found

        if op == "contains_any":
            if not is_json_str(actual) or not isinstance(expected, list) or len(expected) == 0:
                return False
            norm_actual = unicodedata.normalize("NFC", actual).lower()
            for elem in expected:
                if is_json_str(elem):
                    norm_elem = unicodedata.normalize("NFC", elem).lower()
                    if norm_elem in norm_actual:
                        return True
            return False

        return False

    def _eval_condition(
        self,
        session: SessionState,
        event: dict[str, Any],
        cond: Any,
        cache: dict[str, Any],
    ) -> bool:
        """Recursively evaluate Leaf, AllOf, AnyOf, NotOf (or dict equivalents)."""
        if hasattr(cond, "fact") and hasattr(cond, "op"):
            return self._eval_leaf(session, event, cond.fact, cond.op, cond.value, cache)
        if hasattr(cond, "all"):
            return all(self._eval_condition(session, event, c, cache) for c in cond.all)
        if hasattr(cond, "any"):
            return any(self._eval_condition(session, event, c, cache) for c in cond.any)
        if hasattr(cond, "not_"):
            return not self._eval_condition(session, event, cond.not_, cache)

        if isinstance(cond, dict):
            if "fact" in cond and "op" in cond:
                return self._eval_leaf(session, event, cond["fact"], cond["op"], cond.get("value"), cache)
            if "all" in cond:
                return all(self._eval_condition(session, event, c, cache) for c in cond["all"])
            if "any" in cond:
                return any(self._eval_condition(session, event, c, cache) for c in cond["any"])
            if "not" in cond:
                return not self._eval_condition(session, event, cond["not"], cache)

        return False

    def _evaluate_ruleset(
        self,
        session: SessionState,
        event: dict[str, Any],
    ) -> tuple[str, list[str], list[str], bool, dict[str, Any]]:
        """
        Evaluate active ruleset on a money-out event.
        Returns (decision, reason_codes, matched_rules, freeze_account, facts_dict).
        """
        ruleset = session.ruleset
        cache: dict[str, Any] = {}

        # Sort enabled rules by priority ascending, then id ascending code-point order
        enabled_rules = [r for r in ruleset.rules if r.enabled]
        enabled_rules.sort(key=lambda r: (r.priority, r.id))

        # Compute all built-in facts and features referenced by enabled rules
        used_keywords = self._collect_used_facts(enabled_rules)
        facts_out: dict[str, Any] = {}
        for kw in used_keywords:
            val = self._resolve_any_fact(session, event, kw, cache)
            facts_out[kw] = None if val is MISSING else val

        matched_rules: list[str] = []
        matched_outcomes: list[Any] = []

        for rule in enabled_rules:
            if self._eval_condition(session, event, rule.when, cache):
                matched_rules.append(rule.id)
                matched_outcomes.append(rule.then)
                if rule.stop:
                    break

        if not matched_outcomes:
            return (
                ruleset.default.decision,
                [ruleset.default.reason],
                [],
                False,
                facts_out,
            )

        # Combine matched rules: strictest decision wins (DECLINE > HOLD > APPROVE)
        severity = {
            Decision.APPROVE.value: 1,
            Decision.HOLD.value: 2,
            Decision.DECLINE.value: 3,
        }
        final_decision = max(matched_outcomes, key=lambda o: severity.get(o.decision, 0)).decision

        # Preserve unique fraud reason codes in evaluation order (or ["NONE"] if none)
        reasons: list[str] = []
        for out in matched_outcomes:
            if out.reason != ReasonCode.NONE.value and out.reason not in reasons:
                reasons.append(out.reason)
        if not reasons:
            reasons = [ReasonCode.NONE.value]

        freeze_account = (
            final_decision == Decision.DECLINE.value
            and any(o.decision == Decision.DECLINE.value and o.freeze for o in matched_outcomes)
        )

        return final_decision, reasons, matched_rules, freeze_account, facts_out

# --- Portion 6: Complete 7-Step Decision Pipeline (Problem Statement §10.2) ---

    @staticmethod
    def _format_explanation(
        decision: str,
        reason_codes: list[str],
        matched_rules: list[str],
        facts_out: dict[str, Any],
    ) -> str:
        """Build a concise, faithful explanation string for money-out responses (§8.2)."""
        rules_str = ", ".join(matched_rules) if matched_rules else "default"
        reasons_str = ", ".join(reason_codes)
        if facts_out:
            parts = []
            for k, v in facts_out.items():
                if v is True:
                    v_str = "true"
                elif v is False:
                    v_str = "false"
                elif v is None:
                    v_str = "null"
                else:
                    v_str = str(v)
                parts.append(f"{k}={v_str}")
            return f"{decision} by {rules_str} ({reasons_str}); facts: {', '.join(parts)}."
        return f"{decision} by {rules_str} ({reasons_str})."

    def process_event(self, session_id: str, event: dict[str, Any]) -> dict[str, Any]:
        """
        Process one validated, non-duplicate ordinary event in seq order.
        Excludes SESSION_START (use init_session) and RULES_UPDATE (use update_rules).
        """
        if session_id not in self.sessions:
            raise KeyError(f"Unknown session_id: {session_id}")

        ev_type = event["type"]
        if ev_type in ("SESSION_START", "RULES_UPDATE"):
            raise ValueError(f"{ev_type} must be handled via init_session() / update_rules(), not process_event()")

        session = self.sessions[session_id]
        seq = event["seq"]

        # Non-money events skip the money pipeline (§10.2)
        if ev_type not in MONEY_TYPES:
            if ev_type == "ANALYST_VERDICT":
                resp = self._handle_analyst_verdict(session, event)
            else:
                resp = self._ack_response()
            session.events_by_seq[seq] = event
            session.history.append(event)
            return resp

        # Step 1: Money coming in — credit immediately, even into a frozen account; no rules
        if ev_type in MONEY_IN_TYPES:
            resp = self._apply_money_in(session, event)
            session.events_by_seq[seq] = event
            session.history.append(event)
            return resp

        # Money-out events (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY)
        acc_id = event["account_id"]
        amount = event["amount"]

        # Step 2: Frozen account
        if acc_id in session.frozen_accounts:
            balance_after = session.balances[acc_id]
            resp = {
                "decision": Decision.DECLINE.value,
                "reason_codes": [ReasonCode.ACCOUNT_FROZEN.value],
                "matched_rules": [],
                "actions": [],
                "balance_after": balance_after,
                "explanation": f"DECLINE {ev_type} of {amount} Taka: account {acc_id} is frozen (ACCOUNT_FROZEN).",
            }
            session.events_by_seq[seq] = event
            session.history.append(event)
            return resp

        # Step 3: Insufficient funds
        if session.balances[acc_id] < amount:
            balance_after = session.balances[acc_id]
            resp = {
                "decision": Decision.DECLINE.value,
                "reason_codes": [ReasonCode.INSUFFICIENT_FUNDS.value],
                "matched_rules": [],
                "actions": [],
                "balance_after": balance_after,
                "explanation": (
                    f"DECLINE {ev_type} of {amount} Taka: available balance {balance_after} "
                    f"is less than {amount} (INSUFFICIENT_FUNDS)."
                ),
            }
            session.events_by_seq[seq] = event
            session.history.append(event)
            return resp

        # Step 4: Rule engine (history contains strictly earlier events at this point)
        decision, reason_codes, matched_rules, freeze_account, facts_out = self._evaluate_ruleset(
            session, event
        )

        # Step 5: Hold capacity check (Dhaka clock hour; capacity never returns within the hour)
        if decision == Decision.HOLD.value and not self._can_place_hold(session, event["ts"]):
            decision = Decision.APPROVE.value
            reason_codes = [ReasonCode.HOLD_CAPACITY_EXCEEDED.value]
            freeze_account = False

        # Steps 6 & 7: Apply freeze/balance/hold effects and store event in history
        balance_after, actions = self._apply_money_out(
            session, event, decision, freeze_account=freeze_account
        )
        explanation = self._format_explanation(decision, reason_codes, matched_rules, facts_out)

        resp = {
            "decision": decision,
            "reason_codes": reason_codes,
            "matched_rules": matched_rules,
            "actions": actions,
            "balance_after": balance_after,
            "facts": facts_out,
            "explanation": explanation,
        }
        session.events_by_seq[seq] = event
        session.history.append(event)
        return resp
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class FeatureSpec:
    event_types: frozenset[str]
    key_path: str
    agg: str  # "count", "sum", "max", "distinct", "mins_since", "latest_field"
    window_mins: int = 0
    include_current: bool = False
    target_path: str = ""
    filter_fn: Any = None


def _is_failed_login(ev: dict[str, Any]) -> bool:
    return is_json_bool(ev.get("success")) and ev["success"] is False


def _is_success_login(ev: dict[str, Any]) -> bool:
    return is_json_bool(ev.get("success")) and ev["success"] is True


def _is_big_txn(ev: dict[str, Any]) -> bool:
    amt = ev.get("amount")
    return is_json_int(amt) and amt >= 10000


def _is_small_card(ev: dict[str, Any]) -> bool:
    amt = ev.get("amount")
    return is_json_int(amt) and amt <= 100


def _is_new_cp_transfer(ev: dict[str, Any]) -> bool:
    cp = ev.get("counterparty")
    return not isinstance(cp, dict) or cp.get("first_seen") is None


def _build_feature_specs() -> dict[str, FeatureSpec]:
    out_types = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})
    tr_only = frozenset({"TRANSFER"})
    mfs_only = frozenset({"MFS_CASHOUT"})
    card_only = frozenset({"CARD_TXN"})
    bill_only = frozenset({"BILL_PAY"})
    login_only = frozenset({"LOGIN"})
    dev_only = frozenset({"DEVICE_CHANGE"})
    pwd_only = frozenset({"PASSWORD_RESET"})

    specs: dict[str, FeatureSpec] = {
        # Distinct / count / sum / max features (Rule Language §2, pp. 11–15)
        "f.agents_90m": FeatureSpec(mfs_only, "account_id", "distinct", 90, include_current=True, target_path="agent_id"),
        "f.bills_20m": FeatureSpec(bill_only, "account_id", "count", 20),
        "f.card_30m": FeatureSpec(card_only, "card_id", "count", 30),
        "f.card_cnt_5m": FeatureSpec(card_only, "card_id", "count", 5),
        "f.card_count_10m": FeatureSpec(card_only, "card_id", "count", 10),
        "f.card_max_120m": FeatureSpec(card_only, "card_id", "max", 120, include_current=True),
        "f.card_max_30m": FeatureSpec(card_only, "card_id", "max", 30),
        "f.card_txn_15m": FeatureSpec(card_only, "card_id", "count", 15),
        "f.cash_count_60m": FeatureSpec(mfs_only, "customer.id", "count", 60),
        "f.cash_max_45m": FeatureSpec(mfs_only, "account_id", "max", 45),
        "f.cashouts_10m": FeatureSpec(mfs_only, "account_id", "count", 10),
        "f.cp_senders_30m": FeatureSpec(tr_only, "counterparty.account_id", "distinct", 30, include_current=True, target_path="account_id"),
        "f.cust_amt_60m": FeatureSpec(frozenset({"TRANSFER", "LOGIN"}), "customer.id", "sum", 60),
        "f.dev_big_60m": FeatureSpec(frozenset({"TRANSFER", "MFS_CASHOUT"}), "device_id", "count", 60, filter_fn=_is_big_txn),
        "f.dev_fail_30m": FeatureSpec(login_only, "device_id", "count", 30, filter_fn=_is_failed_login),
        "f.dev_people_60m": FeatureSpec(frozenset({"LOGIN", "TRANSFER"}), "device_id", "distinct", 60, target_path="customer.id"),
        "f.devices_60m": FeatureSpec(login_only, "customer.id", "distinct", 60, target_path="device_id"),
        "f.failed_25m": FeatureSpec(login_only, "customer.id", "count", 25, filter_fn=_is_failed_login),
        # Latest-event field & mins_since_* features
        "f.last_memo": FeatureSpec(tr_only, "account_id", "latest_field", target_path="memo"),
        "f.last_out_memo": FeatureSpec(frozenset({"TRANSFER", "MFS_CASHOUT"}), "account_id", "latest_field", target_path="memo"),
        "f.last_reset_method": FeatureSpec(pwd_only, "customer.id", "latest_field", target_path="method"),
        "f.mins_since_device_change": FeatureSpec(dev_only, "customer.id", "mins_since"),
        "f.mins_since_fail": FeatureSpec(login_only, "customer.id", "mins_since", filter_fn=_is_failed_login),
        "f.mins_since_login": FeatureSpec(login_only, "customer.id", "mins_since", filter_fn=_is_success_login),
        "f.mins_since_out": FeatureSpec(out_types, "account_id", "mins_since"),
        "f.mins_since_reset": FeatureSpec(pwd_only, "customer.id", "mins_since"),
        "f.mins_since_sim_swap": FeatureSpec(frozenset({"SIM_SWAP"}), "customer.id", "mins_since"),
        "f.new_device": FeatureSpec(dev_only, "customer.id", "latest_field", target_path="new_device_id"),
        # Remaining outgoing & counterparty features
        "f.out_cnt_60m": FeatureSpec(out_types, "account_id", "count", 60),
        "f.out_new_sum_90m": FeatureSpec(tr_only, "account_id", "sum", 90, filter_fn=_is_new_cp_transfer),
        "f.out_sum_30m_inc": FeatureSpec(out_types, "account_id", "sum", 30, include_current=True),
        "f.payers_60m": FeatureSpec(tr_only, "counterparty.account_id", "distinct", 60, target_path="account_id"),
        "f.senders_15m": FeatureSpec(tr_only, "counterparty.account_id", "distinct", 15, include_current=True, target_path="account_id"),
        "f.senders_to_cp_60m": FeatureSpec(tr_only, "counterparty.account_id", "distinct", 60, include_current=True, target_path="account_id"),
        "f.small_card_10m": FeatureSpec(card_only, "card_id", "count", 10, filter_fn=_is_small_card),
        "f.tr_max_60m": FeatureSpec(tr_only, "account_id", "max", 60),
    }

    # Parameterized families (exact allowed N values only per Rule Language §2)
    for n in (20, 30, 45, 60):
        specs[f"f.failed_logins_{n}m"] = FeatureSpec(login_only, "customer.id", "count", n, filter_fn=_is_failed_login)
    for n in (10, 15, 20, 25, 30):
        specs[f"f.out_count_{n}m"] = FeatureSpec(out_types, "account_id", "count", n)
    for n in (15, 30, 60, 90):
        specs[f"f.out_sum_{n}m"] = FeatureSpec(out_types, "account_id", "sum", n)

    return specs


FEATURE_SPECS: dict[str, FeatureSpec] = _build_feature_specs()