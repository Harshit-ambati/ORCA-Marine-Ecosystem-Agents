import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from orca.api import app
from orca.knowledge import PASSAGES, _passage_vectors


class KnowledgeTests(unittest.TestCase):
    def test_dhw_lookup_returns_a_cited_explanation_without_a_reef(self):
        with TestClient(app) as client:
            response = client.post("/api/knowledge/ask", json={"question": "What does DHW mean?"})
        self.assertEqual(response.status_code, 200)
        answer = response.json()
        self.assertEqual(answer["mode"], "sources")
        passage = answer["passages"][0]
        self.assertEqual(passage["id"], "dhw")
        self.assertIn("12 weeks", passage["text"])
        self.assertIn("coralreefwatch.noaa.gov", passage["url"])

    def test_unrelated_question_abstains_without_calling_the_model(self):
        with TestClient(app) as client, patch.dict("os.environ", {"GEMINI_API_KEY": ""}), \
             patch("orca.workflow._llm") as model:
            response = client.post("/api/knowledge/ask", json={
                "question": "Who won the 2018 World Cup?", "use_llm": True,
            })
        self.assertEqual(response.json()["mode"], "insufficient")
        self.assertEqual(response.json()["passages"], [])
        model.assert_not_called()

    def test_model_selection_only_publishes_verified_passages(self):
        question = {"question": "Can corals recover after bleaching?", "use_llm": True}
        with TestClient(app) as client, patch("orca.workflow._llm") as model:
            model.return_value = {"passage_ids": ["recovery"], "text": "Forged explanation"}
            selected = client.post("/api/knowledge/ask", json=question).json()
            model.return_value = {"passage_ids": ["fabricated-id"]}
            fallback = client.post("/api/knowledge/ask", json=question).json()
        self.assertEqual(selected["mode"], "llm")
        self.assertEqual([p["id"] for p in selected["passages"]], ["recovery"])
        self.assertNotIn("Forged explanation", str(selected))
        self.assertEqual(fallback["mode"], "fallback")
        self.assertIn("recovery", [p["id"] for p in fallback["passages"]])

    def test_paraphrases_use_cached_document_embeddings_and_review(self):
        documents = [(1.0, 0.0) if p["id"] == "dhw" else (0.0, 1.0) for p in PASSAGES]
        self.addCleanup(_passage_vectors.cache_clear)
        with TestClient(app) as client, patch.dict("os.environ", {"GEMINI_API_KEY": "test-only"}), \
             patch("orca.knowledge._embed", side_effect=[[(1.0, 0.0)], documents, [(1.0, 0.0)]]) as embed, \
             patch("orca.workflow._llm", side_effect=[{"passage_ids": ["dhw"]}, {"passage_ids": []}]):
            payload = {"question": "How much warmth builds up over time?", "use_llm": True}
            match = client.post("/api/knowledge/ask", json=payload).json()
            rejected = client.post("/api/knowledge/ask", json={**payload, "question": "Who won the World Cup?"}).json()
        self.assertEqual([row["id"] for row in match["passages"]], ["dhw"])
        self.assertEqual(rejected["mode"], "insufficient")
        self.assertEqual([call.args[1] for call in embed.call_args_list],
                         ["RETRIEVAL_QUERY", "RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"])
