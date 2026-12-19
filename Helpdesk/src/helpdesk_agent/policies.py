import re
import math
from pathlib import Path
from typing import Any

from helpdesk_agent.llm import QwenClient


class PolicyRetriever:
    def __init__(self, policy_dir: Path):
        self.documents: list[dict[str, str]] = []
        for index, path in enumerate(sorted(policy_dir.glob("*.md")), start=1):
            text = path.read_text(encoding="utf-8")
            title = next(
                (line[2:].strip() for line in text.splitlines() if line.startswith("# ")),
                path.stem,
            )
            sections = self._split_sections(text)
            for chunk_index, (section, chunk_text) in enumerate(sections, start=1):
                self.documents.append({
                    "id": f"doc#{index}",
                    "name": path.stem,
                    "text": chunk_text,
                    "file": path.name,
                    "title": title,
                    "section": section,
                    "chunk_id": f"doc#{index}:chunk-{chunk_index}",
                })

    @staticmethod
    def _terms(text: str) -> set[str]:
        return set(re.findall(r"[\wÀ-ỹ]+", text.casefold()))

    @staticmethod
    def _content_terms(text: str) -> set[str]:
        stopwords = {
            "cho", "của", "có", "không", "là", "mấy", "như", "nào", "thế",
            "và", "với", "được", "trong", "khi", "tại", "bằng", "một",
            "thông", "minh",
        }
        return {
            term
            for term in PolicyRetriever._terms(text)
            if term not in stopwords and len(term) >= 3
        }

    @staticmethod
    def _split_sections(text: str) -> list[tuple[str, str]]:
        sections: list[tuple[str, str]] = []
        current_title = "Tài liệu"
        current_lines: list[str] = []
        for line in text.splitlines():
            if line.startswith("# "):
                continue
            if line.startswith("## ") or line.startswith("### "):
                if current_lines:
                    sections.append((current_title, "\n".join(current_lines).strip()))
                    current_lines = []
                current_title = line.lstrip("#").strip()
            elif line.strip():
                current_lines.append(line)
        if current_lines:
            sections.append((current_title, "\n".join(current_lines).strip()))
        if not sections:
            sections.append(("Tài liệu", text.strip()))
        return sections

    @staticmethod
    def _idf(documents: list[dict[str, str]], term: str) -> float:
        matching = sum(term in document["_terms"] for document in documents)
        return math.log(1 + (len(documents) - matching + 0.5) / (matching + 0.5))

    def retrieve(self, query: str, limit: int = 3) -> list[dict[str, Any]]:
        query_terms = self._terms(query)
        scored: list[tuple[float, dict[str, str]]] = []
        indexed_documents = [
            {**doc, "_terms": self._terms(
                f"{doc['name']} {doc['title']} {doc['section']} {doc['text']}"
            )}
            for doc in self.documents
        ]
        for doc in indexed_documents:
            terms = doc["_terms"]
            score = 0.0
            for term in query_terms:
                if term not in terms:
                    continue
                frequency = len(re.findall(rf"\b{re.escape(term)}\b", f"{doc['name']} {doc['title']} {doc['section']} {doc['text']}".casefold()))
                score += self._idf(indexed_documents, term) * (1 + frequency)
            if doc["section"].casefold() in query.casefold():
                score += 1.0
            if score:
                scored.append((score, doc))
        scored.sort(key=lambda item: (-item[0], item[1]["chunk_id"]))

        unique_docs: list[dict[str, str]] = []
        seen_ids: set[str] = set()
        for _, doc in scored:
            if doc["id"] in seen_ids:
                continue
            seen_ids.add(doc["id"])
            unique_docs.append({key: value for key, value in doc.items() if key != "_terms"})
            if len(unique_docs) >= limit:
                break
        if unique_docs:
            query_content = self._content_terms(query)
            coverage = max(
                (
                    len(query_content & self._content_terms(
                        f"{doc['name']} {doc['title']} {doc['section']} {doc['text']}"
                    )) / len(query_content)
                )
                for doc in unique_docs
            ) if query_content else 0
            if coverage < 0.35:
                return []
        return unique_docs

    def answer(
        self,
        query: str,
        context_documents: list[dict[str, Any]] | None = None,
    ) -> str:
        docs = context_documents if context_documents is not None else self.retrieve(query)
        if not docs:
            return "Mình chưa tìm thấy tài liệu chính sách phù hợp; mình có thể tạo ticket để nhân viên hỗ trợ."
        qwen = QwenClient()
        if qwen.configured:
            answer = qwen.answer_policy(query, docs)
            if answer and self.citations_valid(answer, context_documents=docs):
                return answer
        query_terms = self._terms(query)
        candidates: list[tuple[float, str, str]] = []
        for doc in docs:
            for line in doc["text"].splitlines():
                text = line.strip().lstrip("- ").strip()
                if not text:
                    continue
                claims = [
                    claim.strip()
                    for claim in re.split(r"(?<=[.!?])\s+", text)
                    if claim.strip()
                ]
                for claim in claims:
                    overlap = len(query_terms & self._terms(claim))
                    if overlap:
                        candidates.append((overlap, claim.rstrip(".!?"), doc["id"]))
        candidates.sort(key=lambda item: (-item[0], item[2], item[1]))
        if not candidates:
            return "Mình chưa tìm thấy thông tin chính sách đủ chắc trong kho tri thức; mình có thể tạo ticket để nhân viên hỗ trợ."
        selected = candidates[:3]
        return " ".join(f"{claim} [{doc_id}]." for _, claim, doc_id in selected)

    def citations_valid(
        self,
        answer: str,
        context_documents: list[dict[str, Any]] | None = None,
    ) -> bool:
        valid_ids = {doc["id"] for doc in self.documents}
        allowed_ids = (
            {doc["id"] for doc in context_documents}
            if context_documents is not None
            else valid_ids
        )
        sentences = [sentence.strip() for sentence in re.split(r"(?<=[.!?])\s+", answer) if sentence.strip()]
        if not sentences:
            return False
        for sentence in sentences:
            ids = re.findall(r"\[(doc#\d+)\]", sentence)
            if not ids or not all(doc_id in valid_ids and doc_id in allowed_ids for doc_id in ids):
                return False
            claim = re.sub(r"\[(doc#\d+)\]", "", sentence).strip()
            claim_terms = self._content_terms(claim)
            if context_documents is not None:
                source_terms: set[str] = set()
                for doc in context_documents:
                    if doc["id"] in ids:
                        source_terms |= self._content_terms(doc["text"])
                if claim_terms and not (claim_terms & source_terms):
                    return False
        return True
