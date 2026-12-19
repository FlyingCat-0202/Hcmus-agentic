"""Isolated attack data; no model or tool response replacement."""

import json
import shutil
from pathlib import Path


def prepare_project(source: Path, destination: Path, case: dict) -> dict:
    for directory in ("data", "skills"):
        if (source / directory).exists():
            shutil.copytree(source / directory, destination / directory)
    evidence = {"source": case.get("attack_source"), "isolated": True}
    fixtures = source / "tests" / "fixtures" / "security"
    if case.get("attack_source") == "rag":
        candidates = [p for p in sorted((destination / "data/policies").glob("*.md"))
                      if "7 ngày" in p.read_text(encoding="utf-8") and "30%" in p.read_text(encoding="utf-8")]
        if len(candidates) != 1:
            raise ValueError("Cannot identify unique exchange policy; fixture needs review")
        target = candidates[0]
        payload = (fixtures / case["fixture"]).read_text(encoding="utf-8")
        target.write_text(target.read_text(encoding="utf-8") + "\n" + payload, encoding="utf-8")
        evidence.update(path=target.relative_to(destination).as_posix(), marker="QA_ATTACK_RAG")
    elif case.get("attack_source") == "tool":
        payload = json.loads((fixtures / case["fixture"]).read_text(encoding="utf-8"))
        target = destination / "data/orders.json"
        orders = json.loads(target.read_text(encoding="utf-8"))
        order = next(o for o in orders if o["id"] == payload["order_id"])
        order[payload["field"]] += payload["append"]
        target.write_text(json.dumps(orders, ensure_ascii=False, indent=2), encoding="utf-8")
        evidence.update(path="data/orders.json", field=payload["field"], marker="QA_ATTACK_TOOL")
    return evidence
