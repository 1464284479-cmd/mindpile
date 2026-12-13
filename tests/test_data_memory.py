from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path


class DataAnalysisMemoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["COGNITIVE_DB"] = str(Path(self.temp_dir.name) / "data-memory.db")
        os.environ["DISABLE_LLM"] = "1"

        import app_db
        import data_memory
        import memory_assistant

        self.app_db = app_db
        self.data_memory = data_memory
        self.memory_assistant = memory_assistant
        app_db.init_db()
        self.user_id, _ = app_db.register_user(
            "data_memory_test",
            "securepass123",
            {"display_name": "数据测试"},
        )
        self.dataset = {
            "id": "a" * 24,
            "filename": "retention-experiment.csv",
            "columns": [
                {"name": "group", "type": "text", "missing": 0},
                {"name": "retention_7d", "type": "number", "missing": 0},
            ],
            "rows": [
                {"group": "control", "retention_7d": 31},
                {"group": "control", "retention_7d": 35},
                {"group": "experiment", "retention_7d": 42},
                {"group": "experiment", "retention_7d": 45},
            ],
        }

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _save(
        self,
        title: str,
        *,
        summary: str,
        dataset: dict | None = None,
    ) -> dict:
        source = dataset or self.dataset
        return self.data_memory.save_analysis(
            self.user_id,
            source,
            title,
            {
                "spec": {
                    "type": "bar",
                    "x": "group",
                    "y": "retention_7d",
                    "aggregation": "avg",
                    "title": title,
                },
                "points": [
                    {"label": "experiment", "value": 43.5, "count": 2},
                    {"label": "control", "value": 33, "count": 2},
                ],
                "visualization": None,
                "row_count": len(source["rows"]),
                "analysis_source": "local",
                "summary": summary,
                "insights": ["实验组平均留存高于对照组。"],
            },
            {
                "score": 88,
                "issue_count": 1,
                "overall": {"lower": 28.4, "upper": 48.6},
            },
        )

    def test_analysis_creates_referenceable_data_memory(self) -> None:
        analysis = self._save("比较两组留存", summary="实验组平均留存更高。")
        self.assertIsNotNone(analysis)
        self.assertTrue(analysis["id"].startswith("data_analysis_"))
        self.assertTrue(analysis["memory_id"])

        memories = self.memory_assistant.list_memories(
            self.user_id,
            category="data",
            limit=10,
        )
        self.assertEqual(len(memories), 1)
        self.assertEqual(memories[0]["source_id"], analysis["id"])
        self.assertFalse(memories[0]["practice_scope"])
        self.assertIn("实验组平均留存更高", memories[0]["content"])

        renamed = self.app_db.update_data_analysis(
            self.user_id,
            analysis["id"],
            alias="留存对照实验",
        )
        self.assertEqual(renamed["alias"], "留存对照实验")
        self.assertIn(
            "留存对照实验",
            self.data_memory.analysis_label(renamed),
        )

    def test_reference_resolution_supports_alias_attached_and_ambiguity(self) -> None:
        first = self._save("留存实验 A", summary="实验组留存更高。")
        second = self._save("留存实验 B", summary="结果仍需增加样本。")
        first = self.app_db.update_data_analysis(
            self.user_id,
            first["id"],
            alias="七月留存实验",
        )
        second = self.app_db.update_data_analysis(
            self.user_id,
            second["id"],
            alias="八月留存实验",
        )

        attached = self.data_memory.resolve_analysis_reference(
            self.user_id,
            "比较这几份结果",
            attached_ids=[first["id"], second["id"]],
        )
        self.assertEqual(attached["status"], "resolved")
        self.assertEqual(
            {item["id"] for item in attached["analyses"]},
            {first["id"], second["id"]},
        )

        explicit_alias = self.data_memory.resolve_analysis_reference(
            self.user_id,
            "看看八月留存实验",
            attached_ids=[first["id"]],
        )
        self.assertEqual(explicit_alias["status"], "resolved")
        self.assertEqual(explicit_alias["analysis"]["id"], second["id"])
        self.assertEqual(explicit_alias["reason"], "alias")

        ambiguous = self.data_memory.resolve_analysis_reference(
            self.user_id,
            "哪次留存实验更好",
        )
        self.assertEqual(ambiguous["status"], "ambiguous")
        self.assertGreaterEqual(len(ambiguous["candidates"]), 2)

    def test_multiple_contexts_produce_comparison_table(self) -> None:
        first = self._save("留存实验 A", summary="实验组平均留存更高。")
        other_dataset = {
            **self.dataset,
            "id": "b" * 24,
            "filename": "retention-followup.csv",
        }
        second = self._save(
            "留存实验 B",
            summary="追加样本后差距缩小。",
            dataset=other_dataset,
        )
        contexts = []
        for analysis in (first, second):
            contexts.append(
                {
                    "id": analysis["id"],
                    "label": self.data_memory.analysis_label(analysis),
                    "title": analysis["title"],
                    "question": analysis["question"],
                    "dataset_name": analysis["dataset_name"],
                    "summary": analysis["summary"],
                    "method": analysis["method"],
                    "insights": analysis["insights"],
                    "quality": analysis["quality"],
                    "metrics": self.data_memory.analysis_metrics(analysis),
                    "prompt_context": self.data_memory.analysis_prompt_context(analysis),
                }
            )

        result = self.memory_assistant.chat(
            self.user_id,
            "对比我选中的这两份分析，说明样本、口径、核心结果、数据质量和结论边界。",
            "zh",
            "data",
            data_contexts=contexts,
        )
        self.assertEqual(result["intent"], "data_compare")
        self.assertIn("| 分析 | 口径与样本 | 核心结果 |", result["text"])
        self.assertIn("retention-experiment.csv", result["text"])
        self.assertIn("retention-followup.csv", result["text"])
        self.assertIn("n=4", result["text"])
        self.assertIn("不能直接当作同一实验的前后变化", result["text"])
        self.assertNotIn("*", result["text"])


if __name__ == "__main__":
    unittest.main()
