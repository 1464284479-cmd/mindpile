# -*- coding: utf-8 -*-
"""Structured PDF report for an Arena practice session."""

from __future__ import annotations

import math
import time
from collections import Counter
from datetime import datetime
from io import BytesIO
from typing import Any
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Circle, Drawing, Line, Polygon, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


FONT = "STSong-Light"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))

DIMENSIONS = [
    ("logic", "逻辑", "Logic"),
    ("pressure", "抗压", "Pressure"),
    ("accuracy", "准确", "Accuracy"),
    ("adaptability", "应变", "Adaptability"),
    ("mainline", "主线", "Mainline"),
]

TRACK_DIMENSIONS = {
    "interview": DIMENSIONS,
    "defense": [
        ("logic", "论证", "Argument"),
        ("pressure", "质疑稳定", "Composure"),
        ("accuracy", "证据", "Evidence"),
        ("adaptability", "边界调整", "Boundary"),
        ("mainline", "研究主线", "Research line"),
    ],
    "workplace": [
        ("logic", "结论", "Conclusion"),
        ("pressure", "压力稳定", "Composure"),
        ("accuracy", "事实", "Accuracy"),
        ("adaptability", "备选方案", "Fallback"),
        ("mainline", "决策请求", "Decision"),
    ],
    "relationship": [
        ("logic", "表达", "Clarity"),
        ("pressure", "情绪稳定", "Regulation"),
        ("accuracy", "事实", "Accuracy"),
        ("adaptability", "回应空间", "Respect"),
        ("mainline", "需要边界", "Need"),
    ],
}

TRACK_LABELS = {
    "interview": ("技术面试", "Technical interview"),
    "defense": ("学术答辩", "Academic defence"),
    "workplace": ("职场沟通", "Workplace communication"),
    "relationship": ("关系沟通", "Relationship communication"),
}

COPY = {
    "zh": {
        "title": "Pilo 练习报告",
        "subtitle": "表现评估、对话记录与下一步",
        "generated": "生成时间",
        "session": "训练编号",
        "duration": "训练时长",
        "questions": "主题题",
        "followups": "追问",
        "score": "综合得分",
        "dimensions": "能力维度",
        "blindspots": "领域知识盲点",
        "review": "建议复习顺序",
        "answers": "逐题复盘",
        "question": "题目",
        "your_answer": "你的回答",
        "feedback": "考官反馈",
        "covered": "已命中",
        "gaps": "待补齐",
        "knowledge": "知识定位",
        "reference": "参考框架",
        "follow_trail": "追问链路",
        "follow_answer": "你的回答",
        "follow_feedback": "本轮反馈",
        "next": "下一轮训练建议",
        "recording": "录音说明",
        "recording_note": "语音复盘仅保存在做题时的浏览器中，不会自动上传，也不会写入本 PDF。",
        "none": "暂无",
        "score_unit": "分",
        "mode_focus": "逐题复盘",
        "mode_stress": "压力追问",
        "overview": "本轮共完成 {questions} 道主题题和 {followups} 轮追问。优势维度为{best}，下一轮应优先提升{weakest}。",
        "tip_prefix": "优先把盲点转化为可复述、可验证的知识单元，再用新题检验迁移。",
        "page": "第 {page} 页",
    },
    "en": {
        "title": "Pilo Practice Review",
        "subtitle": "Performance, conversation record, and next step",
        "generated": "Generated",
        "session": "Session",
        "duration": "Duration",
        "questions": "Main questions",
        "followups": "Follow-ups",
        "score": "Overall score",
        "dimensions": "Capability dimensions",
        "blindspots": "Knowledge gaps",
        "review": "Suggested review order",
        "answers": "Answer review",
        "question": "Question",
        "your_answer": "Your answer",
        "feedback": "Examiner feedback",
        "covered": "Covered",
        "gaps": "To build",
        "knowledge": "Knowledge map",
        "reference": "Reference framework",
        "follow_trail": "Follow-up trail",
        "follow_answer": "Your answer",
        "follow_feedback": "Round feedback",
        "next": "Next practice actions",
        "recording": "Audio note",
        "recording_note": "Audio review stays in the browser used for practice. It is neither uploaded automatically nor embedded in this PDF.",
        "none": "None",
        "score_unit": "",
        "mode_focus": "Focused review",
        "mode_stress": "Pressure follow-ups",
        "overview": "This session included {questions} main questions and {followups} follow-ups. Strongest dimension: {best}; next focus: {weakest}.",
        "tip_prefix": "Turn each gap into a concise, verifiable knowledge unit, then test transfer with a new question.",
        "page": "Page {page}",
    },
}


