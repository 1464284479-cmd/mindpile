from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import app_db
import memory_assistant
import research_memory


class ResearchMemoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["COGNITIVE_DB"] = str(Path(self.temp_dir.name) / "research-memory.db")
        app_db.init_db()
        self.user_id, _ = app_db.register_user(
            "research_memory_test",
            "securepass123",
            {"display_name": "研究测试"},
        )
        self.project_one = {
            "id": "a" * 24,
            "title": "个性化记忆训练",
            "question": "个性化反馈能否提高长期保留？",
            "sources": [],
            "gaps": [],
        }
        self.source_one = {
            "id": "source-one",
            "title": "Adaptive feedback and long-term retention",
            "authors": "Example Author",
            "year": "2025",
            "method": "实验研究",
            "sample_text": "120",
            "research_question": "个性化反馈能否提高长期保留？",
            "findings": ["个性化反馈显著提高了一周后的记忆保留。"],
            "contributions": ["提出自适应反馈机制。"],
            "limitations": ["样本仅来自大学生。"],
            "future_directions": ["需要真实学习场景验证。"],
            "keywords": ["个性化反馈", "长期保留", "记忆训练"],
            "grounding": "local",
        }

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_source_digest_is_saved_as_research_memory(self) -> None:
        memory = research_memory.save_source_memory(
            self.user_id,
            self.project_one,
            self.source_one,
        )
        self.assertIsNotNone(memory)
        self.assertEqual(memory["category"], "research")
        self.assertIn("个性化反馈", memory["content"])
        self.assertFalse(memory["practice_scope"])

    def test_related_memory_brief_and_impact(self) -> None:
        research_memory.save_source_memory(self.user_id, self.project_one, self.source_one)
        project_two = {
            "id": "b" * 24,
            "title": "真实场景中的记忆训练",
            "question": "个性化反馈在真实学习中是否仍然有效？",
            "sources": [],
            "gaps": [{"title": "长期迁移", "question": "能否迁移到新任务？"}],
        }
        source_two = {
            **self.source_one,
            "id": "source-two",
            "title": "Personalized feedback in authentic learning",
            "findings": ["个性化反馈没有显著提高长期保留。"],
            "keywords": ["个性化反馈", "长期保留", "真实学习"],
        }
        brief = research_memory.briefing(self.user_id, project_two, source_two)
        self.assertGreaterEqual(brief["counts"]["related"], 1)
        self.assertGreaterEqual(brief["counts"]["conflicts"], 1)
        impact = research_memory.memory_impact(self.user_id, {
            **project_two,
            "sources": [source_two],
        })
        self.assertGreaterEqual(impact["counts"]["conflicts"], 1)
        self.assertIn("boundaries", impact)

    def test_project_synthesis_memory_is_updated_in_place(self) -> None:
        project = {
            **self.project_one,
            "sources": [self.source_one],
            "review": {"conclusion": [{"text": "当前证据支持条件性结论。"}]},
            "synthesis": {"summary": "个性化反馈可能有效，但受样本限制。"},
            "analysis_source": "local",
            "gaps": [{"title": "迁移", "question": "结论能否迁移？"}],
        }
        first = research_memory.save_project_memory(self.user_id, project)
        project["synthesis"]["summary"] = "补充真实场景后证据仍需验证。"
        second = research_memory.save_project_memory(self.user_id, project)
        self.assertEqual(first["id"], second["id"])
        self.assertIn("真实场景", second["content"])
        self.assertTrue(
            any(
                item["id"] == first["id"]
                for item in memory_assistant.list_memories(
                    self.user_id,
                    category="research",
                )
            )
        )


if __name__ == "__main__":
    unittest.main()
