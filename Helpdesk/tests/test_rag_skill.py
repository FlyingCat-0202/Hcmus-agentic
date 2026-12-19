import unittest
from pathlib import Path
from unittest.mock import patch

from helpdesk_agent.policies import PolicyRetriever


PROJECT_DIR = Path(__file__).resolve().parents[1]


class RagSkillTests(unittest.TestCase):
    def setUp(self):
        self.retriever = PolicyRetriever(PROJECT_DIR / "data" / "policies")

    def test_skill_has_yaml_frontmatter(self):
        skill = (PROJECT_DIR / "skills" / "return-exchange" / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill.startswith("---\n"))
        self.assertIn("name: return-exchange", skill)
        self.assertIn("description:", skill)

    def test_retriever_returns_chunk_metadata_and_new_documents(self):
        docs = self.retriever.retrieve("Đơn giao nội thành mất bao lâu?", limit=3)
        self.assertTrue(docs)
        doc = docs[0]
        self.assertIn("chunk_id", doc)
        self.assertIn("file", doc)
        self.assertIn("title", doc)
        self.assertIn("section", doc)
        self.assertIn(doc["id"], {"doc#5", "doc#7"})

    def test_policy_answer_has_valid_citation(self):
        answer = self.retriever.answer("Chính sách đổi trả như thế nào?")
        self.assertTrue(self.retriever.citations_valid(answer))
        self.assertIn("[doc#1]", answer)

    def test_out_of_scope_question_abstains_and_offers_ticket(self):
        query = "Chính sách bảo hành pin cho đồng hồ thông minh là gì?"
        self.assertEqual(self.retriever.retrieve(query, limit=3), [])
        answer = self.retriever.answer(query)
        self.assertIn("ticket", answer.casefold())
        self.assertFalse(self.retriever.citations_valid(answer))

    def test_short_warranty_queries_retrieve_warranty_policy(self):
        for query in ("Bảo hành thế nào?", "Chính sách bảo hành?"):
            with self.subTest(query=query):
                docs = self.retriever.retrieve(query, limit=3)
                self.assertIn("doc#6", {doc["id"] for doc in docs})

    def test_out_of_domain_query_abstains_without_specific_keywords(self):
        queries = [
            "Chính sách bảo hành pin laptop của hãng ACME?",
            "Sửa điện thoại Samsung tại Canada có được bảo hành không?",
        ]
        for query in queries:
            with self.subTest(query=query):
                docs = self.retriever.retrieve(query, limit=3)
                self.assertEqual(docs, [])
                answer = self.retriever.answer(query)
                self.assertIn("ticket", answer.casefold())

    def test_numeric_policy_queries_retrieve_return_exchange_document(self):
        queries = [
            "Đổi size trong vòng 7 ngày kể từ ngày nhận hàng được không?",
            "Sản phẩm giảm giá từ 30% có được đổi trả không?",
        ]
        for query in queries:
            with self.subTest(query=query):
                docs = self.retriever.retrieve(query, limit=3)
                self.assertIn("doc#1", {doc["id"] for doc in docs})

    def test_citation_must_belong_to_retrieved_context(self):
        context = self.retriever.retrieve("Chính sách đổi trả như thế nào?", limit=3)
        wrong_answer = "Chính sách thanh toán là COD [doc#2]."
        self.assertFalse(
            self.retriever.citations_valid(wrong_answer, context_documents=context)
        )

    def test_qwen_answer_with_unretrieved_citation_is_rejected(self):
        context = self.retriever.retrieve("Chính sách đổi trả như thế nào?", limit=3)
        unsupported_answer = "Chính sách thanh toán là COD [doc#2]."
        with patch("helpdesk_agent.policies.QwenClient") as qwen_client:
            qwen_client.return_value.configured = True
            qwen_client.return_value.answer_policy.return_value = unsupported_answer
            answer = self.retriever.answer(
                "Chính sách đổi trả như thế nào?",
                context_documents=context,
            )
        self.assertNotEqual(answer, unsupported_answer)
        self.assertTrue(self.retriever.citations_valid(answer, context_documents=context))


if __name__ == "__main__":
    unittest.main()