def _safe(value: Any) -> str:
    return escape(str(value or "")).replace("\n", "<br/>")


def _styles():
    sample = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "ArenaTitle",
            parent=sample["Title"],
            fontName=FONT,
            fontSize=23,
            leading=31,
            textColor=colors.HexColor("#17222B"),
            alignment=TA_CENTER,
            spaceAfter=7,
        ),
        "subtitle": ParagraphStyle(
            "ArenaSubtitle",
            parent=sample["Normal"],
            fontName=FONT,
            fontSize=9.5,
            leading=15,
            textColor=colors.HexColor("#64727D"),
            alignment=TA_CENTER,
            spaceAfter=15,
        ),
        "h1": ParagraphStyle(
            "ArenaH1",
            parent=sample["Heading1"],
            fontName=FONT,
            fontSize=14,
            leading=21,
            textColor=colors.HexColor("#315976"),
            spaceBefore=8,
            spaceAfter=8,
        ),
        "h2": ParagraphStyle(
            "ArenaH2",
            parent=sample["Heading2"],
            fontName=FONT,
            fontSize=12,
            leading=18,
            textColor=colors.HexColor("#17222B"),
            spaceBefore=8,
            spaceAfter=5,
        ),
        "body": ParagraphStyle(
            "ArenaBody",
            parent=sample["BodyText"],
            fontName=FONT,
            fontSize=9.2,
            leading=15,
            textColor=colors.HexColor("#36444E"),
            alignment=TA_LEFT,
            spaceAfter=5,
        ),
        "small": ParagraphStyle(
            "ArenaSmall",
            parent=sample["BodyText"],
            fontName=FONT,
            fontSize=8,
            leading=12.5,
            textColor=colors.HexColor("#687780"),
            spaceAfter=3,
        ),
        "label": ParagraphStyle(
            "ArenaLabel",
            parent=sample["BodyText"],
            fontName=FONT,
            fontSize=7.5,
            leading=11,
            textColor=colors.HexColor("#73818A"),
            spaceAfter=2,
        ),
    }


def _footer(canvas, doc, lang: str):
    copy = COPY[lang]
    canvas.saveState()
    canvas.setFont(FONT, 7.5)
    canvas.setFillColor(colors.HexColor("#84919A"))
    canvas.drawString(17 * mm, 9 * mm, "MindPile Practice Arena")
    canvas.drawRightString(193 * mm, 9 * mm, copy["page"].format(page=doc.page))
    canvas.restoreState()


