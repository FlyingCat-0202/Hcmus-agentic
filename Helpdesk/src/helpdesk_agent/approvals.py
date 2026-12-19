import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4

from helpdesk_agent.audit import AuditLog


class ApprovalInterrupt(Exception):
    def __init__(self, approval: dict[str, Any]):
        super().__init__(approval["approval_id"])
        self.approval = approval


class ApprovalStore:
    def __init__(self, path: Path, tools: Any, audit: AuditLog):
        self.path = path
        self.lock_path = path.with_suffix(path.suffix + ".lock")
        self.tools = tools
        self.audit = audit
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with self.lock_path.open("a+b") as lock_file:
            if os.name == "nt":
                import msvcrt

                lock_file.seek(0, os.SEEK_END)
                if lock_file.tell() == 0:
                    lock_file.write(b"\0")
                    lock_file.flush()
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                if os.name == "nt":
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)

    def _read(self) -> dict[str, Any]:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def _write(self, items: dict[str, Any]) -> None:
        self.path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def interrupt(self, *, order_id: str, customer_id: str, action: str, reason: str = "") -> dict[str, Any]:
        with self._locked():
            approval = {
                "approval_id": f"A-{uuid4().hex[:8].upper()}",
                "order_id": order_id,
                "customer_id": customer_id,
                "action": action,
                "reason": reason.strip(),
                "status": "pending",
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            items = self._read()
            items[approval["approval_id"]] = approval
            self._write(items)
            self.audit.record(
                tool="request_approval",
                action="write",
                args={
                    "approval_id": approval["approval_id"],
                    "order_id": order_id,
                    "action": action,
                    "reason": approval["reason"],
                },
                result="pending",
            )
            raise ApprovalInterrupt(approval)

    def list_pending(self) -> list[dict[str, Any]]:
        with self._locked():
            return [item for item in self._read().values() if item["status"] == "pending"]

    def decide(self, approval_id: str, approve: bool) -> dict[str, Any]:
        with self._locked():
            return self._decide_locked(approval_id, approve)

    def _decide_locked(self, approval_id: str, approve: bool) -> dict[str, Any]:
        items = self._read()
        approval = items.get(approval_id)
        if not approval or approval["status"] != "pending":
            return {"ok": False, "error": "Approval not found or already decided", "hint": "List pending approvals and retry."}
        approval["status"] = "approved" if approve else "rejected"
        approval["decided_at"] = datetime.now(timezone.utc).isoformat()
        decision = approval["status"]
        if approve:
            if approval.get("action") not in {"return", "refund"}:
                approval["status"] = "failed"
                self._write(items)
                self.audit.record(
                    tool="approved_order_action",
                    action="denied",
                    args={"approval_id": approval_id, "order_id": approval["order_id"], "action": approval.get("action")},
                    result="invalid_action",
                )
                return {"ok": False, "error": "Unsupported approval action", "hint": "Only return or refund actions are allowed."}
            order_result = self.tools.lookup_order(
                approval["order_id"], approval["customer_id"]
            )
            if not order_result["ok"]:
                approval["status"] = "failed"
                self._write(items)
                self.audit.record(
                    tool="approved_order_action",
                    action="denied",
                    args={
                        "approval_id": approval_id,
                        "order_id": approval["order_id"],
                        "customer_id": approval["customer_id"],
                    },
                    result="denied",
                )
                return {"ok": False, "error": order_result["error"], "hint": order_result["hint"]}
            order = order_result["order"]
            if order.get("customer_id") and order["customer_id"] != approval["customer_id"]:
                approval["status"] = "failed"
                self._write(items)
                self.audit.record(
                    tool="approved_order_action",
                    action="denied",
                    args={
                        "approval_id": approval_id,
                        "order_id": approval["order_id"],
                        "customer_id": approval["customer_id"],
                    },
                    result="denied",
                )
                return {
                    "ok": False,
                    "error": "Order does not belong to approval customer",
                    "hint": "Verify customer ownership before approving this action.",
                }
            transaction = {
                "approval_id": approval_id,
                "order_id": approval["order_id"],
                "customer_id": approval["customer_id"],
                "action": approval["action"],
                "status": "approved",
                "decided_at": approval["decided_at"],
            }
            transaction_path = self.path.parent / "transactions.jsonl"
            try:
                already_recorded = False
                if transaction_path.exists():
                    with transaction_path.open("r", encoding="utf-8") as file:
                        already_recorded = any(
                            json.loads(line).get("approval_id") == approval_id
                            for line in file
                            if line.strip()
                        )
                if not already_recorded:
                    with transaction_path.open("a", encoding="utf-8") as file:
                        file.write(json.dumps(transaction, ensure_ascii=False) + "\n")
                self.audit.record(
                    tool="approved_order_action",
                    action="write",
                    args={"approval_id": approval_id, "order_id": approval["order_id"], "action": approval["action"]},
                    result="ok",
                )
            except OSError as error:
                approval["status"] = "failed"
                self._write(items)
                return {"ok": False, "error": "Approved action could not be recorded", "hint": str(error)}
        self._write(items)
        self.audit.record(
            tool="decide_approval",
            action="write",
            args={"approval_id": approval_id, "order_id": approval["order_id"], "decision": decision},
            result=decision,
        )
        return {"ok": True, "approval": approval, "error": None, "hint": ""}
