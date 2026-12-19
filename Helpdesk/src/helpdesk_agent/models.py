from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field


class Intent(str, Enum):
    ORDER_STATUS = "order_status"
    INVENTORY = "inventory"
    RETURN_REQUEST = "return_request"
    REFUND_REQUEST = "refund_request"
    POLICY_QUESTION = "policy_question"
    CREATE_TICKET = "create_ticket"
    UNKNOWN = "unknown"


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: Intent
    order_id: Optional[str] = Field(default=None, pattern=r"^BN-\d{4}$")
    phone: Optional[str] = Field(default=None, pattern=r"^(?:\+?84|0)(?:[\s.-]?\d){8,10}$")
    fallback: bool = False