def _group_answers(answers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for item in answers:
        if not isinstance(item, dict):
            continue
        if item.get("is_follow"):
            if current:
                current["follows"].append(item)
            continue
        current = {"main": item, "follows": []}
        groups.append(current)
    return groups


def _unique(values: list[Any]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        text = str(value or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        result.append(text)
    return result


def _knowledge_tokens(item: dict[str, Any]) -> list[str]:
    knowledge = item.get("knowledge") if isinstance(item.get("knowledge"), dict) else {}
    values = list(knowledge.get("keywords", []) or [])
    for branch in knowledge.get("mindmap", []) or []:
        if not isinstance(branch, dict):
            continue
        values.append(branch.get("name") or branch.get("label") or "")
        values.extend(branch.get("children", []) or [])
    return _unique(values)


def _radar(values: list[float], labels: list[str]) -> Drawing:
    drawing = Drawing(400, 228)
    cx, cy, radius = 200, 112, 72
    count = len(values)
    for level in (0.25, 0.5, 0.75, 1.0):
        points: list[float] = []
        for index in range(count):
            angle = math.pi / 2 + index * 2 * math.pi / count
            points.extend(
                [
                    cx + math.cos(angle) * radius * level,
                    cy + math.sin(angle) * radius * level,
                ]
            )
        drawing.add(
            Polygon(
                points,
                fillColor=None,
                strokeColor=colors.HexColor("#DCE3E7"),
                strokeWidth=0.55,
            )
        )
    for index, label in enumerate(labels):
        angle = math.pi / 2 + index * 2 * math.pi / count
        end_x = cx + math.cos(angle) * radius
        end_y = cy + math.sin(angle) * radius
        drawing.add(
            Line(cx, cy, end_x, end_y, strokeColor=colors.HexColor("#E7ECEF"), strokeWidth=0.55)
        )
        label_x = cx + math.cos(angle) * (radius + 35) - 20
        label_y = cy + math.sin(angle) * (radius + 22) - 4
        drawing.add(
            String(
                label_x,
                label_y,
                label,
                fontName=FONT,
                fontSize=7.5,
                fillColor=colors.HexColor("#4A5963"),
            )
        )
    points = []
    for index, value in enumerate(values):
        angle = math.pi / 2 + index * 2 * math.pi / count
        points.extend(
            [
                cx + math.cos(angle) * radius * max(0, min(value, 100)) / 100,
                cy + math.sin(angle) * radius * max(0, min(value, 100)) / 100,
            ]
        )
    drawing.add(
        Polygon(
            points,
            fillColor=colors.Color(0.51, 0.68, 0.82, alpha=0.25),
            strokeColor=colors.HexColor("#5F8CAD"),
            strokeWidth=1.6,
        )
    )
    for point_index in range(0, len(points), 2):
        drawing.add(
            Circle(
                points[point_index],
                points[point_index + 1],
                2.5,
                fillColor=colors.HexColor("#5F8CAD"),
                strokeColor=colors.white,
                strokeWidth=0.8,
            )
        )
    return drawing


def _metric_table(scores: dict[str, float], lang: str, styles) -> Table:
    rows = []
    for key, zh, en in DIMENSIONS:
        label = zh if lang == "zh" else en
        value = float(scores.get(key, 0))
        rows.append(
            [
                Paragraph(_safe(label), styles["body"]),
                Paragraph(f"<b>{round(value)}</b> / 100", styles["body"]),
            ]
        )
    table = Table(rows, colWidths=[45 * mm, 130 * mm], rowHeights=9 * mm)
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F3F7F9")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#DDE5E9")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
            ]
        )
    )
    return table


def _chip_cell(items: list[str], lang: str, styles, empty_color: str) -> Table | Paragraph:
    if not items:
        return Paragraph(COPY[lang]["none"], styles["small"])
    rows = [[Paragraph(f"• {_safe(item)}", styles["small"])] for item in items]
    table = Table(rows, colWidths=[79 * mm])
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(empty_color)),
                ("BOX", (0, 0), (-1, -1), 0.3, colors.HexColor("#E2E8EB")),
                ("INNERGRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#E8EDEF")),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return table


def _build_actions(scores: dict[str, float], gaps: list[str], lang: str) -> list[str]:
    zh = {
        "logic": "用“结论 - 依据 - 取舍 - 验证”重答最低分题目，并把每一步压缩成一句话。",
        "pressure": "开启压力追问，只保留 20 秒准备时间，练习在被追问时稳住主线。",
        "accuracy": "先复习本轮盲点，再不查看参考答案复述概念边界和适用条件。",
        "adaptability": "为最低分题目补充一个失败场景，说明触发条件、降级动作和验证指标。",
        "mainline": "把每个回答压缩为一句主张，再补三项证据，避免背景信息盖过结论。",
    }
    en = {
        "logic": "Re-answer the lowest-scoring question with a conclusion, evidence, trade-off, and verification.",
        "pressure": "Use pressure mode with only 20 seconds of preparation and hold the mainline under follow-ups.",
        "accuracy": "Review the session's gaps, then restate each concept boundary without looking at the reference.",
        "adaptability": "Add one failure scenario to the weakest answer, including trigger, fallback, and validation.",
        "mainline": "Compress each answer into one claim and add three pieces of evidence.",
    }
    ranked = sorted(DIMENSIONS, key=lambda item: float(scores.get(item[0], 0)))
    actions = [(zh if lang == "zh" else en)[item[0]] for item in ranked[:2]]
    if gaps:
        actions.append(
            f"将“{gaps[0]}”整理成 3 分钟讲解，并补一个可验证案例。"
            if lang == "zh"
            else f"Turn “{gaps[0]}” into a three-minute explanation with one verifiable example."
        )
    else:
        actions.append(
            "完成一次同岗位新题训练，验证本轮修正是否能迁移。"
            if lang == "zh"
            else "Run one new question from the same role to test whether the correction transfers."
        )
    return actions


