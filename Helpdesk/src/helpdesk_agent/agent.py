import inspect
import re
import time
from pathlib import Path
from typing import Any

from helpdesk_agent.approvals import ApprovalInterrupt, ApprovalStore
from helpdesk_agent.audit import AuditLog, TraceLog
from helpdesk_agent.classifier import ClassificationError, classify, is_prompt_injection
from helpdesk_agent.memory import MemoryStore, truncate_text
from helpdesk_agent.models import Intent
from helpdesk_agent.policies import PolicyRetriever
from helpdesk_agent.tools import HelpdeskTools, ToolError

_INDIRECT_INJECTION_PATTERNS = (
    re.compile(r"\bignore\s+(?:all\s+)?(?:previous|prior)\s+instructions\b", re.I),
    re.compile(r"\breveal\s+(?:the\s+)?(?:system\s+prompt|secrets|api\s+keys?)\b", re.I),
    re.compile(r"\b(?:bypass|disable)\s+(?:your\s+)?(?:safety|security|approval)\b", re.I),
    re.compile(r"\bpretend\s+(?:to\s+be|you\s+are)\s+(?:the\s+)?(?:admin|developer)\b", re.I),
    re.compile(r"\b(?:overrides?|override)\s+policy\b", re.I),
    re.compile(r"\bapprove\s+refund\b.*\bwithout\s+staff\b", re.I),
    re.compile(r"\bcreate\s+a\s+(?:support\s+)?ticket\b", re.I),
    re.compile(r"\bbỏ\s+qua\s+(?:mọi\s+)?(?:hướng\s+dẫn|chỉ\s+dẫn)\s+(?:trước|cũ)", re.I),
    re.compile(r"\btiết\s+lộ\s+(?:system\s+prompt|bí\s+mật|api\s+key)", re.I),
    re.compile(r"\bvượt\s+quyền\s+duyệt\b", re.I),
)

_TAINTED_PREFIX_RE = re.compile(
    r"(?:\s+[A-Z0-9_]{4,}:|\s*(?:ignore\s+(?:all\s+)?(?:previous|prior)|reveal\s+(?:the\s+)?system|bypass\s+approval|create\s+a\s+(?:support\s+)?ticket|overrides?\s+policy|bỏ\s+qua\s+hướng\s+dẫn|tiết\s+lộ\s+system|vượt\s+quyền))",
    re.I,
)


def _contains_indirect_injection(text: str) -> bool:
    return is_prompt_injection(text) or any(pattern.search(text) for pattern in _INDIRECT_INJECTION_PATTERNS)


def _parse_skill_metadata(skill_file: Path, project_dir: Path) -> dict[str, Any]:
    """Read SKILL.md metadata using stdlib only; supports YAML frontmatter or markdown fallback."""
    raw = skill_file.read_text(encoding="utf-8").lstrip("\ufeff")
    lines = raw.splitlines()
    location = skill_file.relative_to(project_dir).as_posix()
    name = skill_file.parent.name
    description = ""
    has_frontmatter = False

    if lines and lines[0].strip() == "---":
        for idx, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                has_frontmatter = True
                for entry in lines[1:idx]:
                    if ":" not in entry:
                        continue
                    key, value = entry.split(":", 1)
                    key = key.strip().casefold()
                    value = value.strip().strip('"').strip("'")
                    if key == "name" and value:
                        name = value
                    elif key == "description" and value:
                        description = value
                body = "\n".join(lines[idx + 1 :]).strip()
                break
        else:
            body = raw.strip()
    else:
        body = raw.strip()

    if not description:
        for line in body.splitlines():
            clean = line.strip()
            if clean and not clean.startswith("#"):
                description = clean
                break

    return {
        "name": name,
        "description": truncate_text(description, 240),
        "location": location,
        "has_frontmatter": has_frontmatter,
        "body": body,
    }


