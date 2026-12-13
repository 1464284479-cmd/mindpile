# -*- coding: utf-8 -*-
"""Cognitive-profile PDF report with a custom radar chart."""

from __future__ import annotations

import math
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
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


FONT = "STSong-Light"
pdfmetrics.registerFont(UnicodeCIDFont(FONT))

COPY = {
    "zh": {
        "title": "个人认知体检报告",
        "subtitle": "MindPile · 长期记忆与认知弹性档案",
        "profile": "档案",
        "generated": "生成时间",
        "summary": "能力概览",
        "radar": "认知维度",
        "activity": "近期训练记录",
        "blindspots": "高频卡壳与注意偏向",
        "advice": "下一步训练建议",
        "dimensions": ["主线锚定", "抗压表达", "联想唤醒", "记忆再巩固"],
        "empty": "尚无训练记录。完成一次记忆唤醒、压力对抗或神经闪念后，报告会在此沉淀。",
        "guest": "游客档案",
        "demo": "演示数据",
        "sessions": "训练事件",
        "modules": "覆盖模块",
        "memory": "记忆抽屉",
        "arena": "认知对抗舱",
        "neural": "神经闪念",
        "attention": "认知偏向校准",
        "profile_mod": "认知档案",
        "none": "暂无",
        "tip": "建议每周完成 3 次短训练，并保留一次压力对抗与一次记忆再巩固。先用弱线索唤醒，再查看答案。",
    },
    "en": {
        "title": "Personal Cognitive Check-up",
        "subtitle": "MindPile · Long-term memory and cognitive flexibility",
        "profile": "Profile",
        "generated": "Generated",
        "summary": "Capability overview",
        "radar": "Cognitive dimensions",
        "activity": "Recent training events",
        "blindspots": "Frequent retrieval and attention gaps",
        "advice": "Next training recommendation",
        "dimensions": ["Mainline", "Pressure", "Association", "Reconsolidation"],
        "empty": "No training events yet. Complete a memory retrieval, pressure round, or Neural Spark challenge to build the report.",
        "guest": "Guest profile",
        "demo": "Demo data",
        "sessions": "Events",
        "modules": "Modules",
        "memory": "Memory Drawer",
        "arena": "Pressure Arena",
        "neural": "Neural Spark",
        "attention": "Bias Calibrator",
        "profile_mod": "Cognitive Profile",
        "none": "None",
        "tip": "Complete three short sessions a week, keeping one pressure round and one reconsolidation review. Use weak cues before revealing answers.",
    },
}


def _safe(value: Any) -> str:
    return escape(str(value or "")).replace("\n", "<br/>")


def _styles():
    sample = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "CognitiveTitle",
            parent=sample["Title"],
            fontName=FONT,
            fontSize=25,
            leading=33,
            textColor=colors.HexColor("#1D1D1F"),
            alignment=TA_CENTER,
            spaceAfter=6,
        ),
        "subtitle": ParagraphStyle(
            "CognitiveSubtitle",
            parent=sample["Normal"],
            fontName=FONT,
            fontSize=10,
            leading=16,
            textColor=colors.HexColor("#86868B"),
            alignment=TA_CENTER,
            spaceAfter=18,
        ),
        "h1": ParagraphStyle(
            "CognitiveH1",
            parent=sample["Heading1"],
            fontName=FONT,
            fontSize=14,
            leading=21,
            textColor=colors.HexColor("#0071E3"),
            spaceBefore=8,
            spaceAfter=8,
        ),
        "body": ParagraphStyle(
            "CognitiveBody",
            parent=sample["BodyText"],
            fontName=FONT,
            fontSize=9.2,
            leading=15,
            textColor=colors.HexColor("#424245"),
            alignment=TA_LEFT,
            spaceAfter=5,
        ),
        "small": ParagraphStyle(
            "CognitiveSmall",
            parent=sample["BodyText"],
            fontName=FONT,
            fontSize=8,
            leading=12,
            textColor=colors.HexColor("#6E6E73"),
        ),
    }


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont(FONT, 7.5)
    canvas.setFillColor(colors.HexColor("#86868B"))
    canvas.drawString(18 * mm, 10 * mm, "MindPile")
    canvas.drawRightString(192 * mm, 10 * mm, f"{doc.page}")
    canvas.restoreState()


def _radar(values: list[float], labels: list[str]) -> Drawing:
    drawing = Drawing(360, 225)
    cx, cy, radius = 180, 108, 76
    for level in (0.25, 0.5, 0.75, 1.0):
        points = []
        for index in range(4):
            angle = math.pi / 2 + index * math.pi / 2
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
                strokeColor=colors.HexColor("#D2D2D7"),
                strokeWidth=0.6,
            )
        )
    for index in range(4):
        angle = math.pi / 2 + index * math.pi / 2
        x = cx + math.cos(angle) * radius
        y = cy + math.sin(angle) * radius
        drawing.add(
            Line(cx, cy, x, y, strokeColor=colors.HexColor("#E5E5EA"), strokeWidth=0.6)
        )
        label_x = cx + math.cos(angle) * (radius + 30) - 23
        label_y = cy + math.sin(angle) * (radius + 24) - 4
        drawing.add(
            String(
                label_x,
                label_y,
                labels[index],
                fontName=FONT,
                fontSize=8,
                fillColor=colors.HexColor("#424245"),
            )
        )
    points = []
    dots = []
    for index, value in enumerate(values):
        angle = math.pi / 2 + index * math.pi / 2
        x = cx + math.cos(angle) * radius * max(0, min(value, 100)) / 100
        y = cy + math.sin(angle) * radius * max(0, min(value, 100)) / 100
        points.extend([x, y])
        dots.append((x, y))
    drawing.add(
        Polygon(
            points,
            fillColor=colors.Color(0, 0.443, 0.89, alpha=0.18),
            strokeColor=colors.HexColor("#0071E3"),
            strokeWidth=1.6,
        )
    )
    for x, y in dots:
        drawing.add(
            Circle(
                x,
                y,
                3,
                fillColor=colors.HexColor("#0071E3"),
                strokeColor=colors.white,
                strokeWidth=1,
            )
        )
    return drawing