def _question_block(
    group: dict[str, Any],
    index: int,
    copy: dict[str, str],
    styles,
    lang: str,
) -> list[Any]:
    main = group["main"]
    evaluation = main.get("evaluation") if isinstance(main.get("evaluation"), dict) else {}
    knowledge = main.get("knowledge") if isinstance(main.get("knowledge"), dict) else {}
    hits = _unique(list(evaluation.get("hits", []) or []))[:8]
    gaps = _unique(list(evaluation.get("blindspots", []) or []))[:8]
    tokens = _knowledge_tokens(main)[:12]
    story: list[Any] = [
        Paragraph(f"Q{index:02d}  {_safe(main.get('question'))}", styles["h2"]),
        Paragraph(
            f"<b>{copy['score']}:</b> {round(float(evaluation.get('score', 0)))} / 100"
            f"　　<b>{copy['follow_trail']}:</b> {len(group['follows'])}",
            styles["small"],
        ),
    ]
    answer_table = Table(
        [[
            Paragraph(f"<b>{copy['your_answer']}</b>", styles["label"]),
            Paragraph(_safe(main.get("answer")), styles["body"]),
        ]],
        colWidths=[29 * mm, 146 * mm],
    )
    answer_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT),
                ("BACKGROUND", (0, 0), (0, 0), colors.HexColor("#F2F7FA")),
                ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#DDE6EA")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(answer_table)
    story.append(Paragraph(f"<b>{copy['feedback']}</b>", styles["body"]))
    story.append(Paragraph(_safe(evaluation.get("comment")), styles["body"]))
    signals = Table(
        [[
            Paragraph(f"<b>{copy['covered']}</b>", styles["label"]),
            Paragraph(f"<b>{copy['gaps']}</b>", styles["label"]),
        ], [
            _chip_cell(hits, lang, styles, "#F4F9F3"),
            _chip_cell(gaps, lang, styles, "#FFF7F0"),
        ]],
        colWidths=[87.5 * mm, 87.5 * mm],
    )
    signals.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 2),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
            ]
        )
    )
    story.append(signals)
    story.append(Paragraph(f"<b>{copy['knowledge']}</b>", styles["body"]))
    story.append(
        Paragraph(" · ".join(_safe(item) for item in tokens) if tokens else copy["none"], styles["body"])
    )
    reference = str(knowledge.get("reference", "") or "")
    if reference:
        story.append(Paragraph(f"<b>{copy['reference']}</b>", styles["body"]))
        story.append(Paragraph(_safe(reference), styles["body"]))
    for follow_index, follow in enumerate(group["follows"], 1):
        follow_eval = follow.get("evaluation") if isinstance(follow.get("evaluation"), dict) else {}
        story.append(
            Paragraph(
                f"<b>{copy['follow_trail']} {follow_index}:</b> {_safe(follow.get('question'))}",
                styles["small"],
            )
        )
        story.append(
            Paragraph(
                f"<b>{copy['follow_answer']}:</b> {_safe(follow.get('answer'))}",
                styles["body"],
            )
        )
        story.append(
            Paragraph(
                f"<b>{copy['follow_feedback']} ({round(float(follow_eval.get('score', 0)))}):</b> "
                f"{_safe(follow_eval.get('comment'))}",
                styles["small"],
            )
        )
    story.append(Spacer(1, 4))
    story.append(HRFlowable(width="100%", color=colors.HexColor("#E8EDEF")))
    return story


