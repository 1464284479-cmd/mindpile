from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path


PROJECT = Path(__file__).resolve().parents[1]


class MemoryAssistantRecallTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["COGNITIVE_DB"] = str(Path(self.temp_dir.name) / "memory-test.db")
        os.environ["DISABLE_LLM"] = "1"
        import app_db
        import memory_assistant

        self.app_db = app_db
        self.memory_assistant = memory_assistant
        app_db.init_db()
        self.user_id, _ = app_db.register_user(
            "recall_test",
            "securepass123",
            {
                "display_name": "测试用户",
                "profession": "全栈开发",
                "industry": "互联网",
                "focus_goal": "完成系统演示",
            },
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_named_memory_lifecycle_does_not_return_profile_facts(self) -> None:
        remembered = self.memory_assistant.chat(
            self.user_id,
            "记住：我的专属验证词是牛奶麦片。",
            "zh",
            "today",
        )
        self.assertEqual(remembered["intent"], "remember")
        self.assertIn("牛奶麦片", remembered["text"])

        recalled = self.memory_assistant.chat(
            self.user_id,
            "你记得我的专属验证词是什么吗？",
            "zh",
            "today",
        )
        self.assertEqual(recalled["intent"], "recall")
        self.assertIn("牛奶麦片", recalled["text"])
        self.assertEqual(len(recalled["memories"]), 1)
        self.assertIn("牛奶麦片", recalled["memories"][0]["content"])

        forgotten = self.memory_assistant.chat(
            self.user_id,
            "忘记我的专属验证词是牛奶麦片。",
            "zh",
            "today",
        )
        self.assertEqual(forgotten["intent"], "forget")
        self.assertIn("牛奶麦片", forgotten["text"])
        self.assertIn("已从长期记忆中移除", forgotten["text"])

        recalled_after_delete = self.memory_assistant.chat(
            self.user_id,
            "你记得我的专属验证词是什么吗？",
            "zh",
            "today",
        )
        self.assertNotIn("牛奶麦片", recalled_after_delete["text"])
        self.assertIn("没有找到", recalled_after_delete["text"])
        self.assertEqual(recalled_after_delete["memories"], [])

    def test_natural_personal_statement_is_saved_and_recalled(self) -> None:
        remembered = self.memory_assistant.chat(
            self.user_id,
            "我喜欢喝牛奶",
            "zh",
            "today",
        )
        self.assertEqual(remembered["intent"], "remember")
        self.assertIn("牛奶", remembered["text"])
        self.assertEqual(len(remembered["memories"]), 1)

        recalled = self.memory_assistant.chat(
            self.user_id,
            "请问我喜欢喝什么？",
            "zh",
            "today",
        )
        self.assertEqual(recalled["intent"], "recall")
        self.assertIn("牛奶", recalled["text"])
        self.assertNotIn("全栈开发", recalled["text"])
        self.assertNotIn("互联网", recalled["text"])
        self.assertIn("牛奶", recalled["memories"][0]["content"])
        self.assertEqual(len(recalled["memories"]), 1)

    def test_natural_dietary_memory_and_contextual_advice(self) -> None:
        breakfast = self.memory_assistant.chat(
            self.user_id,
            "我早上经常喝牛奶，咖啡喝得很少。",
            "zh",
            "today",
        )
        self.assertEqual(breakfast["intent"], "remember")
        self.assertIn("已写入个人记忆", breakfast["text"])

        breakfast_recall = self.memory_assistant.chat(
            self.user_id,
            "我早上一般喝什么？",
            "zh",
            "today",
        )
        self.assertEqual(breakfast_recall["intent"], "recall")
        self.assertIn("牛奶", breakfast_recall["text"])
        self.assertIn("咖啡", breakfast_recall["text"])
        self.assertNotIn("全栈开发", breakfast_recall["text"])

        sugar = self.memory_assistant.chat(
            self.user_id,
            "最近在控制糖分，奶茶都点三分糖。",
            "zh",
            "today",
        )
        self.assertEqual(sugar["intent"], "remember")

        drink_advice = self.memory_assistant.chat(
            self.user_id,
            "帮我点杯奶茶，甜度怎么选？",
            "zh",
            "today",
        )
        self.assertEqual(drink_advice["intent"], "recall")
        self.assertIn("三分糖", drink_advice["text"])
        self.assertNotIn("全栈开发", drink_advice["text"])
        self.assertNotIn("互联网", drink_advice["text"])

        allergy = self.memory_assistant.chat(
            self.user_id,
            "我对花生过敏，吃了会起疹子。",
            "zh",
            "today",
        )
        self.assertEqual(allergy["intent"], "remember")

        afternoon_tea = self.memory_assistant.chat(
            self.user_id,
            "帮我选份下午茶，要注意什么？",
            "zh",
            "today",
        )
        self.assertIn("花生", afternoon_tea["text"])
        self.assertIn("三分糖", afternoon_tea["text"])
        self.assertNotIn("全栈开发", afternoon_tea["text"])

    def test_event_recall_and_unknown_memory_do_not_use_profile(self) -> None:
        event = self.memory_assistant.chat(
            self.user_id,
            "昨晚跟导师讨论，他建议把实验组拆得更细。",
            "zh",
            "today",
        )
        self.assertEqual(event["intent"], "remember")

        event_recall = self.memory_assistant.chat(
            self.user_id,
            "导师昨天对我的实验提了什么修改意见？",
            "zh",
            "today",
        )
        self.assertEqual(event_recall["intent"], "recall")
        self.assertIn("实验组拆得更细", event_recall["text"])
        self.assertNotIn("全栈开发", event_recall["text"])

        unknown = self.memory_assistant.chat(
            self.user_id,
            "我喜欢潜水吗？",
            "zh",
            "today",
        )
        self.assertIn("没有找到", unknown["text"])
        self.assertEqual(unknown["memories"], [])
        self.assertNotIn("全栈开发", unknown["text"])

        general = self.memory_assistant.chat(
            self.user_id,
            "香菜放冰箱能放多久？",
            "zh",
            "today",
        )
        self.assertEqual(general["intent"], "general")
        self.assertIn("3 到 5 天", general["text"])
        self.assertNotIn("全栈开发", general["text"])
        self.assertFalse(
            any("香菜" in item["content"] for item in self.memory_assistant.list_memories(self.user_id))
        )

    def test_preference_update_and_targeted_cancellation(self) -> None:
        self.memory_assistant.chat(
            self.user_id,
            "我早上经常喝牛奶，咖啡喝得很少。",
            "zh",
            "today",
        )
        self.memory_assistant.chat(
            self.user_id,
            "我对花生过敏，吃了会起疹子。",
            "zh",
            "today",
        )
        updated = self.memory_assistant.chat(
            self.user_id,
            "刚才说得不准确，我现在主要还是喝无糖豆奶，牛奶很少喝了。",
            "zh",
            "today",
        )
        self.assertEqual(updated["intent"], "remember")
        self.assertIn("无糖豆奶", updated["text"])

        current = self.memory_assistant.chat(
            self.user_id,
            "我现在早餐更常喝什么？",
            "zh",
            "today",
        )
        self.assertIn("无糖豆奶", current["text"])

        cancelled = self.memory_assistant.chat(
            self.user_id,
            "以后别再把牛奶当成我的早餐偏好。",
            "zh",
            "today",
        )
        self.assertEqual(cancelled["intent"], "forget")
        self.assertIn("我早上经常喝牛奶", cancelled["text"])
        self.assertNotIn("花生", cancelled["text"])

        combined = self.memory_assistant.chat(
            self.user_id,
            "我的早餐偏好里还有牛奶吗？我对花生过敏吗？",
            "zh",
            "today",
        )
        self.assertIn("不再包含牛奶", combined["text"])
        self.assertIn("花生", combined["text"])
        active = self.memory_assistant.list_memories(self.user_id)
        self.assertTrue(any("花生" in item["content"] for item in active))
        self.assertFalse(
            any(
                "我早上经常喝牛奶" in item["content"]
                for item in active
            )
        )


if __name__ == "__main__":
    unittest.main()
