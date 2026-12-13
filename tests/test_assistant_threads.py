from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path


class AssistantThreadMemoryTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["COGNITIVE_DB"] = str(Path(self.temp_dir.name) / "assistant-threads.db")
        os.environ["DISABLE_LLM"] = "1"

        import app_db
        import memory_assistant

        self.app_db = app_db
        self.memory_assistant = memory_assistant
        app_db.init_db()
        self.user_id, _ = app_db.register_user(
            "thread_test",
            "securepass123",
            {"display_name": "对话测试"},
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_new_threads_scope_recent_history_and_search(self) -> None:
        first = self.app_db.create_assistant_thread(
            self.user_id,
            title="新对话",
            kind="today",
        )
        second = self.app_db.create_assistant_thread(
            self.user_id,
            title="新对话",
            kind="today",
        )

        self.memory_assistant.chat(
            self.user_id,
            "我喜欢喝牛奶",
            "zh",
            "today",
            thread_id=first["id"],
        )
        self.memory_assistant.chat(
            self.user_id,
            "我今天有点累",
            "zh",
            "today",
            thread_id=second["id"],
        )

        first_history = self.memory_assistant.history(
            self.user_id,
            thread_id=first["id"],
        )
        second_history = self.memory_assistant.history(
            self.user_id,
            thread_id=second["id"],
        )
        self.assertIn("牛奶", " ".join(item["content"] for item in first_history))
        self.assertNotIn("有点累", " ".join(item["content"] for item in first_history))
        self.assertIn("有点累", " ".join(item["content"] for item in second_history))
        self.assertNotIn("牛奶", " ".join(item["content"] for item in second_history))

        updated = self.app_db.get_assistant_thread(self.user_id, first["id"])
        self.assertNotEqual(updated["title"], "新对话")
        search = self.memory_assistant.search(self.user_id, "牛奶")
        self.assertTrue(search["messages"])
        self.assertEqual(search["messages"][0]["thread_id"], first["id"])

    def test_project_threads_share_condensed_context(self) -> None:
        first = self.app_db.create_assistant_thread(
            self.user_id,
            title="答辩方法",
            kind="research",
            project_key="research:defense",
            project_label="论文答辩",
        )
        self.memory_assistant.chat(
            self.user_id,
            "记住：论文答辩需要重点准备方法部分。",
            "zh",
            "research",
            thread_id=first["id"],
            project_key="research:defense",
            project_label="论文答辩",
        )
        summaries = self.app_db.project_thread_summaries(
            self.user_id,
            "research:defense",
        )
        self.assertEqual(len(summaries), 1)
        self.assertIn("方法部分", summaries[0]["summary"])

        second = self.app_db.create_assistant_thread(
            self.user_id,
            title="答辩演练",
            kind="practice",
            project_key="research:defense",
            project_label="论文答辩",
        )
        result = self.memory_assistant.chat(
            self.user_id,
            "这个项目接下来怎么继续？",
            "zh",
            "practice",
            thread_id=second["id"],
            project_key="research:defense",
            project_label="论文答辩",
        )
        self.assertTrue(
            any(item.get("kind") == "conversation_memory" for item in result["memories"])
        )

    def test_temporary_instruction_stays_inside_thread(self) -> None:
        thread = self.app_db.create_assistant_thread(
            self.user_id,
            title="临时决定",
            kind="today",
        )
        before = self.memory_assistant.list_memories(self.user_id, status="all")
        result = self.memory_assistant.chat(
            self.user_id,
            "这次先不考虑导师那个问题",
            "zh",
            "today",
            thread_id=thread["id"],
        )
        after = self.memory_assistant.list_memories(self.user_id, status="all")
        self.assertEqual(len(before), len(after))
        self.assertEqual(result["action"]["type"], "thread_memory_saved")
        self.assertIn("当前对话", result["text"])
        stored = self.app_db.get_assistant_thread(self.user_id, thread["id"])
        self.assertIn("导师", stored["summary"])


if __name__ == "__main__":
    unittest.main()