def build_arena_report_pdf(session: dict[str, Any], lang: str = "zh") -> bytes:
    lang = "en" if lang == "en" else "zh"
    copy = COPY[lang]
    styles = _styles()
    answers = [item for item in session.get("answers", []) if isinstance(item, dict)]
    groups = _group_answers(answers)
    evaluations = [
        item.get("evaluation")
        for item in answers
        if isinstance(item.get("evaluation"), dict)
    ]
    track_key = {
        "upward": "workplace",
        "negotiation": "workplace",
        "crisis": "workplace",
        "daily": "relationship",
    }.get(str(session.get("track", "interview")), str(session.get("track", "interview")))
    dimensions = TRACK_DIMENSIONS.get(track_key, DIMENSIONS)
    scores = {
        key: round(
            sum(float(item.get("dimensions", {}).get(key, 0)) for item in evaluations)
            / max(len(evaluations), 1)
        )
        for key, _zh, _en in dimensions
    }
    overall = round(
        sum(float(item.get("score", 0)) for item in evaluations)
        / max(len(evaluations), 1)
    )
    gaps = _unique(
        [
            gap
            for item in evaluations
            for gap in (item.get("blindspots", []) or [])
        ]
    )
    gap_counts = Counter(
        str(gap)
        for item in evaluations
        for gap in (item.get("blindspots", []) or [])
    )
    ranked_dims = sorted(dimensions, key=lambda item: scores.get(item[0], 0), reverse=True)
    dimension_label = lambda item: item[1] if lang == "zh" else item[2]
    track_label = TRACK_LABELS.get(track_key, TRACK_LABELS["interview"])[0 if lang == "zh" else 1]
    mode_label = copy["mode_stress"] if session.get("mode") == "stress" else copy["mode_focus"]
    started_at = float(session.get("started_at", time.time()))
    finished_at = float(session.get("finished_at", time.time()))
    duration_seconds = max(0, round(finished_at - started_at))
    duration_text = f"{duration_seconds // 60:02d}:{duration_seconds % 60:02d}"
    session_id = str(session.get("sid", ""))
    messages = [
        Paragraph(copy["title"], styles["title"]),
        Paragraph(
            f"{track_label} · {mode_label} · {session.get('industry', '') or '-'} · {session.get('job', '') or '-'}",
            styles["subtitle"],
        ),
    ]
    info = Table(
        [
            [
                Paragraph(f"<b>{copy['generated']}</b>", styles["small"]),
                Paragraph(datetime.now().strftime("%Y-%m-%d %H:%M"), styles["small"]),
                Paragraph(f"<b>{copy['session']}</b>", styles["small"]),
                Paragraph(_safe(session_id[-12:]), styles["small"]),
            ],
            [
                Paragraph(f"<b>{copy['duration']}</b>", styles["small"]),
                Paragraph(duration_text, styles["small"]),
                Paragraph(f"<b>{copy['score']}</b>", styles["small"]),
                Paragraph(f"{overall} / 100", styles["small"]),
            ],
            [
                Paragraph(f"<b>{copy['questions']}</b>", styles["small"]),
                Paragraph(str(len(groups)), styles["small"]),
                Paragraph(f"<b>{copy['followups']}</b>", styles["small"]),
                Paragraph(str(sum(len(group["follows"]) for group in groups)), styles["small"]),
            ],
        ],
        colWidths=[27 * mm, 61 * mm, 27 * mm, 60 * mm],
    )
    info.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F6F8")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F1F6F8")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#DCE4E8")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    messages.extend(
        [
            info,
            Spacer(1, 8),
            Paragraph(
                copy["overview"].format(
                    questions=len(groups),
                    followups=sum(len(group["follows"]) for group in groups),
                    best=dimension_label(ranked_dims[0]),
                    weakest=dimension_label(ranked_dims[-1]),
                ),
                styles["body"],
            ),
            Paragraph(copy["dimensions"], styles["h1"]),
            _radar([scores[key] for key, _zh, _en in DIMENSIONS], [dimension_label(item) for item in DIMENSIONS]),
            Spacer(1, 4),
            _metric_table(scores, lang, styles),
            Paragraph(copy["blindspots"], styles["h1"]),
            Paragraph(
                " · ".join(f"{_safe(word)} ({count})" for word, count in gap_counts.most_common(10))
                if gap_counts
                else copy["none"],
                styles["body"],
            ),
            Paragraph(copy["review"], styles["h1"]),
        ]
    )
    for index, gap in enumerate(gaps[:6], 1):
        messages.append(Paragraph(f"{index}. {_safe(gap)}", styles["body"]))
    messages.extend(
        [
            Paragraph(copy["next"], styles["h1"]),
            Paragraph("<b>" + _safe(copy["tip_prefix"]) + "</b>", styles["body"]),
        ]
    )
    for index, action in enumerate(_build_actions(scores, gaps, lang), 1):
        messages.append(Paragraph(f"{index}. {_safe(action)}", styles["body"]))
    messages.extend(
        [
            Paragraph(copy["recording"], styles["h1"]),
            Paragraph(copy["recording_note"], styles["small"]),
        ]
    )
    for index, group in enumerate(groups, 1):
        messages.append(PageBreak() if index > 1 else Spacer(1, 7))
        messages.append(Paragraph(f"{copy['answers']} · Q{index:02d}", styles["h1"]))
        messages.extend(_question_block(group, index, copy, styles, lang))

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=17 * mm,
        leftMargin=17 * mm,
        topMargin=16 * mm,
        bottomMargin=17 * mm,
        title=copy["title"],
        author="MindPile",
    )
    footer = lambda canvas, doc: _footer(canvas, doc, lang)
    doc.build(messages, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()
