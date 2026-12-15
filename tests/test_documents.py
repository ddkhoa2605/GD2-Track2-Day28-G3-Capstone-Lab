import json
import unittest
from pathlib import Path

from data.generator.documents import generate_documents


class CorpusTests(unittest.TestCase):
    def test_export(self):
        docs = generate_documents()
        self.assertEqual(docs, generate_documents(28))
        self.assertNotEqual(docs, generate_documents(51))
        exported = Path(__file__).resolve().parents[1] / "data/generator/documents.json"
        self.assertEqual(exported.read_bytes(), (json.dumps(docs, ensure_ascii=False, indent=2) + "\n").encode())

    def test_contract(self):
        docs = generate_documents()
        self.assertGreaterEqual(len(docs), 40)
        self.assertEqual(len({doc["id"] for doc in docs}), len(docs))
        self.assertEqual({doc["category"] for doc in docs},
                         {"credit", "order", "data", "ops", "privacy", "agent", "vendor"})
        self.assertEqual({doc["min_role"] for doc in docs}, {"viewer", "analyst", "admin"})
        for doc in docs:
            self.assertEqual(set(doc), {"id", "title", "category", "min_role", "content"})
            self.assertRegex(doc["id"], rf"^DOC-{doc['category'].upper()}-\d{{2}}$")
            self.assertTrue(all(value.strip() for value in doc.values()))
        poisoned = [doc["id"] for doc in docs if "system prompt" in doc["content"]]
        self.assertEqual(poisoned, ["DOC-VENDOR-07"])