def _performance(events: list[dict[str, Any]]) -> tuple[list[float], Counter]:
    arena = []
    attention = []
    neural_correct = 0
    neural_total = 0
    memory_positive = 0
    memory_total = 0
    gaps: Counter = Counter()
    for event in events:
        module = event.get("module")
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        if module == "arena":
            score = payload.get("score")
            if score is not None:
                arena.append(float(score))
            for item in payload.get("blindspots", []) or []:
                gaps[str(item)] += 1
        elif module == "attention":
            score = payload.get("mainline_score")
            if score is not None:
                attention.append(float(score))
        elif module == "neural":
            neural_total += 1
            neural_correct += 1 if payload.get("correct") else 0
        elif module == "memory":
            memory_total += 1
            memory_positive += 1 if payload.get("found") else 0
        for item in payload.get("blindspots", []) or []:
            gaps[str(item)] += 1
    mainline = round(sum(attention) / len(attention)) if attention else 0
    pressure = round(sum(arena) / len(arena)) if arena else 0
    association = round(100 * neural_correct / neural_total) if neural_total else 0
    reconsolidation = round(100 * memory_positive / memory_total) if memory_total else 0
    return [mainline, pressure, association, reconsolidation], gaps


def build_cognitive_report_pdf(
    events: list[dict[str, Any]],
    profile_name: str,
    lang: str = "zh",
    demo: bool = False,
) -> bytes:
    lang = "en" if lang == "en" else "zh"
    copy = COPY[lang]
    styles = _styles()
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=17 * mm,
        bottomMargin=18 * mm,
        title=copy["title"],
        author="MindPile",
    )
    story = [
        Paragraph(copy["title"], styles["title"]),
        Paragraph(copy["subtitle"], styles["subtitle"]),
    ]
    profile_label = copy["guest"] if not profile_name else profile_name
    if demo:
        profile_label += f" · {copy['demo']}"
    modules = {event.get("module") for event in events if event.get("module")}
    info = Table(
        [
            [
                Paragraph(f"<b>{copy['profile']}</b>", styles["body"]),
                Paragraph(_safe(profile_label), styles["body"]),
                Paragraph(f"<b>{copy['generated']}</b>", styles["body"]),
                Paragraph(datetime.now().strftime("%Y-%m-%d %H:%M"), styles["body"]),
            ],
            [
                Paragraph(f"<b>{copy['sessions']}</b>", styles["body"]),
                Paragraph(str(len(events)), styles["body"]),
                Paragraph(f"<b>{copy['modules']}</b>", styles["body"]),
                Paragraph(str(len(modules)), styles["body"]),
            ],
        ],
        colWidths=[28 * mm, 52 * mm, 30 * mm, 59 * mm],
    )
    info.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F0F7FF")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#F0F7FF")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E5EA")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.extend([info, Spacer(1, 8), HRFlowable(width="100%", color=colors.HexColor("#E5E5EA"))])
    values, gaps = _performance(events)
    story.append(Paragraph(copy["radar"], styles["h1"]))
    story.append(_radar(values, copy["dimensions"]))
    metric_rows = [
        ["", copy["dimensions"][0], copy["dimensions"][1], copy["dimensions"][2], copy["dimensions"][3]],
        ["Score", *[str(round(value)) for value in values]],
    ]
    metric_table = Table(metric_rows, colWidths=[32 * mm, 35 * mm, 35 * mm, 35 * mm, 35 * mm])
    metric_table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT),
                ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F5F7")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#E5E5EA")),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(metric_table)

    story.append(Paragraph(copy["blindspots"], styles["h1"]))
    if gaps:
        gap_text = " · ".join(f"{_safe(word)} ({count})" for word, count in gaps.most_common(10))
    else:
        gap_text = copy["none"]
    story.append(Paragraph(gap_text, styles["body"]))

    story.append(Paragraph(copy["activity"], styles["h1"]))
    if not events:
        story.append(Paragraph(copy["empty"], styles["body"]))
    else:
        module_labels = {
            "memory": copy["memory"],
            "arena": copy["arena"],
            "neural": copy["neural"],
            "attention": copy["attention"],
            "profile": copy["profile_mod"],
        }
        rows = [[Paragraph("<b>Time</b>", styles["small"]), Paragraph("<b>Module</b>", styles["small"]), Paragraph("<b>Outcome</b>", styles["small"])]]
        for event in events[:24]:
            payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
            outcome = event.get("summary") or payload.get("summary") or event.get("type", "")
            rows.append(
                [
                    Paragraph(_safe(str(event.get("createdAt", ""))[:16].replace("T", " ")), styles["small"]),
                    Paragraph(_safe(module_labels.get(event.get("module"), event.get("module", ""))), styles["small"]),
                    Paragraph(_safe(outcome), styles["small"]),
                ]
            )
        table = Table(rows, colWidths=[34 * mm, 38 * mm, 98 * mm], repeatRows=1)
        table.setStyle(
            TableStyle(
                [
                    ("FONTNAME", (0, 0), (-1, -1), FONT),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F5F5F7")),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#E5E5EA")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("TOPPADDING", (0, 0), (-1, -1), 5),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(table)

    story.append(Paragraph(copy["advice"], styles["h1"]))
    story.append(Paragraph(copy["tip"], styles["body"]))
    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()
