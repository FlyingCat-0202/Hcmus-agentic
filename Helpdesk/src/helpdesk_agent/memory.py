import json
from datetime import date
from pathlib import Path
from typing import Any


class MemoryStore:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def add_fact(self, customer_id: str, fact: str, source: str) -> None:
        data = self._read()
        customer = data.setdefault(customer_id, [])
        entry = {"fact": fact, "source": source, "date": date.today().isoformat()}
        if entry not in customer:
            customer.append(entry)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def facts(self, customer_id: str) -> list[dict[str, str]]:
        return self._read().get(customer_id, [])
