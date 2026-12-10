from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

try:
    from app.compiler import CompileError, compile_rules
    from app.fraud_engine import NightWatchEngine
    from app.models import (
        ALL_EVENT_TYPES,
        MONEY_IN_TYPES,
        MONEY_OUT_TYPES,
        VALID_ENTRY_MODES,
        VALID_RAILS,
        VALID_VERDICTS,
    )
except ImportError:
    from compiler import CompileError, compile_rules
    from fraud_engine import NightWatchEngine
    from models import (
        ALL_EVENT_TYPES,
        MONEY_IN_TYPES,
        MONEY_OUT_TYPES,
        VALID_ENTRY_MODES,
        VALID_RAILS,
        VALID_VERDICTS,
    )


def _is_strict_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def _is_strict_bool(val: Any) -> bool:
    return isinstance(val, bool)


def _is_valid_iso_ts(val: Any) -> bool:
    if not isinstance(val, str) or not val.strip():
        return False
    if "T" not in val and " " not in val:
        return False
    try:
        datetime.fromisoformat(val)
        return True
    except ValueError:
        return False


def _canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _err(status_code: int, code: str) -> tuple[int, dict[str, str]]:
    return status_code, {"error": code}


@dataclass
class _SessionController:
    session_id: str
    gap_timeout_s: float
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    next_seq: int = 2
    completed: dict[int, tuple[str, int, dict[str, Any]]] = field(default_factory=dict)
    pending: dict[
        int, tuple[str, dict[str, Any], asyncio.Future[tuple[int, dict[str, Any]]]]
    ] = field(default_factory=dict)
    gap_timer_task: asyncio.Task[None] | None = None
    gap_target_seq: int | None = None


