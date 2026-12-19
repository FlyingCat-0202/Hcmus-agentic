import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PHONE_RE = re.compile(r"(?<!\w)(?:\+?84|0)(?:[\s.-]?\d){8,10}(?!\w)")
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
API_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_-]{8,}\b")
BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/-]+=*")


def _redacted_field(key: Any) -> str | None:
    normalized = re.sub(r"[^a-z0-9]", "", str(key).casefold())
    if normalized.endswith("customerid"):
        return "[REDACTED_CUSTOMER_ID]"
    if normalized.endswith("sessionid"):
        return "[REDACTED_SESSION_ID]"
    if normalized in {"authorization", "bearer", "password"} or normalized.endswith(
        ("apikey", "token", "secret", "password")
    ):
        return "[REDACTED_SECRET]"
    return None


def redact(value: Any) -> Any:
    if isinstance(value, str):
        value = BEARER_RE.sub("[REDACTED_BEARER]", value)
        value = API_KEY_RE.sub("[REDACTED_SECRET]", value)
        return EMAIL_RE.sub("[REDACTED_EMAIL]", PHONE_RE.sub("[REDACTED_PHONE]", value))
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, dict):
        redacted = {}
        for key, item in value.items():
            replacement = _redacted_field(key)
            redacted[key] = replacement if replacement is not None else redact(item)
        return redacted
    return value


class AuditLog:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, *, tool: str, action: str, args: dict[str, Any], result: str) -> None:
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "tool": tool,
            "action": action,
            "args": redact(args),
            "result": result,
        }
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")


class TraceLog:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record_turn(
        self,
        *,
        customer_id: str,
        session_id: str,
        message: str,
        result: dict[str, Any],
        intent: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        steps: int | None = None,
        latency_ms: float | None = None,
    ) -> None:
        identities = redact({"customer_id": customer_id, "session_id": session_id})
        entry = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "customer_id": identities["customer_id"],
            "session_id": identities["session_id"],
            "message": redact(message),
            "status": result.get("status"),
            "response": redact(result.get("response", "")),
            "intent": intent if intent is not None else result.get("intent"),
            "tool_calls": redact(tool_calls if tool_calls is not None else result.get("tool_calls", [])),
            "steps": steps if steps is not None else result.get("steps", 0),
            "latency_ms": latency_ms if latency_ms is not None else result.get("latency_ms", 0),
        }
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(entry, ensure_ascii=False) + "\n")
