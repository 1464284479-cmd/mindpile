from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

import app_db
import memory_assistant
import practice_memory


class PracticeMemoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["COGNITIVE_DB"] = str(Path(self.temp_dir.name) / "practice-test.db")
        os.environ["DISABLE_LLM"] = "1"
        app_db.init_db()
        self.user_id, _ = app_db.register_user(
            "practice_memory_test",
            "securepass123",
            {"display_name": "练习测试"},
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_catalog_has_four_distinct_practice_spaces(self) -> None:
        self.assertEqual(
            tuple(practice_memory.track_catalog().keys()),
            ("interview", "defense", "workplace", "relationship"),
        )

    def test_recommendation_and_scenario_use_research_memory(self) -> None:
        memory_assistant.save_memory(
            self.user_id,
            "昨晚导师建议把实验组拆得更细，并质疑当前样本量不足。",
            kind="event",
            module="all",
            title="导师实验建议",
        )
        items = practice_memory.recommendations(self.user_id, "zh")
        defense = next(item for item in items if item["track"] == "defense")
        self.assertTrue(defense["personalized"])

        scenario = practice_memory.build_memory_scenario(
            self.user_id,
            "defense",
            "focus",
            "zh",
            memory_ids=[defense["memory_id"]],
        )
        self.assertIsNotNone(scenario)
        self.assertIn("实验组拆得更细", scenario["question"])
        self.assertEqual(scenario["memory_refs"][0]["title"], "导师实验建议")

    def test_relationship_memory_creates_relationship_recommendation(self) -> None:
        memory_assistant.save_memory(
            self.user_id,
            "最近和伴侣因为沟通太少吵架了，我希望先把边界和自己的需要说清楚。",
            kind="relationship",
            module="all",
            title="关系近况",
        )
        items = practice_memory.recommendations(self.user_id, "zh")
        relationship = next(item for item in items if item["track"] == "relationship")
        self.assertTrue(relationship["personalized"])
        scenario = practice_memory.build_memory_scenario(
            self.user_id,
            "relationship",
            "focus",
            "zh",
            memory_ids=[relationship["memory_id"]],
        )
        self.assertIn("边界", scenario["question"])

    def test_life_update_without_remember_command_is_saved(self) -> None:
        result = memory_assistant.chat(
            self.user_id,
            "最近和伴侣因为沟通太少吵架了，我现在有点失望。",
            "zh",
            "today",
        )
        self.assertEqual(result["intent"], "remember")
        memories = memory_assistant.list_memories(self.user_id)
        self.assertTrue(any(item["kind"] == "relationship" for item in memories))

    def test_omitted_subject_defaults_to_user_and_is_classified(self) -> None:
        result = memory_assistant.chat(
            self.user_id,
            "更喜欢简短回答，先说结论再补充细节。",
            "zh",
            "today",
        )
        self.assertEqual(result["intent"], "remember")
        memory = memory_assistant.list_memories(self.user_id)[0]
        self.assertEqual(memory["category"], "preference")
        self.assertEqual(memory["subject"], "self")
        self.assertTrue(memory["practice_scope"])

    def test_omitted_project_statement_is_saved_as_goal(self) -> None:
        result = memory_assistant.chat(
            self.user_id,
            "论文实验要改，样本分组需要重新设计。",
            "zh",
            "today",
        )
        self.assertEqual(result["intent"], "remember")
        memory = memory_assistant.list_memories(self.user_id)[0]
        self.assertEqual(memory["category"], "goal")

    def test_memory_changes_are_logged_and_resolved_is_excluded(self) -> None:
        memory = memory_assistant.save_memory(
            self.user_id,
            "导师指出样本量不足，尚未解决。",
            kind="event",
            category="goal",
            title="样本量问题",
        )
        memory_assistant.update_memory(
            self.user_id,
            memory["id"],
            content="导师指出样本量和纵向追踪都不足，尚未解决。",
        )
        resolved = memory_assistant.update_memory(
            self.user_id,
            memory["id"],
            status="resolved",
        )
        self.assertEqual(resolved["status"], "resolved")
        changes = memory_assistant.memory_changes(self.user_id)
        self.assertGreaterEqual(len(changes), 3)
        self.assertEqual(changes[0]["change_type"], "resolved")
        self.assertFalse(
            any(
                item["id"] == memory["id"]
                for item in memory_assistant.list_memories(self.user_id)
            )
        )

    def test_recommendation_answer_is_rich_plain_text_without_asterisks(self) -> None:
        memory_assistant.save_memory(
            self.user_id,
            "目前的目标是完成论文答辩，沟通时希望先说结论。",
            kind="fact",
            category="goal",
            title="论文目标",
        )
        result = memory_assistant.chat(
            self.user_id,
            "根据我的个人记忆，做一张包含偏好、当前短板和下一步建议的表格。",
            "zh",
            "today",
        )
        self.assertIn("|", result["text"])
        self.assertNotIn("*", result["text"])

    def test_memory_can_be_edited_and_archived(self) -> None:
        memory = memory_assistant.save_memory(
            self.user_id,
            "我最近和伴侣沟通很少。",
            kind="relationship",
            module="all",
            title="关系近况",
        )
        updated = memory_assistant.update_memory(
            self.user_id,
            memory["id"],
            content="我们最近开始每周留一次完整对话时间。",
            title="关系新进展",
        )
        self.assertEqual(updated["title"], "关系新进展")
        self.assertIn("每周留一次", updated["content"])
        self.assertTrue(memory_assistant.archive_memory(self.user_id, memory["id"]))
        self.assertFalse(
            any(item["id"] == memory["id"] for item in memory_assistant.list_memories(self.user_id))
        )

    def test_practice_session_persists_turns(self) -> None:
        app_db.create_practice_session(
            sid="practice-persist-test",
            user_id=self.user_id,
            track="workplace",
            mode="focus",
            scenario={"question": "说明项目延期"},
            memory_ids=["record:memory"],
        )
        app_db.append_practice_turn(
            session_id="practice-persist-test",
            user_id=self.user_id,
            role="user",
            content="我会先说影响，再说明延期原因。",
        )
        turns = app_db.list_practice_turns("practice-persist-test", self.user_id)
        self.assertEqual(len(turns), 1)
        self.assertEqual(turns[0]["role"], "user")


if __name__ == "__main__":
    unittest.main()