class NightWatchService:
    """HTTP validation, per-session sequencing, gap-timeout buffering, and engine dispatch."""

    def __init__(self) -> None:
        self.engine = NightWatchEngine()
        self._sessions: dict[str, _SessionController] = {}
        self._global_lock = asyncio.Lock()

    async def handle_event(self, raw_body: bytes) -> tuple[int, dict[str, Any]]:
        try:
            text = raw_body.decode("utf-8")
            payload = json.loads(text)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _err(400, "MALFORMED_JSON")

        if not isinstance(payload, dict):
            return _err(400, "MALFORMED_JSON")

        # 1. Envelope validation
        for req_field in ("session_id", "seq", "type", "ts"):
            if req_field not in payload or payload[req_field] is None:
                return _err(400, "MISSING_FIELD")

        sid = payload["session_id"]
        if not isinstance(sid, str) or not sid.strip():
            return _err(400, "INVALID_FIELD")

        seq = payload["seq"]
        if not _is_strict_int(seq) or seq < 1:
            return _err(400, "INVALID_FIELD")

        ev_type = payload["type"]
        if not isinstance(ev_type, str):
            return _err(400, "INVALID_FIELD")
        if ev_type not in ALL_EVENT_TYPES:
            return _err(400, "UNKNOWN_TYPE")

        ts = payload["ts"]
        if not _is_valid_iso_ts(ts):
            return _err(400, "INVALID_FIELD")

        canonical = _canonical_json(payload)

        # 2. SESSION_START lifecycle
        if ev_type == "SESSION_START":
            async with self._global_lock:
                existing = self._sessions.get(sid)
                if existing is not None:
                    async with existing.lock:
                        if seq in existing.completed:
                            prev_canon, prev_status, prev_body = existing.completed[seq]
                            if prev_canon == canonical:
                                return prev_status, prev_body
                            return _err(409, "PAYLOAD_MISMATCH")
                        return _err(409, "STALE_SEQ")

                if seq != 1:
                    return _err(400, "INVALID_FIELD")

                val_err = self._validate_session_start(payload)
                if val_err is not None:
                    return val_err

                cfg = payload["config"]
                try:
                    compiled = compile_rules(cfg["rules"])
                    self.engine.init_session(sid, cfg, compiled)
                    status, body = 200, self.engine._ack_response()
                except CompileError:
                    self.engine.init_session(sid, cfg, compiled_rules=None)
                    status, body = 422, {"error": "COMPILATION_FAILED"}

                ctrl = _SessionController(
                    session_id=sid,
                    gap_timeout_s=int(cfg["gap_timeout_ms"]) / 1000.0,
                    next_seq=2,
                )
                ctrl.completed[1] = (canonical, status, body)
                self._sessions[sid] = ctrl
                return status, body

        # 3. Non-SESSION_START events require an initialized session
        ctrl = self._sessions.get(sid)
        if ctrl is None:
            return _err(404, "UNKNOWN_SESSION")

        wait_fut: asyncio.Future[tuple[int, dict[str, Any]]] | None = None

        async with ctrl.lock:
            if seq in ctrl.completed:
                prev_canon, prev_status, prev_body = ctrl.completed[seq]
                if prev_canon == canonical:
                    return prev_status, prev_body
                return _err(409, "PAYLOAD_MISMATCH")

            if seq in ctrl.pending:
                pend_canon, _, pend_fut = ctrl.pending[seq]
                if pend_canon == canonical:
                    wait_fut = pend_fut
                else:
                    return _err(409, "PAYLOAD_MISMATCH")
            elif seq < ctrl.next_seq:
                return _err(409, "STALE_SEQ")
            elif seq == ctrl.next_seq:
                status, body = self._execute_single_event(sid, payload)
                ctrl.completed[seq] = (canonical, status, body)
                ctrl.next_seq += 1
                self._drain_contiguous(ctrl)
                self._refresh_gap_timer(ctrl)
                return status, body
            else:
                loop = asyncio.get_running_loop()
                wait_fut = loop.create_future()
                ctrl.pending[seq] = (canonical, payload, wait_fut)
                self._refresh_gap_timer(ctrl)

        assert wait_fut is not None
        return await wait_fut

    def _drain_contiguous(self, ctrl: _SessionController) -> None:
        while ctrl.next_seq in ctrl.pending:
            s = ctrl.next_seq
            p_canon, p_payload, p_fut = ctrl.pending.pop(s)
            p_status, p_body = self._execute_single_event(ctrl.session_id, p_payload)
            ctrl.completed[s] = (p_canon, p_status, p_body)
            ctrl.next_seq += 1
            if not p_fut.done():
                p_fut.set_result((p_status, p_body))

    def _refresh_gap_timer(self, ctrl: _SessionController) -> None:
        if not ctrl.pending:
            if ctrl.gap_timer_task is not None and not ctrl.gap_timer_task.done():
                ctrl.gap_timer_task.cancel()
            ctrl.gap_timer_task = None
            ctrl.gap_target_seq = None
            return

        target = min(ctrl.pending.keys())
        if ctrl.gap_timer_task is not None and not ctrl.gap_timer_task.done():
            if ctrl.gap_target_seq == target:
                return
            ctrl.gap_timer_task.cancel()

        ctrl.gap_target_seq = target
        ctrl.gap_timer_task = asyncio.create_task(
            self._gap_timeout_worker(ctrl, target, ctrl.gap_timeout_s)
        )

    async def _gap_timeout_worker(
        self, ctrl: _SessionController, target_seq: int, delay_s: float
    ) -> None:
        try:
            await asyncio.sleep(delay_s)
        except asyncio.CancelledError:
            return

        async with ctrl.lock:
            if ctrl.next_seq < target_seq and target_seq in ctrl.pending:
                ctrl.next_seq = target_seq
                self._drain_contiguous(ctrl)
            self._refresh_gap_timer(ctrl)

    def _validate_session_start(self, payload: dict[str, Any]) -> tuple[int, dict[str, str]] | None:
        if "config" not in payload or payload["config"] is None:
            return _err(400, "MISSING_FIELD")
        cfg = payload["config"]
        if not isinstance(cfg, dict):
            return _err(400, "INVALID_FIELD")

        for req in ("night_start", "night_end", "hold_capacity_per_hour", "gap_timeout_ms", "accounts", "rules"):
            if req not in cfg or cfg[req] is None:
                return _err(400, "MISSING_FIELD")

        if not _is_valid_iso_ts(cfg["night_start"]) or not _is_valid_iso_ts(cfg["night_end"]):
            return _err(400, "INVALID_FIELD")

        hold_cap = cfg["hold_capacity_per_hour"]
        if not _is_strict_int(hold_cap) or hold_cap < 0:
            return _err(400, "INVALID_FIELD")

        gap_ms = cfg["gap_timeout_ms"]
        if not _is_strict_int(gap_ms) or gap_ms < 0:
            return _err(400, "INVALID_FIELD")

        accounts = cfg["accounts"]
        if not isinstance(accounts, list):
            return _err(400, "INVALID_FIELD")

        seen_accs: set[str] = set()
        for acc in accounts:
            if not isinstance(acc, dict):
                return _err(400, "INVALID_FIELD")
            for f in ("account_id", "customer_id", "balance"):
                if f not in acc or acc[f] is None:
                    return _err(400, "MISSING_FIELD")
            acc_id = acc["account_id"]
            cust_id = acc["customer_id"]
            bal = acc["balance"]
            if not isinstance(acc_id, str) or not acc_id.strip():
                return _err(400, "INVALID_FIELD")
            if not isinstance(cust_id, str) or not cust_id.strip():
                return _err(400, "INVALID_FIELD")
            if not _is_strict_int(bal) or bal < 0:
                return _err(400, "INVALID_FIELD")
            if acc_id in seen_accs:
                return _err(400, "INVALID_FIELD")
            seen_accs.add(acc_id)

        if not isinstance(cfg["rules"], dict):
            return _err(400, "INVALID_FIELD")

        return None

    def _validate_in_session_event(
        self, sid: str, payload: dict[str, Any]
    ) -> tuple[int, dict[str, str]] | None:
        ev_type = payload["type"]

        if ev_type == "RULES_UPDATE":
            if "rules" not in payload or payload["rules"] is None:
                return _err(400, "MISSING_FIELD")
            if not isinstance(payload["rules"], dict):
                return _err(400, "INVALID_FIELD")
            return None

        if ev_type == "ANALYST_VERDICT":
            for req in ("ref_seq", "verdict"):
                if req not in payload or payload[req] is None:
                    return _err(400, "MISSING_FIELD")
            if not _is_strict_int(payload["ref_seq"]) or payload["ref_seq"] < 1:
                return _err(400, "INVALID_FIELD")
            if not isinstance(payload["verdict"], str) or payload["verdict"] not in VALID_VERDICTS:
                return _err(400, "INVALID_FIELD")
            return None

        if ev_type == "LOGIN":
            if "success" not in payload or payload["success"] is None:
                return _err(400, "MISSING_FIELD")
            if not _is_strict_bool(payload["success"]):
                return _err(400, "INVALID_FIELD")
            return None

        if ev_type in MONEY_IN_TYPES or ev_type in MONEY_OUT_TYPES:
            for req in ("account_id", "amount"):
                if req not in payload or payload[req] is None:
                    return _err(400, "MISSING_FIELD")
            acc_id = payload["account_id"]
            if not isinstance(acc_id, str) or not acc_id.strip():
                return _err(400, "INVALID_FIELD")
            if not self.engine.is_known_account(sid, acc_id):
                return _err(404, "UNKNOWN_ACCOUNT")

            amt = payload["amount"]
            if not _is_strict_int(amt) or amt <= 0:
                return _err(400, "INVALID_FIELD")

            if ev_type == "TRANSFER":
                if "rail" not in payload or payload["rail"] is None:
                    return _err(400, "MISSING_FIELD")
                rail = payload["rail"]
                if not isinstance(rail, str) or rail not in VALID_RAILS:
                    return _err(400, "INVALID_FIELD")
                if "counterparty" not in payload or payload["counterparty"] is None:
                    return _err(400, "MISSING_FIELD")
                cp = payload["counterparty"]
                if not isinstance(cp, dict) or "account_id" not in cp or cp["account_id"] is None:
                    return _err(400, "MISSING_FIELD")
                cp_acc = cp["account_id"]
                if not isinstance(cp_acc, str) or not cp_acc.strip():
                    return _err(400, "INVALID_FIELD")
                if rail == "INTERNAL" and not self.engine.is_known_account(sid, cp_acc):
                    return _err(404, "UNKNOWN_ACCOUNT")

            if ev_type == "CARD_TXN" and "entry_mode" in payload and payload["entry_mode"] is not None:
                if not isinstance(payload["entry_mode"], str) or payload["entry_mode"] not in VALID_ENTRY_MODES:
                    return _err(400, "INVALID_FIELD")

        return None

    def _execute_single_event(self, sid: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        val_err = self._validate_in_session_event(sid, payload)
        if val_err is not None:
            return val_err

        ev_type = payload["type"]
        if ev_type == "RULES_UPDATE":
            try:
                compiled = compile_rules(payload["rules"])
                self.engine.update_rules(sid, compiled)
                return 200, self.engine._ack_response()
            except CompileError:
                return _err(422, "COMPILATION_FAILED")

        body = self.engine.process_event(sid, payload)
        return 200, body


app = FastAPI(title="Byte City Night Watch API")
service = NightWatchService()


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/events")
@app.post("/event")
@app.post("/decide")
async def post_event(request: Request) -> JSONResponse:
    raw = await request.body()
    status_code, body = await service.handle_event(raw)
    return JSONResponse(status_code=status_code, content=body)
