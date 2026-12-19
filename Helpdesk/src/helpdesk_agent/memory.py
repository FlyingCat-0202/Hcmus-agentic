import json
import re
from datetime import date
from pathlib import Path
from typing import Any

SHOE_SIZE_RE = re.compile(r"\b(?:size|cỡ)\s*(3[5-9]|4[0-6])\b", re.IGNORECASE)
PHONE_RE = re.compile(r"(?<!\w)(?:\+?84|0)(?:[\s.-]?\d){8,10}(?!\w)")


def truncate_text(text: str, max_chars: int = 800) -> str:
    """Keep tool output or message content within a fixed character budget."""
    if max_chars < 1 or len(text) <= max_chars:
        return text
    marker = " ...[truncated]"
    keep = max(0, max_chars - len(marker))
    return text[:keep].rstrip() + marker


def compact_history(
    turns: list[dict[str, str]],
    *,
    max_turns: int = 6,
    max_chars: int = 2000,
    keep_recent: int = 4,
) -> list[dict[str, str]]:
    """Compact older turns into a single checkpoint summary when history exceeds budget."""
    if not turns:
        return []
    total_chars = sum(len(item.get("content", "")) for item in turns)
    if len(turns) <= max_turns and total_chars <= max_chars:
        return list(turns)

    recent = [
        {"role": item["role"], "content": truncate_text(item.get("content", ""), 400)}
        for item in turns[-keep_recent:]
    ]
    older = turns[:-keep_recent]
    if not older:
        return recent

    kept_lines: list[str] = []
    for item in older:
        snippet = truncate_text(" ".join(item.get("content", "").split()), 120)
        if snippet:
            kept_lines.append(f"{item['role']}: {snippet}")
    summary = "Checkpoint rút gọn (" + str(len(older)) + " lượt cũ): " + " | ".join(kept_lines[-4:])
    summary = truncate_text(summary, 500)
    return [{"role": "summary", "content": summary}, *recent]


class MemoryStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, data: dict[str, Any]) -> None:
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def add_fact(self, customer_id: str, fact: str, source: str) -> None:
        data = self._read()
        customer = data.setdefault(customer_id, [])
        entry = {"fact": fact, "source": source, "date": date.today().isoformat()}
        if entry not in customer:
            customer.append(entry)
        self._write(data)

    def extract_and_save_facts(self, customer_id: str, message: str, source: str) -> list[str]:
        saved: list[str] = []
        size_match = SHOE_SIZE_RE.search(message)
        if size_match:
            fact = f"Cỡ giày thường dùng: {size_match.group(1)}"
            self.add_fact(customer_id, fact, source)
            saved.append(fact)
        phone_match = PHONE_RE.search(message)
        if phone_match:
            fact = f"Đã cung cấp số điện thoại liên hệ ({source})"
            self.add_fact(customer_id, fact, source)
            saved.append(fact)
        return saved

    def facts(self, customer_id: str) -> list[dict[str, str]]:
        return self._read().get(customer_id, [])

    def recent_facts(self, customer_id: str, *, limit: int = 5) -> list[dict[str, str]]:
        if limit < 1:
            return []
        return self.facts(customer_id)[-limit:]

    def _sessions_path(self) -> Path:
        return self.path.with_name("sessions.json")

    def _read_sessions(self) -> dict[str, list[dict[str, str]]]:
        path = self._sessions_path()
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _session_key(session_id: str, customer_id: str | None) -> str | None:
        if not customer_id:
            return None
        return f"{customer_id}::{session_id}"

    def append_turn(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        customer_id: str | None = None,
        max_turns: int = 6,
        max_chars: int = 2000,
    ) -> list[dict[str, str]]:
        key = self._session_key(session_id, customer_id) or session_id
        sessions = self._read_sessions()
        turns = sessions.get(key, [])
        turns.append({"role": role, "content": truncate_text(content, 800)})
        compacted = compact_history(turns, max_turns=max_turns, max_chars=max_chars)
        sessions[key] = compacted
        self._sessions_path().write_text(json.dumps(sessions, ensure_ascii=False, indent=2), encoding="utf-8")
        return compacted

    def session_history(self, session_id: str, *, customer_id: str | None = None) -> list[dict[str, str]]:
        key = self._session_key(session_id, customer_id)
        if key is None:
            return []
        return self._read_sessions().get(key, [])
