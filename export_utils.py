# -*- coding: utf-8 -*-
"""生成面试复盘 PDF 与 WPS/Word 可编辑的 DOCX。"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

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


FONT_NAME = "STSong-Light"
pdfmetrics.registerFont(UnicodeCIDFont(FONT_NAME))


def _safe(value: object) -> str:
    return escape(str(value or "")).replace("\n", "<br/>")


def _pdf_styles():
    styles = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "CnTitle",
            parent=styles["Title"],
            fontName=FONT_NAME,
            fontSize=23,
            leading=31,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#172554"),
            spaceAfter=7,
        ),
        "subtitle": ParagraphStyle(
            "CnSubtitle",
            parent=styles["Normal"],
            fontName=FONT_NAME,
            fontSize=10,
            leading=16,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#64748B"),
            spaceAfter=12,
        ),
        "h1": ParagraphStyle(
            "CnH1",
            parent=styles["Heading1"],
            fontName=FONT_NAME,
            fontSize=15,
            leading=22,
            textColor=colors.HexColor("#1D4ED8"),
            spaceBefore=8,
            spaceAfter=7,
        ),
        "h2": ParagraphStyle(
            "CnH2",
            parent=styles["Heading2"],
            fontName=FONT_NAME,
            fontSize=12.5,
            leading=19,
            textColor=colors.HexColor("#172554"),
            spaceBefore=9,
            spaceAfter=5,
        ),
        "body": ParagraphStyle(
            "CnBody",
            parent=styles["BodyText"],
            fontName=FONT_NAME,
            fontSize=9.5,
            leading=16,
            alignment=TA_LEFT,
            textColor=colors.HexColor("#1E293B"),
            spaceAfter=5,
        ),
        "small": ParagraphStyle(
            "CnSmall",
            parent=styles["BodyText"],
            fontName=FONT_NAME,
            fontSize=8.2,
            leading=13,
            textColor=colors.HexColor("#64748B"),
            spaceAfter=3,
        ),
    }


def _footer(canvas, doc):
    canvas.saveState()
    canvas.setFont(FONT_NAME, 7.5)
    canvas.setFillColor(colors.HexColor("#94A3B8"))
    canvas.drawString(18 * mm, 10 * mm, "AI 智能面试陪练 - 复盘报告")
    canvas.drawRightString(192 * mm, 10 * mm, f"第 {doc.page} 页")
    canvas.restoreState()


def build_report_pdf(report: dict) -> bytes:
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=18 * mm,
        title="AI 面试复盘报告",
        author="AI 智能面试陪练",
    )
    styles = _pdf_styles()
    meta = report.get("meta", {})
    stats = report.get("stats", {})
    story = [
        Paragraph("AI 面试复盘报告", styles["title"]),
        Paragraph(
            f"{meta.get('industry', '-')} · {meta.get('job', '-')} · "
            f"{meta.get('mode_label', '逐题练习')}",
            styles["subtitle"],
        ),
    ]

    info_data = [
        [
            Paragraph("<b>练习时间</b>", styles["body"]),
            Paragraph(_safe(meta.get("generated_at", "-")), styles["body"]),
            Paragraph("<b>报告编号</b>", styles["body"]),
            Paragraph(_safe(meta.get("sid", "-")[-10:]), styles["body"]),
        ],
        [
            Paragraph("<b>完成题数</b>", styles["body"]),
            Paragraph(str(stats.get("answered", 0)), styles["body"]),
            Paragraph("<b>平均得分</b>", styles["body"]),
            Paragraph(str(stats.get("avg_score", 0)), styles["body"]),
        ],
        [
            Paragraph("<b>错题数量</b>", styles["body"]),
            Paragraph(str(stats.get("wrong_count", 0)), styles["body"]),
            Paragraph("<b>追问轮数</b>", styles["body"]),
            Paragraph(str(stats.get("follow_count", 0)), styles["body"]),
        ],
    ]
    info = Table(info_data, colWidths=[28 * mm, 55 * mm, 28 * mm, 55 * mm])
    info.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, -1), FONT_NAME),
                ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F8FAFC")),
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EFF6FF")),
                ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#EFF6FF")),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story += [info, Spacer(1, 7), HRFlowable(width="100%", color=colors.HexColor("#DBEAFE"))]

    story.append(Paragraph("整体评价", styles["h1"]))
    story.append(Paragraph(_safe(report.get("overview", "")), styles["body"]))
    weak = report.get("weak_points", [])
    story.append(
        Paragraph(
            "<b>重点复习：</b>" + ("、".join(_safe(item) for item in weak) if weak else "暂无明显薄弱点"),
            styles["body"],
        )
    )
    story.append(
        Paragraph(
            f"<b>提升建议：</b>{_safe(report.get('suggestion', ''))}",
            styles["body"],
        )
    )

    wrong_items = report.get("wrong_items", [])
    story.append(Paragraph(f"错题复盘（{len(wrong_items)} 题）", styles["h1"]))
    if not wrong_items:
        story.append(Paragraph("本场没有低于 60 分的题目。建议继续练习更高难度的追问。", styles["body"]))

    for index, item in enumerate(wrong_items, 1):
        score = item.get("score", 0)
        story.append(
            Paragraph(
                f"{index}. {_safe(item.get('question', ''))}",
                styles["h2"],
            )
        )
        story.append(
            Paragraph(
                f"<b>得分：</b>{score} 分　<b>用时：</b>{item.get('time_cost', 0)} 秒　"
                f"<b>遗漏关键词：</b>{'、'.join(_safe(x) for x in item.get('miss_keywords', [])) or '无'}",
                styles["small"],
            )
        )
        story.append(Paragraph("<b>你的回答</b>", styles["body"]))
        story.append(Paragraph(_safe(item.get("user_answer", "")), styles["body"]))
        story.append(Paragraph("<b>考官点评</b>", styles["body"]))
        story.append(Paragraph(_safe(item.get("comment", "")), styles["body"]))
        story.append(Paragraph("<b>参考要点</b>", styles["body"]))
        story.append(Paragraph(_safe(item.get("ref_answer", "")), styles["body"]))

        follows = item.get("follow_ups", [])
        if follows:
            follow_story = [Paragraph("<b>压力追问记录</b>", styles["body"])]
            for follow_index, follow in enumerate(follows, 1):
                follow_story.append(
                    Paragraph(
                        f"追问 {follow_index}：{_safe(follow.get('question', ''))}",
                        styles["small"],
                    )
                )
                follow_story.append(
                    Paragraph(
                        f"你的回答：{_safe(follow.get('user_answer', ''))}",
                        styles["body"],
                    )
                )
                follow_story.append(
                    Paragraph(
                        f"点评：{_safe(follow.get('comment', ''))}（{follow.get('score', 0)} 分）",
                        styles["small"],
                    )
                )
            story.append(KeepTogether(follow_story))
        story.append(Spacer(1, 4))
        story.append(HRFlowable(width="100%", color=colors.HexColor("#EEF2F7")))

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()


def _xml_text(value: object) -> str:
    return escape(str(value or ""))


def _run(text: object, *, bold: bool = False, color: str | None = None, size: int | None = None) -> str:
    props = []
    if bold:
        props.append("<w:b/>")
    if color:
        props.append(f'<w:color w:val="{color}"/>')
    if size:
        props.append(f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>')
    rpr = f"<w:rPr>{''.join(props)}</w:rPr>" if props else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{_xml_text(text)}</w:t></w:r>'


def _paragraph(
    text: object = "",
    *,
    style: str | None = None,
    bold_prefix: str | None = None,
    color: str | None = None,
    page_break_before: bool = False,
) -> str:
    ppr_parts = []
    if style:
        ppr_parts.append(f'<w:pStyle w:val="{style}"/>')
    if page_break_before:
        ppr_parts.append("<w:pageBreakBefore/>")
    ppr = f"<w:pPr>{''.join(ppr_parts)}</w:pPr>" if ppr_parts else ""
    runs = []
    if bold_prefix:
        runs.append(_run(bold_prefix, bold=True, color="1D4ED8"))
    runs.append(_run(text, color=color))
    return f"<w:p>{ppr}{''.join(runs)}</w:p>"


def _cell(text: object, *, bold: bool = False, shade: str | None = None, width: int = 2400) -> str:
    shading = f'<w:shd w:val="clear" w:fill="{shade}"/>' if shade else ""
    return (
        f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{shading}'
        '<w:tcMar><w:top w:w="100" w:type="dxa"/><w:left w:w="120" w:type="dxa"/>'
        '<w:bottom w:w="100" w:type="dxa"/><w:right w:w="120" w:type="dxa"/></w:tcMar>'
        f'</w:tcPr><w:p><w:r><w:rPr>{"<w:b/>" if bold else ""}</w:rPr>'
        f'<w:t xml:space="preserve">{_xml_text(text)}</w:t></w:r></w:p></w:tc>'
    )


def build_report_docx(report: dict) -> bytes:
    meta = report.get("meta", {})
    stats = report.get("stats", {})
    wrong_items = report.get("wrong_items", [])
    body: list[str] = []
    body.append(_paragraph("AI 面试复盘报告", style="Title"))
    body.append(
        _paragraph(
            f"{meta.get('industry', '-')} · {meta.get('job', '-')} · {meta.get('mode_label', '逐题练习')}",
            style="Subtitle",
        )
    )

    table_rows = [
        "<w:tr>"
        + _cell("练习时间", bold=True, shade="EFF6FF")
        + _cell(meta.get("generated_at", "-"))
        + _cell("平均得分", bold=True, shade="EFF6FF")
        + _cell(stats.get("avg_score", 0))
        + "</w:tr>",
        "<w:tr>"
        + _cell("完成题数", bold=True, shade="EFF6FF")
        + _cell(stats.get("answered", 0))
        + _cell("错题数量", bold=True, shade="EFF6FF")
        + _cell(stats.get("wrong_count", 0))
        + "</w:tr>",
        "<w:tr>"
        + _cell("追问轮数", bold=True, shade="EFF6FF")
        + _cell(stats.get("follow_count", 0))
        + _cell("报告编号", bold=True, shade="EFF6FF")
        + _cell(meta.get("sid", "-")[-10:])
        + "</w:tr>",
    ]
    body.append(
        '<w:tbl><w:tblPr><w:tblW w:w="0" w:type="auto"/><w:tblBorders>'
        '<w:top w:val="single" w:sz="4" w:color="E2E8F0"/>'
        '<w:left w:val="single" w:sz="4" w:color="E2E8F0"/>'
        '<w:bottom w:val="single" w:sz="4" w:color="E2E8F0"/>'
        '<w:right w:val="single" w:sz="4" w:color="E2E8F0"/>'
        '<w:insideH w:val="single" w:sz="4" w:color="E2E8F0"/>'
        '<w:insideV w:val="single" w:sz="4" w:color="E2E8F0"/>'
        '</w:tblBorders></w:tblPr><w:tblGrid><w:gridCol w:w="2400"/><w:gridCol w:w="2400"/>'
        '<w:gridCol w:w="2400"/><w:gridCol w:w="2400"/></w:tblGrid>'
        + "".join(table_rows)
        + "</w:tbl>"
    )
    body.append(_paragraph(""))
    body.append(_paragraph("整体评价", style="Heading1"))
    body.append(_paragraph(report.get("overview", "")))
    weak = "、".join(report.get("weak_points", [])) or "暂无明显薄弱点"
    body.append(_paragraph(weak, bold_prefix="重点复习："))
    body.append(_paragraph(report.get("suggestion", ""), bold_prefix="提升建议："))
    body.append(_paragraph(""))
    body.append(_paragraph(f"错题复盘（{len(wrong_items)} 题）", style="Heading1"))
    if not wrong_items:
        body.append(_paragraph("本场没有低于 60 分的题目。建议继续练习更高难度的追问。"))

    for index, item in enumerate(wrong_items, 1):
        body.append(_paragraph(f"{index}. {item.get('question', '')}", style="Heading2"))
        body.append(
            _paragraph(
                f"得分：{item.get('score', 0)} 分　用时：{item.get('time_cost', 0)} 秒　"
                f"遗漏关键词：{'、'.join(item.get('miss_keywords', [])) or '无'}",
                color="64748B",
            )
        )
        body.append(_paragraph(item.get("user_answer", ""), bold_prefix="你的回答："))
        body.append(_paragraph(item.get("comment", ""), bold_prefix="考官点评："))
        body.append(_paragraph(item.get("ref_answer", ""), bold_prefix="参考要点："))
        follows = item.get("follow_ups", [])
        if follows:
            body.append(_paragraph("压力追问记录", style="Heading3"))
            for follow_index, follow in enumerate(follows, 1):
                body.append(
                    _paragraph(
                        follow.get("question", ""),
                        bold_prefix=f"追问 {follow_index}：",
                    )
                )
                body.append(_paragraph(follow.get("user_answer", ""), bold_prefix="你的回答："))
                body.append(
                    _paragraph(
                        follow.get("comment", ""),
                        bold_prefix=f"点评（{follow.get('score', 0)} 分）：",
                    )
                )
        body.append(_paragraph("____________________________________________________________", color="CBD5E1"))

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:body>"
        + "".join(body)
        + '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
        '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" '
        'w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>'
        "</w:body></w:document>"
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        "<w:docDefaults><w:rPrDefault><w:rPr>"
        '<w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:eastAsia="Microsoft YaHei"/>'
        '<w:sz w:val="21"/><w:szCs w:val="21"/><w:lang w:val="zh-CN" w:eastAsia="zh-CN"/>'
        "</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>"
        '<w:spacing w:after="120" w:line="330" w:lineRule="auto"/>'
        "</w:pPr></w:pPrDefault></w:docDefaults>"
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="Title"><w:name w:val="Title"/>'
        '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:jc w:val="center"/><w:spacing w:before="240" w:after="160"/></w:pPr>'
        '<w:rPr><w:rFonts w:eastAsia="Microsoft YaHei"/><w:b/><w:color w:val="172554"/>'
        '<w:sz w:val="44"/><w:szCs w:val="44"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Subtitle"><w:name w:val="Subtitle"/>'
        '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:jc w:val="center"/><w:spacing w:after="240"/></w:pPr>'
        '<w:rPr><w:color w:val="64748B"/><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
        '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="320" w:after="160"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="1D4ED8"/><w:sz w:val="30"/><w:szCs w:val="30"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/>'
        '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="240" w:after="100"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="172554"/><w:sz w:val="25"/><w:szCs w:val="25"/></w:rPr></w:style>'
        '<w:style w:type="paragraph" w:styleId="Heading3"><w:name w:val="heading 3"/>'
        '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>'
        '<w:pPr><w:keepNext/><w:spacing w:before="180" w:after="80"/></w:pPr>'
        '<w:rPr><w:b/><w:color w:val="334155"/><w:sz w:val="22"/><w:szCs w:val="22"/></w:rPr></w:style>'
        "</w:styles>"
    )

    now = datetime.now().astimezone().isoformat(timespec="seconds")
    core_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<dc:title>AI 面试复盘报告</dc:title><dc:creator>AI 智能面试陪练</dc:creator>"
        "<cp:lastModifiedBy>AI 智能面试陪练</cp:lastModifiedBy>"
        f'<dcterms:created xsi:type="dcterms:W3CDTF">{now}</dcterms:created>'
        f'<dcterms:modified xsi:type="dcterms:W3CDTF">{now}</dcterms:modified>'
        "</cp:coreProperties>"
    )

    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        '<Override PartName="/word/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
        '<Override PartName="/docProps/core.xml" '
        'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
        'Target="docProps/core.xml"/>'
        "</Relationships>"
    )
    document_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
        "</Relationships>"
    )

    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("word/document.xml", document_xml)
        archive.writestr("word/styles.xml", styles_xml)
        archive.writestr("word/_rels/document.xml.rels", document_rels)
        archive.writestr("docProps/core.xml", core_xml)
    return buffer.getvalue()
