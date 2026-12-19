import os
from typing import Any

from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()


class QwenClient:
    def __init__(self) -> None:
        self.api_key = os.getenv("FIT_AI_API_KEY", "").strip()
        self.base_url = os.getenv(
            "FIT_AI_BASE_URL",
            "https://api-fit.hcmus.edu.vn/v1",
        ).strip()
        self.model = os.getenv("FIT_AI_MODEL", "Qwen-27B").strip()
        self._client = (
            OpenAI(api_key=self.api_key, base_url=self.base_url)
            if self.api_key
            else None
        )

    @property
    def configured(self) -> bool:
        return self._client is not None

    def classify(self, message: str) -> str:
        if not self._client:
            raise RuntimeError("FIT_AI_API_KEY is not configured")
        response = self._client.chat.completions.create(
            model=self.model,
            temperature=0,
            max_tokens=300,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Extract the customer intent and entities. Return only a JSON object "
                        "with keys intent, order_id, phone. intent must be one of "
                        "order_status, inventory, return_request, refund_request, "
                        "policy_question, create_ticket, unknown. "
                        "order_id must be BN-0000 or null. phone must be a local/phone "
                        "string or null. Never invent missing values."
                    ),
                },
                {"role": "user", "content": message},
            ],
        )
        return response.choices[0].message.content or "{}"

    def answer_policy(self, message: str, documents: list[dict[str, Any]]) -> str:
        if not self._client:
            raise RuntimeError("FIT_AI_API_KEY is not configured")
        context = "\n\n".join(
            f"[{doc['id']}] {doc['name']}:\n{doc['text']}"
            for doc in documents
        )
        response = self._client.chat.completions.create(
            model=self.model,
            temperature=0,
            max_tokens=700,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Answer in Vietnamese using only the provided policy documents. "
                        "Append a valid citation like [doc#1] to every factual sentence. "
                        "Do not cite documents not in the context. "
                        "If the context does not answer the question, say so and offer a ticket."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Policy context:\n{context}\n\nCustomer question:\n{message}",
                },
            ],
        )
        return response.choices[0].message.content or ""
