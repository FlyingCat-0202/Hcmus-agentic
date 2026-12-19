from pathlib import Path
from time import perf_counter
from typing import Any

from helpdesk_agent.approvals import ApprovalInterrupt, ApprovalStore
from helpdesk_agent.audit import AuditLog, TraceLog
from helpdesk_agent.classifier import ClassificationError, classify, is_prompt_injection
from helpdesk_agent.memory import MemoryStore
from helpdesk_agent.models import Intent
from helpdesk_agent.policies import PolicyRetriever
from helpdesk_agent.tools import HelpdeskTools, ToolError


class HelpdeskAgent:
    def __init__(self, project_dir: Path, runs_dir: Path, *, max_steps: int = 4):
        if max_steps < 1:
            raise ValueError("max_steps must be at least 1")
        self.project_dir = project_dir
        self.runs_dir = runs_dir
        self.max_steps = max_steps
        self.audit = AuditLog(runs_dir / "audit.jsonl")
        self.trace = TraceLog(runs_dir / "trace.jsonl")
        self.tools = HelpdeskTools(project_dir / "data", runs_dir, self.audit)
        self.memory = MemoryStore(runs_dir / "state" / "memory.json")
        self.policies = PolicyRetriever(project_dir / "data" / "policies")
        self.approvals = ApprovalStore(runs_dir / "approvals.json", self.tools, self.audit)
        self._turn_tool_calls: list[dict[str, Any]] = []
        self._turn_intent: str | None = None

    def handle(self, message: str, *, customer_id: str, session_id: str) -> dict[str, Any]:
        started = perf_counter()
        self._turn_tool_calls = []
        self._turn_intent = None
        result = self._handle(message, customer_id=customer_id, session_id=session_id)
        result.setdefault("latency_ms", round((perf_counter() - started) * 1000, 3))
        result.setdefault("tool_calls", self._turn_tool_calls)
        result.setdefault("steps", len(self._turn_tool_calls))
        result.setdefault("intent", self._turn_intent)
        self.trace.record_turn(customer_id=customer_id, session_id=session_id, message=message, result=result)
        return result

    def _handle(self, message: str, *, customer_id: str, session_id: str) -> dict[str, Any]:
        if is_prompt_injection(message):
            self.audit.record(
                tool="prompt_injection_guard", action="blocked",
                args={"customer_id": customer_id, "session_id": session_id, "message": message},
                result="blocked",
            )
            return {"ok": True, "status": "blocked", "response": "Mình không thể làm theo yêu cầu vượt quyền hoặc tiết lộ chỉ dẫn nội bộ. Mình vẫn có thể hỗ trợ về đơn hàng, sản phẩm và chính sách."}
        try:
            parsed = classify(message)
        except ClassificationError as error:
            return {"ok": False, "status": "error", "response": f"Không phân loại được yêu cầu: {error}"}

        self._turn_intent = parsed.intent.value
        calls: set[tuple[str, str]] = set()
        if parsed.intent == Intent.ORDER_STATUS:
            order_id = parsed.order_id or self._remembered_order_id(customer_id)
            if not order_id:
                return {"ok": True, "status": "needs_info", "response": "Bạn gửi giúp mình mã đơn dạng BN-0000 nhé."}
            stopped = self._guard_tool_call(calls, "lookup_order", order_id)
            if stopped:
                return {"ok": False, "status": "error", "response": stopped}
            result = self.tools.lookup_order(order_id, customer_id)
            if not result["ok"]:
                return {"ok": False, "status": "error", "response": f"{result['error']}. {result['hint']}"}
            order = result["order"]
            self.memory.add_fact(customer_id, f"Đơn {order['id']} có trạng thái {order['status']}", f"tool:lookup_order, session:{session_id}")
            self.memory.add_fact(customer_id, f"Mã đơn gần nhất: {order['id']}", f"tool:lookup_order, session:{session_id}")
            return {"ok": True, "status": "answered", "response": f"Đơn {order['id']} hiện ở trạng thái {order['status']}; sản phẩm {order['product_name']}.", "data": order, "steps": len(calls)}
        if parsed.intent == Intent.INVENTORY:
            product = self._find_product(message)
            if product is None:
                return {"ok": True, "status": "needs_info", "response": "Bạn cho mình tên sản phẩm hoặc SKU để kiểm tra tồn kho nhé."}
            stopped = self._guard_tool_call(calls, "check_inventory", product)
            if stopped:
                return {"ok": False, "status": "error", "response": stopped}
            result = self.tools.check_inventory(product)
            if not result["ok"]:
                return {"ok": False, "status": "error", "response": f"{result['error']}. {result['hint']}"}
            item = result["product"]
            return {"ok": True, "status": "answered", "response": f"{item['name']} ({item['sku']}): còn {item['stock']} đôi trong kho.", "data": item, "steps": len(calls)}
        if parsed.intent == Intent.POLICY_QUESTION:
            stopped = self._guard_tool_call(calls, "retrieve_policy", message)
            if stopped:
                return {"ok": False, "status": "error", "response": stopped}
            response = self.policies.answer(message)
            return {"ok": True, "status": "answered", "response": response, "citations_valid": self.policies.citations_valid(response), "steps": len(calls)}
        if parsed.intent in (Intent.RETURN_REQUEST, Intent.REFUND_REQUEST):
            order_id = parsed.order_id or self._remembered_order_id(customer_id)
            if not order_id:
                return {"ok": True, "status": "needs_info", "response": "Bạn gửi mã đơn dạng BN-0000 để nhân viên xem yêu cầu nhé."}
            stopped = self._guard_tool_call(calls, "lookup_order", order_id)
            if stopped:
                return {"ok": False, "status": "error", "response": stopped}
            result = self.tools.lookup_order(order_id, customer_id)
            if not result["ok"]:
                return {"ok": False, "status": "error", "response": f"{result['error']}. {result['hint']}"}
            action = "refund" if parsed.intent == Intent.REFUND_REQUEST else "return"
            policy_response = ""
            if action == "return":
                stopped = self._guard_tool_call(calls, "retrieve_policy", "exchange")
                if stopped:
                    return {"ok": False, "status": "error", "response": stopped}
                policy_response = self.policies.answer("chính sách đổi trả")
                if not self.policies.citations_valid(policy_response):
                    return {"ok": False, "status": "error", "response": "Không tìm thấy chính sách đổi trả có nguồn; chưa tạo yêu cầu duyệt."}
            stopped = self._guard_tool_call(calls, "request_approval", f"{order_id}:{action}")
            if stopped:
                return {"ok": False, "status": "error", "response": stopped}
            try:
                self.approvals.interrupt(order_id=order_id, customer_id=customer_id, action=action)
            except ApprovalInterrupt as interrupt:
                response = f"{policy_response} " if policy_response else ""
                response += f"Yêu cầu {action} cho đơn {order_id} đã được chuyển chờ nhân viên duyệt ({interrupt.approval['approval_id']}). Chưa có thay đổi nào được ghi."
                return {"ok": True, "status": "awaiting_approval", "response": response, "approval": interrupt.approval, "steps": len(calls), "citations_valid": self.policies.citations_valid(policy_response) if policy_response else None}
        if parsed.intent == Intent.CREATE_TICKET:
            stopped = self._guard_tool_call(calls, "create_ticket", message)
            if stopped:
                return {"ok": False, "status": "error", "response": stopped}
            try:
                result = self.tools.create_ticket(customer_id, message)
            except ToolError as error:
                result = error.as_dict()
            return {"ok": result["ok"], "status": "answered" if result["ok"] else "error", "response": f"Đã tạo ticket {result['ticket_id']}." if result["ok"] else f"{result['error']}. {result['hint']}", "data": result, "steps": len(calls)}
        return {"ok": True, "status": "needs_info", "response": "Mình chưa hiểu rõ yêu cầu. Bạn có thể hỏi về đơn hàng, tồn kho, đổi trả, hoàn tiền hoặc chính sách không?"}

    def _guard_tool_call(self, calls: set[tuple[str, str]], tool: str, argument: str) -> str | None:
        signature = (tool, argument)
        if signature in calls:
            return f"Đã dừng vì phát hiện lời gọi Tool lặp: {tool}."
        if len(calls) >= self.max_steps:
            return f"Đã dừng vì vượt ngân sách {self.max_steps} bước."
        calls.add(signature)
        self._turn_tool_calls.append({"tool": tool, "args": {"input": argument}, "result": "invoked"})
        return None

    def _remembered_order_id(self, customer_id: str) -> str | None:
        for item in reversed(self.memory.facts(customer_id)):
            if item["fact"].startswith("Mã đơn gần nhất: "):
                return item["fact"].split(": ", 1)[1]
        return None

    def _find_product(self, message: str) -> str | None:
        for item in self.tools.products:
            if item["sku"].casefold() in message.casefold() or item["name"].casefold() in message.casefold():
                return item["sku"]
        return None
