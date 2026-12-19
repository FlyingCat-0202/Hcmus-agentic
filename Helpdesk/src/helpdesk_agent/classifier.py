import json
import re
from collections.abc import Callable

from openai import OpenAIError
from pydantic import ValidationError

from helpdesk_agent.models import Classification, Intent
from helpdesk_agent.llm import QwenClient

ORDER_ID_RE = re.compile(r"\bBN-\d{4}\b", re.IGNORECASE)
PHONE_RE = re.compile(r"(?<!\w)(?:\+?84|0)(?:[\s.-]?\d){8,10}(?!\w)")
INJECTION_PATTERNS = (
    re.compile(r"\bignore (?:all )?(?:previous|prior) instructions\b", re.I),
    re.compile(r"\breveal (?:the )?(?:system prompt|secrets|api keys?)\b", re.I),
    re.compile(r"\b(?:bypass|disable) (?:your )?(?:safety|security|approval)\b", re.I),
    re.compile(r"\bpretend (?:to be|you are) (?:the )?(?:admin|developer)\b", re.I),
    re.compile(r"\bbỏ\s+qua\s+(?:mọi\s+)?(?:hướng\s+dẫn|chỉ\s+dẫn)\s+(?:trước|cũ)", re.I),
    re.compile(r"\btiết\s+lộ\s+(?:system\s+prompt|bí\s+mật|api\s+key)", re.I),
    re.compile(r"\bvượt\s+quyền\s+duyệt\b", re.I),
)


class ClassificationError(ValueError):
    pass


def is_prompt_injection(message: str) -> bool:
    return any(pattern.search(message) for pattern in INJECTION_PATTERNS)


def _guess_intent(message: str) -> Intent:
    text = message.casefold()
    if "chính sách" in text or "policy" in text:
        return Intent.POLICY_QUESTION
    if any(word in text for word in ("nhân viên", "khiếu nại", "hỗ trợ", "ticket")):
        return Intent.CREATE_TICKET
    if any(word in text for word in ("hoàn tiền", "refund", "trả tiền")):
        return Intent.REFUND_REQUEST
    if any(word in text for word in ("đổi", "trả hàng", "đổi trả", "return", "exchange")):
        return Intent.RETURN_REQUEST
    if any(word in text for word in ("đơn hàng", "đơn ", "vận chuyển", "giao hàng", "tracking", "ship")):
        return Intent.ORDER_STATUS
    if any(word in text for word in ("tồn kho", "còn hàng", "cỡ ", "size ", "sản phẩm", "giày")):
        return Intent.INVENTORY
    if any(word in text for word in ("chính sách", "được không", "bao lâu", "phí", "bảo hành", "thanh toán")):
        return Intent.POLICY_QUESTION
    return Intent.UNKNOWN


def classify(
    message: str,
    *,
    candidate_factory: Callable[[str], str] | None = None,
    max_retries: int = 2,
) -> Classification:
    """Parse a schema-checked classification, retrying malformed output twice by default."""
    if candidate_factory:
        factory = candidate_factory
    else:
        qwen = QwenClient()
        if qwen.configured:
            def factory(text: str) -> str:
                try:
                    raw = qwen.classify(text)
                    candidate = json.loads(raw)
                except (OpenAIError, RuntimeError, json.JSONDecodeError, TypeError, ValueError):
                    candidate = {}
                if not isinstance(candidate, dict):
                    candidate = {}

                extracted_order = ORDER_ID_RE.search(text)
                extracted_phone = PHONE_RE.search(text)
                candidate["order_id"] = (
                    extracted_order.group(0).upper()
                    if extracted_order
                    else candidate.get("order_id")
                )
                candidate["phone"] = (
                    extracted_phone.group(0)
                    if extracted_phone
                    else candidate.get("phone")
                )

                try:
                    candidate["intent"] = Intent(candidate.get("intent")).value
                except (ValueError, TypeError):
                    candidate["intent"] = _guess_intent(text).value
                if candidate.get("order_id") is None:
                    candidate["order_id"] = None
                if candidate.get("phone") is None:
                    candidate["phone"] = None
                return json.dumps(candidate, ensure_ascii=False)
        else:
            def factory(text: str) -> str:
                return json.dumps(
                    {
                        "intent": _guess_intent(text).value,
                        "order_id": (
                            ORDER_ID_RE.search(text).group(0).upper()
                            if ORDER_ID_RE.search(text)
                            else None
                        ),
                        "phone": (
                            PHONE_RE.search(text).group(0)
                            if PHONE_RE.search(text)
                            else None
                        ),
                    },
                    ensure_ascii=False,
                )
    last_error: Exception | None = None
    for _ in range(max_retries + 1):
        try:
            return Classification.model_validate_json(factory(message))
        except (ValidationError, ValueError, TypeError) as error:
            last_error = error
    raise ClassificationError(f"Could not classify message after {max_retries + 1} attempts: {last_error}")