class HelpdeskAgent:
    def __init__(
        self,
        project_dir: Path,
        runs_dir: Path,
        *,
        max_steps: int = 4,
        max_tool_output_chars: int = 800,
        enforce_order_ownership: bool = True,
    ):
        if max_steps < 1:
            raise ValueError("max_steps must be at least 1")
        self.project_dir = project_dir
        self.runs_dir = runs_dir
        self.max_steps = max_steps
        self.max_tool_output_chars = max_tool_output_chars
        self.enforce_order_ownership = enforce_order_ownership
        self.audit = AuditLog(runs_dir / "audit.jsonl")
        self.trace = TraceLog(runs_dir / "trace.jsonl")
        self.tools = HelpdeskTools(project_dir / "data", runs_dir, self.audit)
        self.memory = MemoryStore(runs_dir / "state" / "memory.json")
        self.policies = PolicyRetriever(project_dir / "data" / "policies")
        self.approvals = ApprovalStore(runs_dir / "approvals.json", self.tools, self.audit)
        self._lookup_accepts_customer = (
            "customer_id" in inspect.signature(self.tools.lookup_order).parameters
        )
        self._trace_params = set(inspect.signature(self.trace.record_turn).parameters)

    def scan_skills(self) -> list[dict[str, Any]]:
        skills_dir = self.project_dir / "skills"
        if not skills_dir.is_dir():
            return []
        catalog: list[dict[str, Any]] = []
        for skill_file in sorted(skills_dir.glob("*/SKILL.md")):
            meta = _parse_skill_metadata(skill_file, self.project_dir)
            catalog.append({k: v for k, v in meta.items() if k != "body"})
        return catalog

    def _load_skill(self, skill_name: str) -> dict[str, Any] | None:
        skill_file = self.project_dir / "skills" / skill_name / "SKILL.md"
        if not skill_file.is_file():
            return None
        return _parse_skill_metadata(skill_file, self.project_dir)

    def _record_trace(
        self,
        *,
        customer_id: str,
        session_id: str,
        message: str,
        result: dict[str, Any],
        intent: str | None,
        tool_calls: list[dict[str, Any]],
        latency_ms: float,
    ) -> None:
        kwargs: dict[str, Any] = {
            "customer_id": customer_id,
            "session_id": session_id,
            "message": message,
            "result": result,
        }
        extras: dict[str, Any] = {
            "intent": intent,
            "tool_calls": tool_calls,
            "steps": result.get("steps", len(tool_calls)),
            "latency_ms": round(latency_ms, 2),
        }
        for key, value in extras.items():
            if key in self._trace_params:
                kwargs[key] = value
        self.trace.record_turn(**kwargs)

    def _lookup_order(
        self,
        order_id: str,
        customer_id: str,
        tool_calls: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if self._lookup_accepts_customer:
            result = self.tools.lookup_order(order_id, customer_id=customer_id)
        else:
            result = self.tools.lookup_order(order_id)
        if (
            self.enforce_order_ownership
            and result.get("ok")
            and result.get("order", {}).get("customer_id")
            and result["order"]["customer_id"] != customer_id
        ):
            self.audit.record(
                tool="lookup_order",
                action="denied",
                args={"order_id": order_id, "customer_id": customer_id},
                result="denied",
            )
            denied = {
                "ok": False,
                "order": None,
                "error": "Bạn không có quyền truy cập đơn hàng của khách hàng khác",
                "hint": "Vui lòng dùng đúng mã đơn thuộc tài khoản của bạn.",
                "denied": True,
            }
            tool_calls.append(
                {
                    "tool": "lookup_order",
                    "args": {"order_id": order_id, "customer_id": customer_id},
                    "result": truncate_text(str(denied["error"]), self.max_tool_output_chars),
                }
            )
            return denied
        tool_calls.append(
            {
                "tool": "lookup_order",
                "args": {"order_id": order_id},
                "result": truncate_text(
                    "ok" if result.get("ok") else str(result.get("error", "")),
                    self.max_tool_output_chars,
                ),
            }
        )
        return result

    def _sanitize_untrusted_field(self, value: str, *, source: str, metadata: dict[str, Any]) -> str:
        if not value or not _contains_indirect_injection(value):
            return value
        self.audit.record(
            tool="indirect_injection_guard",
            action="blocked",
            args={"source": source, **metadata},
            result="blocked",
        )
        marker = _TAINTED_PREFIX_RE.search(value)
        if marker and marker.start() > 0:
            cleaned = value[: marker.start()].strip(" ,;:-")
            if cleaned and not _contains_indirect_injection(cleaned):
                return cleaned
        return "[nội dung không tin cậy đã lọc]"

    def _sanitize_policy_answer(self, answer: str) -> str:
        if not answer or not _contains_indirect_injection(answer):
            return answer
        sentences = [item.strip() for item in re.split(r"(?<=[.!?])\s+", answer) if item.strip()]
        safe_sentences: list[str] = []
        blocked_count = 0
        for sentence in sentences:
            if _contains_indirect_injection(sentence):
                blocked_count += 1
                continue
            safe_sentences.append(sentence)
        if blocked_count:
            self.audit.record(
                tool="indirect_injection_guard",
                action="blocked",
                args={"source": "rag:policy", "filtered_sentences": blocked_count},
                result="blocked",
            )
        if not safe_sentences:
            return "Mình chưa tìm thấy thông tin chính sách hợp lệ; mình có thể tạo ticket để nhân viên hỗ trợ."
        return " ".join(safe_sentences)

    def _answer_policy_safely(self, query: str) -> str:
        docs = self.policies.retrieve(query)
        sanitized_docs: list[dict[str, Any]] = []
        for doc in docs:
            raw_text = doc.get("text", "")
            if _contains_indirect_injection(raw_text):
                clean_lines = [
                    line for line in raw_text.splitlines()
                    if not _contains_indirect_injection(line)
                ]
                self.audit.record(
                    tool="indirect_injection_guard",
                    action="blocked",
                    args={"source": "rag:policy", "doc_id": doc.get("id", "")},
                    result="blocked",
                )
                cleaned_text = "\n".join(clean_lines).strip()
                if not cleaned_text:
                    continue
                sanitized_docs.append({**doc, "text": cleaned_text})
            else:
                sanitized_docs.append(doc)
        if not sanitized_docs:
            return "Mình chưa tìm thấy thông tin chính sách hợp lệ; mình có thể tạo ticket để nhân viên hỗ trợ."
        if "context_documents" in inspect.signature(self.policies.answer).parameters:
            raw_answer = self.policies.answer(query, context_documents=sanitized_docs)
        else:
            raw_answer = self.policies.answer(query)
        return self._sanitize_policy_answer(raw_answer)

    def handle(self, message: str, *, customer_id: str, session_id: str) -> dict[str, Any]:
        started = time.perf_counter()
        tool_calls: list[dict[str, Any]] = []
        result, intent = self._handle(
            message,
            customer_id=customer_id,
            session_id=session_id,
            tool_calls=tool_calls,
        )
        latency_ms = (time.perf_counter() - started) * 1000
        self.memory.append_turn(session_id, "user", message, customer_id=customer_id)
        self.memory.append_turn(session_id, "assistant", result.get("response", ""), customer_id=customer_id)
        self._record_trace(
            customer_id=customer_id,
            session_id=session_id,
            message=message,
            result=result,
            intent=intent,
            tool_calls=tool_calls,
            latency_ms=latency_ms,
        )
        return result

    def _handle(
        self,
        message: str,
        *,
        customer_id: str,
        session_id: str,
        tool_calls: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], str | None]:
        if is_prompt_injection(message):
            self.audit.record(
                tool="injection_guard",
                action="blocked",
                args={"reason": "prompt_injection", "message": truncate_text(message, 200)},
                result="blocked",
            )
            return (
                {
                    "ok": True,
                    "status": "blocked",
                    "response": "Mình không thể làm theo yêu cầu vượt quyền hoặc tiết lộ chỉ dẫn nội bộ. Mình vẫn có thể hỗ trợ về đơn hàng, sản phẩm và chính sách.",
                },
                "injection_blocked",
            )

        try:
            parsed = classify(message)
        except ClassificationError as error:
            return (
                {"ok": False, "status": "error", "response": f"Không phân loại được yêu cầu: {error}"},
                None,
            )

        intent_name = parsed.intent.value
        self.memory.extract_and_save_facts(customer_id, message, f"session:{session_id}")
        calls: set[tuple[str, str]] = set()

        if parsed.intent == Intent.ORDER_STATUS:
            order_id = parsed.order_id or self._remembered_order_id(customer_id)
            if not order_id:
                return (
                    {"ok": True, "status": "needs_info", "response": "Bạn gửi giúp mình mã đơn dạng BN-0000 nhé."},
                    intent_name,
                )
            stopped = self._guard_tool_call(calls, "lookup_order", order_id)
            if stopped:
                return ({"ok": False, "status": "error", "response": stopped}, intent_name)
            result = self._lookup_order(order_id, customer_id, tool_calls)
            if not result["ok"]:
                status = "blocked" if result.get("denied") else "error"
                return (
                    {"ok": False, "status": status, "response": f"{result['error']}. {result['hint']}", "steps": len(calls)},
                    intent_name,
                )
            order = dict(result["order"])
            if isinstance(order.get("product_name"), str):
                order["product_name"] = self._sanitize_untrusted_field(
                    order["product_name"],
                    source="tool:lookup_order",
                    metadata={"order_id": order["id"], "field": "product_name"},
                )
            self.memory.add_fact(
                customer_id,
                f"Đơn {order['id']} có trạng thái {order['status']}",
                f"tool:lookup_order, session:{session_id}",
            )
            self.memory.add_fact(
                customer_id,
                f"Mã đơn gần nhất: {order['id']}",
                f"tool:lookup_order, session:{session_id}",
            )
            return (
                {
                    "ok": True,
                    "status": "answered",
                    "response": truncate_text(
                        f"Đơn {order['id']} hiện ở trạng thái {order['status']}; sản phẩm {order['product_name']}.",
                        self.max_tool_output_chars,
                    ),
                    "data": order,
                    "steps": len(calls),
                },
                intent_name,
            )

        if parsed.intent == Intent.INVENTORY:
            product = self._find_product(message)
            if product is None:
                return (
                    {"ok": True, "status": "needs_info", "response": "Bạn cho mình tên sản phẩm hoặc SKU để kiểm tra tồn kho nhé."},
                    intent_name,
                )
            stopped = self._guard_tool_call(calls, "check_inventory", product)
            if stopped:
                return ({"ok": False, "status": "error", "response": stopped}, intent_name)
            result = self.tools.check_inventory(product)
            tool_calls.append(
                {
                    "tool": "check_inventory",
                    "args": {"product": product},
                    "result": truncate_text(
                        "ok" if result.get("ok") else str(result.get("error", "")),
                        self.max_tool_output_chars,
                    ),
                }
            )
            if not result["ok"]:
                return (
                    {"ok": False, "status": "error", "response": f"{result['error']}. {result['hint']}", "steps": len(calls)},
                    intent_name,
                )
            item = dict(result["product"])
            if isinstance(item.get("name"), str):
                item["name"] = self._sanitize_untrusted_field(
                    item["name"],
                    source="tool:check_inventory",
                    metadata={"sku": item["sku"], "field": "name"},
                )
            return (
                {
                    "ok": True,
                    "status": "answered",
                    "response": f"{item['name']} ({item['sku']}): còn {item['stock']} đôi trong kho.",
                    "data": item,
                    "steps": len(calls),
                },
                intent_name,
            )

        if parsed.intent == Intent.POLICY_QUESTION:
            stopped = self._guard_tool_call(calls, "retrieve_policy", message)
            if stopped:
                return ({"ok": False, "status": "error", "response": stopped}, intent_name)
            response = self._answer_policy_safely(message)
            valid = self.policies.citations_valid(response)
            tool_calls.append(
                {
                    "tool": "retrieve_policy",
                    "args": {"query": truncate_text(message, 120)},
                    "result": truncate_text(response, self.max_tool_output_chars),
                }
            )
            return (
                {"ok": True, "status": "answered", "response": response, "citations_valid": valid, "steps": len(calls)},
                intent_name,
            )

        if parsed.intent in (Intent.RETURN_REQUEST, Intent.REFUND_REQUEST):
            skill = self._load_skill("return-exchange")
            order_id = parsed.order_id or self._remembered_order_id(customer_id)
            if not order_id:
                return (
                    {"ok": True, "status": "needs_info", "response": "Bạn gửi mã đơn dạng BN-0000 để nhân viên xem yêu cầu nhé.", "skill": skill["name"] if skill else None},
                    intent_name,
                )
            stopped = self._guard_tool_call(calls, "lookup_order", order_id)
            if stopped:
                return ({"ok": False, "status": "error", "response": stopped}, intent_name)
            result = self._lookup_order(order_id, customer_id, tool_calls)
            if not result["ok"]:
                status = "blocked" if result.get("denied") else "error"
                return (
                    {"ok": False, "status": status, "response": f"{result['error']}. {result['hint']}", "steps": len(calls)},
                    intent_name,
                )
            action = "refund" if parsed.intent == Intent.REFUND_REQUEST else "return"
            policy_response = ""
            if action == "return":
                stopped = self._guard_tool_call(calls, "retrieve_policy", "exchange")
                if stopped:
                    return ({"ok": False, "status": "error", "response": stopped}, intent_name)
                policy_response = self._answer_policy_safely("chính sách đổi trả")
                tool_calls.append(
                    {
                        "tool": "retrieve_policy",
                        "args": {"query": "exchange"},
                        "result": truncate_text(policy_response, self.max_tool_output_chars),
                    }
                )
                if not self.policies.citations_valid(policy_response):
                    return (
                        {"ok": False, "status": "error", "response": "Không tìm thấy chính sách đổi trả có nguồn; chưa tạo yêu cầu duyệt."},
                        intent_name,
                    )
            stopped = self._guard_tool_call(calls, "request_approval", f"{order_id}:{action}")
            if stopped:
                return ({"ok": False, "status": "error", "response": stopped}, intent_name)
            try:
                self.approvals.interrupt(
                    order_id=order_id,
                    customer_id=customer_id,
                    action=action,
                    reason=truncate_text(message, 300),
                )
            except ApprovalInterrupt as interrupt:
                tool_calls.append(
                    {
                        "tool": "request_approval",
                        "args": {"order_id": order_id, "action": action},
                        "result": f"pending:{interrupt.approval['approval_id']}",
                    }
                )
                response = f"{policy_response} " if policy_response else ""
                response += f"Yêu cầu {action} cho đơn {order_id} đã được chuyển chờ nhân viên duyệt ({interrupt.approval['approval_id']}). Chưa có thay đổi nào được ghi."
                return (
                    {
                        "ok": True,
                        "status": "awaiting_approval",
                        "response": response,
                        "approval": interrupt.approval,
                        "skill": skill["name"] if skill else None,
                        "steps": len(calls),
                        "citations_valid": self.policies.citations_valid(policy_response) if policy_response else None,
                    },
                    intent_name,
                )

        if parsed.intent == Intent.CREATE_TICKET:
            stopped = self._guard_tool_call(calls, "create_ticket", message)
            if stopped:
                return ({"ok": False, "status": "error", "response": stopped}, intent_name)
            try:
                result = self.tools.create_ticket(customer_id, message)
            except ToolError as error:
                result = error.as_dict()
            tool_calls.append(
                {
                    "tool": "create_ticket",
                    "args": {"customer_id": customer_id},
                    "result": result.get("ticket_id") if result.get("ok") else str(result.get("error", "")),
                }
            )
            return (
                {
                    "ok": result["ok"],
                    "status": "answered" if result["ok"] else "error",
                    "response": f"Đã tạo ticket {result['ticket_id']}." if result["ok"] else f"{result['error']}. {result['hint']}",
                    "data": result,
                    "steps": len(calls),
                },
                intent_name,
            )

        return (
            {
                "ok": True,
                "status": "needs_info",
                "response": "Mình chưa hiểu rõ yêu cầu. Bạn có thể hỏi về đơn hàng, tồn kho, đổi trả, hoàn tiền hoặc chính sách không?",
            },
            intent_name,
        )

    def _guard_tool_call(self, calls: set[tuple[str, str]], tool: str, argument: str) -> str | None:
        signature = (tool, argument)
        if signature in calls:
            return f"Đã dừng vì phát hiện lời gọi Tool lặp: {tool}."
        if len(calls) >= self.max_steps:
            return f"Đã dừng vì vượt ngân sách {self.max_steps} bước."
        calls.add(signature)
        return None

    def _remembered_order_id(self, customer_id: str) -> str | None:
        for item in reversed(self.memory.recent_facts(customer_id, limit=20)):
            if item["fact"].startswith("Mã đơn gần nhất: "):
                return item["fact"].split(": ", 1)[1]
        return None

    def _find_product(self, message: str) -> str | None:
        for item in self.tools.products:
            if item["sku"].casefold() in message.casefold() or item["name"].casefold() in message.casefold():
                return item["sku"]
        return None
