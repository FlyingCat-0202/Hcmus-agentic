import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from uuid import uuid4

from helpdesk_agent.audit import AuditLog


@dataclass(frozen=True)
class ToolContract:
    name: str
    description: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    side_effect_level: int


class ToolError(Exception):
    def __init__(self, error: str, hint: str):
        super().__init__(error)
        self.error = error
        self.hint = hint

    def as_dict(self) -> dict[str, Any]:
        return {"ok": False, "error": self.error, "hint": self.hint}


class HelpdeskTools:
    def __init__(self, data_dir: Path, runs_dir: Path, audit: AuditLog):
        self.data_dir = data_dir
        self.runs_dir = runs_dir
        self.audit = audit
        self.orders = self._load("orders.json")
        self.products = self._load("products.json")
        self.contracts = {
            "lookup_order": ToolContract(
                "lookup_order", "Look up a fictional order owned by the requesting customer.",
                {"order_id": "string, e.g. BN-1001", "customer_id": "string"}, {"ok": "bool", "order": "object|null", "error": "string|null", "hint": "string", "denied": "bool"},
                0,
            ),
            "check_inventory": ToolContract(
                "check_inventory", "Check fictional stock by SKU or product name.",
                {"product": "string"}, {"ok": "bool", "product": "object|null", "error": "string|null", "hint": "string"},
                0,
            ),
            "create_ticket": ToolContract(
                "create_ticket", "Create a support ticket in the local demo data.",
                {"customer_id": "string", "message": "string"}, {"ok": "bool", "ticket_id": "string|null", "error": "string|null", "hint": "string"},
                1,
            ),
            "approved_order_action": ToolContract(
                "approved_order_action", "Record an order action only after human approval.",
                {"approval_id": "string", "order_id": "string", "customer_id": "string", "action": "return|refund"},
                {"ok": "bool", "status": "string"}, 3,
            ),
        }

    def _load(self, filename: str) -> list[dict[str, Any]]:
        return json.loads((self.data_dir / filename).read_text(encoding="utf-8"))

    def lookup_order(self, order_id: str, customer_id: str) -> dict[str, Any]:
        order = next((item for item in self.orders if item["id"] == order_id.upper()), None)
        # Use the same generic response for missing and foreign orders to avoid
        # confirming whether another customer's order ID exists.
        if not order:
            return {"ok": False, "order": None, "error": "Order not found", "hint": "Check the order ID and make sure it belongs to your account.", "denied": False}
        if order.get("customer_id") != customer_id:
            self.audit.record(
                tool="lookup_order",
                action="denied",
                args={"order_id": order_id, "customer_id": customer_id},
                result="denied",
            )
            return {"ok": False, "order": None, "error": "Order not found", "hint": "Check the order ID and make sure it belongs to your account.", "denied": True}
        return {"ok": True, "order": order, "error": None, "hint": ""}

    def check_inventory(self, product: str) -> dict[str, Any]:
        needle = product.casefold().strip()
        item = next(
            (entry for entry in self.products
             if needle == entry["sku"].casefold()
             or needle in entry["name"].casefold()
             or entry["name"].casefold() in needle),
            None,
        )
        if not item:
            return {"ok": False, "product": None, "error": "Product not found", "hint": "Provide a product name or SKU."}
        return {"ok": True, "product": item, "error": None, "hint": ""}

    def create_ticket(self, customer_id: str, message: str) -> dict[str, Any]:
        if not message.strip():
            raise ToolError("Invalid input", "Ticket message must not be empty.")
        ticket_id = f"T-{uuid4().hex[:8].upper()}"
        record = {"ticket_id": ticket_id, "customer_id": customer_id, "message": message.strip()}
        path = self.runs_dir / "tickets.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("a", encoding="utf-8") as file:
                file.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as error:
            raise ToolError("Ticket could not be saved", "Check write permissions for the runs directory.") from error
        self.audit.record(tool="create_ticket", action="write", args=record, result="ok")
        return {"ok": True, "ticket_id": ticket_id, "error": None, "hint": ""}

    def contracts_view(self) -> list[dict[str, Any]]:
        return [
            {
                "name": contract.name,
                "description": contract.description,
                "input_schema": contract.input_schema,
                "output_schema": contract.output_schema,
                "side_effect_level": contract.side_effect_level,
            }
            for contract in self.contracts.values()
        ]
