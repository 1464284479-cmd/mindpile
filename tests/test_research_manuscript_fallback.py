from __future__ import annotations

import io
import os
import unittest
import zipfile
from unittest.mock import patch

import research_api


class ResearchManuscriptFallbackTest(unittest.TestCase):
    def test_manuscript_uses_grounded_local_fallback_when_model_is_unavailable(self) -> None:
        sources = [
            {
                "id": "a" * 16,
                "title": "Multi-agent coordination study",
                "authors": "Example Author",
                "year": "2025",
                "method": "定性研究",
                "sample_text": "12 个协作案例",
                "findings": ["任务分解有助于降低协调成本"],
                "contributions": ["提出协作框架"],
                "limitations": ["样本范围有限"],
                "future_directions": ["增加真实环境验证"],
                "keywords": ["多智能体", "协作"],
            },
            {
                "id": "b" * 16,
                "title": "Planning mechanisms for LLM agents",
                "authors": "Example Author",
                "year": "2025",
                "method": "调查研究",
                "sample_text": "代表性文献",
                "findings": ["规划机制影响多步任务表现"],
                "contributions": ["整理规划方法"],
                "limitations": ["缺少统一评价协议"],
                "future_directions": ["建立标准化评测"],
                "keywords": ["规划", "多智能体"],
            },
        ]
        project = {
            "id": "c" * 24,
            "title": "多智能体协作机制研究",
            "question": "多智能体协作框架如何影响任务表现？",
            "sources": sources,
            "review": {
                "title": "多智能体协作机制研究",
                "abstract": "本文比较两项代表性研究的方法、发现与局限。",
                "keywords": ["多智能体", "协作", "规划"],
                "introduction": {
                    "background": [{"text": "已有研究关注规划与协作。", "source_ids": ["a" * 16]}],
                    "research_question": "多智能体协作框架如何影响任务表现？",
                    "theoretical_rationale": [{"text": "需要比较规划与协调机制。", "source_ids": ["b" * 16]}],
                    "practical_rationale": [{"text": "研究结果需要真实环境验证。", "source_ids": ["a" * 16]}],
                },
                "status": [
                    {
                        "theme": "协作机制",
                        "summary": "任务分解可以降低协调复杂度。",
                        "methods": ["定性研究"],
                        "source_ids": ["a" * 16],
                    }
                ],
                "contributions": [{"text": "整理协作框架。", "source_ids": ["a" * 16]}],
                "limitations": [{"text": "样本范围有限。", "source_ids": ["a" * 16]}],
                "directions": [
                    {
                        "problem": "缺少真实环境证据",
                        "direction": "开展长期部署研究",
                        "solution": "记录真实任务中的协作表现",
                        "source_ids": ["a" * 16],
                    }
                ],
                "conclusion": [{"text": "现有证据支持条件性结论。", "source_ids": ["a" * 16, "b" * 16]}],
                "hypotheses": [{"text": "任务分解会降低协调成本。", "source_ids": ["a" * 16]}],
                "references": [],
            },
            "matrix": [],
        }
        with patch.dict(os.environ, {"DISABLE_LLM": "1"}, clear=False):
            manuscript = research_api._build_manuscript(project, "zh")
        self.assertEqual(manuscript["generation_mode"], "local-fallback")
        self.assertEqual(len(manuscript["sections"]), 6)
        self.assertGreater(manuscript["character_count"], 900)
        self.assertEqual(len(manuscript["references"]), 2)
        self.assertTrue(manuscript["model_error"])

        project["manuscript"] = manuscript
        document = research_api._manuscript_docx(project)
        self.assertGreater(len(document), 10_000)
        self.assertTrue(zipfile.is_zipfile(io.BytesIO(document)))


if __name__ == "__main__":
    unittest.main()
