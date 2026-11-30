import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from orca.api import app
from orca.datasets import OFFLINE
from orca.evidence import MAX_PROMPT_BYTES, MODEL_EVIDENCE_ROWS, prompt_bytes
from orca.graph import run_graph
from orca.storage import Store
from orca.worker import process_one
from orca.workflow import DataError, _llm


class ScalingTests(unittest.TestCase):
    def test_large_report_retains_all_citations_with_bounded_model_input(self):
        first = date(1990, 1, 1)
        rows = [
            {**OFFLINE[0], "date": (first + timedelta(days=index)).isoformat(),
             "id": f"scale-{index}", "dhw_c_weeks": 22.0 if index == 17 else 5.0,
             "bleaching_observed": index != 99, "source": "private fixture source"}
            for index in range(10_000)
        ]
        sizes = []

        def provider(role, prompt, schema):
            sizes.append(prompt_bytes(prompt))
            self.assertNotIn("private fixture source", json.dumps(prompt))
            if role == "coordinator":
                return {"tasks": ["ocean", "biodiversity", "provenance"]}
            if role == "critic":
                return {"approved": True, "feedback": ""}
            self.assertLessEqual(len(prompt["evidence"]), MODEL_EVIDENCE_ROWS)
            self.assertEqual(prompt["coverage"]["records"], 10_000)
            self.assertEqual(prompt["coverage"]["bleaching_positive"], 9_999)
            self.assertTrue({"scale-17", "scale-99"} <= {r["id"] for r in prompt["evidence"]})
            if role == "reasoner":
                return {"risk": prompt["risk"], "summary": "Draft", "claims": prompt["allowed_claims"],
                        "limitations": prompt["required_limitations"]}
            return {"selected_claims": prompt["candidate_claims"], "request_source_review": False}

        with patch("orca.workflow._llm", side_effect=provider):
            report = run_graph(rows, "Florida Keys", rows[0]["date"], rows[-1]["date"],
                               "Assess heat stress and bleaching.", True)
        self.assertEqual(len(sizes), 6)
        self.assertLess(max(sizes), MAX_PROMPT_BYTES)
        self.assertEqual(report["metrics"]["prompt_bytes"], sum(sizes))
        self.assertEqual(report["guardrail_status"], "passed")
        self.assertEqual(len(report["evidence"]), 10_000)
        self.assertEqual(len(next(ids for claim, ids in report["claim_evidence"].items()
                                  if claim.startswith("Bleaching was recorded"))), 9_999)
        self.assertIn(["scale-17"], report["claim_evidence"].values())

    def test_provider_rejects_oversize_before_network(self):
        with self.assertRaisesRegex(DataError, "model input budget"):
            _llm("reasoner", {"large": "x" * MAX_PROMPT_BYTES}, {})

    def test_worker_and_api_share_datasets_and_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "test.sqlite3"
            dsn = os.getenv("ORCA_DATABASE_URL")
            api_db, worker_db = Store(db, dsn), Store(db, dsn)
            with patch("orca.api.store", api_db), TestClient(app) as client:
                csv = Path(__file__).resolve().parents[1] / "data" / "sample.csv"
                response = client.post("/api/datasets", files={"file": ("reef.csv", csv.read_bytes())})
                self.assertEqual(response.status_code, 200)
                params = {"dataset_id": response.json()["id"], "site": "Example Reef A",
                          "start": "2026-06-01", "end": "2026-07-15", "question": "Heat stress?"}
                job = client.post("/api/runs", json=params)
                self.assertEqual(job.status_code, 202)
                identifier = job.json()["id"]
                self.assertEqual(client.get(f"/api/runs/{identifier}").json()["status"], "queued")
                self.assertTrue(process_one(worker_db))
                result = client.get(f"/api/runs/{identifier}").json()
                self.assertEqual(result["status"], "completed")
                self.assertEqual(result["report"]["risk"], "high")
                self.assertEqual(result["report"]["run_id"], identifier)
                streamed = client.post("/api/investigate/stream", json=params)
                reviewed = json.loads(streamed.text.splitlines()[-1])["report"]
                self.assertEqual(worker_db.run(reviewed["run_id"])["report"], reviewed)

    def test_concurrent_workers_claim_a_job_once(self):
        with tempfile.TemporaryDirectory() as directory:
            db = Path(directory) / "test.sqlite3"
            dsn = os.getenv("ORCA_DATABASE_URL")
            first, second = Store(db, dsn), Store(db, dsn)
            job = first.enqueue({"test": True})
            with ThreadPoolExecutor(max_workers=2) as executor:
                claims = list(executor.map(lambda storage: storage.claim(), (first, second)))
            self.assertCountEqual(claims, [None, (job, {"test": True})])
            first.finish(job, error="Test finished.")
