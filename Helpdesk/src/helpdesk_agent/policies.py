import re
from pathlib import Path
from typing import Any

from helpdesk_agent.llm import QwenClient


class PolicyRetriever:
    def __init__(self, policy_dir: Path):
        self.documents: list[dict[str, str]] = []
        for index, path in enumerate(sorted(policy_dir.glob("*.md")), start=1):
            self.documents.append({
                "id": f"doc#{index}",
                "name": path.stem,
                "text": path.read_text(encoding="utf-8"),
            })

    @staticmethod
    def _terms(text: str) -> set[str]:
        return set(re.findall(r"[\wÀ-ỹ]+", text.casefold()))

    def retrieve(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        query_terms = self._terms(query)
        scored = []
        for doc in self.documents:
            terms = self._terms(doc["name"] + " " + doc["text"])
            score = len(query_terms & terms)
            if score:
                scored.append((score, doc))
        scored.sort(key=lambda item: (-item[0], item[1]["id"]))
        return [doc for _, doc in scored[:limit]]

    def answer(self, query: str) -> str:
        docs = self.retrieve(query)
        if not docs:
            return "Mình chưa tìm thấy tài liệu chính sách phù hợp; mình có thể tạo ticket để nhân viên hỗ trợ."
        qwen = QwenClient()
        if qwen.configured:
            answer = qwen.answer_policy(query, docs)
            if answer and self.citations_valid(answer):
                return answer
        sentences = []
        for doc in docs:
            bullets = [line[2:].strip() for line in doc["text"].splitlines() if line.startswith("- ")]
            if not bullets:
                bullets = [doc["text"].splitlines()[-1].strip()]
            for text in bullets:
                claims = [claim.strip() for claim in re.split(r"(?<=[.!?])\s+", text) if claim.strip()]
                sentences.extend(f"{claim.rstrip('.!?')} [{doc['id']}]." for claim in claims)
        return " ".join(sentences)

    def citations_valid(self, answer: str) -> bool:
        valid_ids = {doc["id"] for doc in self.documents}
        sentences = [sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", answer) if sentence.strip()]
        if not sentences:
            return False
        return all(
            (ids := re.findall(r"\[(doc#\d+)\]", sentence))
            and all(doc_id in valid_ids for doc_id in ids)
            for sentence in sentences
        )
