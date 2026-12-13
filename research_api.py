"""Evidence-grounded research assistant for MindPile."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import app_db
import memory_assistant
import research_memory

from fastapi import APIRouter, Body, Request, Response
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
try:
    from pypdf import PdfReader
except ImportError:  # PDF import remains optional until the dependency is installed.
    PdfReader = None
try:
    from docx import Document
    from docx.enum.style import WD_STYLE_TYPE
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
    from docx.enum.text import (
        WD_ALIGN_PARAGRAPH,
        WD_TAB_ALIGNMENT,
        WD_TAB_LEADER,
    )
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Inches, Pt, RGBColor
except ImportError:  # Word export remains optional until the dependency is installed.
    Document = None


router = APIRouter(prefix="/api")
PDF_FONT = "STSong-Light"
pdfmetrics.registerFont(UnicodeCIDFont(PDF_FONT))
BASE_DIR = Path(__file__).resolve().parent
RESEARCH_ROOT = Path(
    os.environ.get(
        "COGNITIVE_RESEARCH_DIR",
        str(BASE_DIR.parents[1] / "temp" / "cognitive-studio" / "research"),
    )
).resolve()
RESEARCH_ROOT.mkdir(parents=True, exist_ok=True)
MAX_SOURCE_BYTES = 12 * 1024 * 1024
MAX_SOURCES = 40
SESSION_COOKIE = "cognitive_studio_session"


def _lang(value: str) -> str:
    return "en" if str(value).lower().startswith("en") else "zh"


def _owner_id(request: Request | None = None) -> int:
    if request is None:
        return 0
    user = app_db.resolve_session(request.cookies.get(SESSION_COOKIE, ""))
    return int(user["id"]) if user else 0


def _project_path(project_id: str, owner_id: int = 0) -> Path:
    if not re.fullmatch(r"[a-f0-9]{24}", project_id):
        raise ValueError("Invalid research project id")
    owner_dir = RESEARCH_ROOT / f"user-{owner_id or 'guest'}"
    owner_dir.mkdir(parents=True, exist_ok=True)
    return owner_dir / f"{project_id}.json"


def _load_project(project_id: str, owner_id: int = 0) -> dict[str, Any]:
    path = _project_path(project_id, owner_id)
    if not path.is_file():
        raise KeyError("Research project not found")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_project(project: dict[str, Any], owner_id: int = 0) -> None:
    project["owner_id"] = owner_id
    project["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    _project_path(project["id"], owner_id).write_text(
        json.dumps(project, ensure_ascii=False),
        encoding="utf-8",
    )


def _latest_project(owner_id: int = 0) -> dict[str, Any] | None:
    owner_dir = RESEARCH_ROOT / f"user-{owner_id or 'guest'}"
    owner_dir.mkdir(parents=True, exist_ok=True)
    files = sorted(
        owner_dir.glob("*.json"),
        key=lambda path: path.stat().st_mtime,
        reverse=True,
    )
    if not files:
        return None
    return json.loads(files[0].read_text(encoding="utf-8"))


def _ensure_all_research_memories(owner_id: int) -> None:
    if not owner_id:
        return
    owner_dir = RESEARCH_ROOT / f"user-{owner_id}"
    owner_dir.mkdir(parents=True, exist_ok=True)
    for path in owner_dir.glob("*.json"):
        try:
            project = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if research_memory.ensure_source_memories(owner_id, project):
            _save_project(project, owner_id)


def _pdf_text(payload: bytes) -> str:
    if PdfReader is None:
        raise RuntimeError("PDF extraction is unavailable")
    reader = PdfReader(io.BytesIO(payload))
    pages = []
    for page in reader.pages[:80]:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            continue
    return "\n".join(pages).strip()


def _plain_text(payload: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return payload.decode(encoding).strip()
        except UnicodeDecodeError:
            continue
    return payload.decode("utf-8", errors="ignore").strip()


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？.!?])\s*|\n+", text)
    return [part.strip() for part in parts if len(part.strip()) >= 12]


def _detect_method(text: str, lang: str) -> str:
    checks = [
        (r"随机对照|randomi[sz]ed|\bRCT\b", "随机对照试验", "Randomized trial"),
        (r"元分析|荟萃分析|meta[- ]analysis", "元分析", "Meta-analysis"),
        (r"系统综述|systematic review", "系统综述", "Systematic review"),
        (r"访谈|质性|interview|qualitative", "质性研究", "Qualitative study"),
        (r"案例|case study", "案例研究", "Case study"),
        (r"问卷|调查|survey", "调查研究", "Survey"),
        (r"纵向|追踪|longitudinal", "纵向研究", "Longitudinal study"),
        (r"实验|experiment", "实验研究", "Experiment"),
        (r"模拟|仿真|simulation", "模拟研究", "Simulation"),
        (r"观察|observational", "观察研究", "Observational study"),
    ]
    for pattern, zh, en in checks:
        if re.search(pattern, text, re.I):
            return zh if lang == "zh" else en
    return "实证研究" if lang == "zh" else "Empirical study"


def _extract_sample(text: str) -> tuple[int | None, str]:
    patterns = [
        r"(?:\bN\s*=\s*|\bn\s*=\s*|样本(?:量|数)?\s*[为是:：]?\s*)(\d{1,6})",
        r"(\d{1,6})\s*(?:名|位|份|个)?(?:参与者|被试|样本|respondents|participants)",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            value = int(match.group(1))
            return value, str(value)
    return None, "未报告" if re.search(r"[\u4e00-\u9fff]", text) else "Not reported"


def _extract_sentences(text: str, patterns: list[str], limit: int = 2) -> list[str]:
    found = []
    for sentence in _sentences(text):
        if any(re.search(pattern, sentence, re.I) for pattern in patterns):
            cleaned = re.sub(
                r"^(?:摘要|abstract|结果|results?|发现|findings?)\s*[:：]\s*",
                "",
                sentence,
                flags=re.I,
            )
            found.append(cleaned[:220])
        if len(found) >= limit:
            break
    return found


def _local_source(
    text: str,
    title: str,
    authors: str,
    year: str,
    venue: str,
    doi: str,
    source_name: str,
    lang: str,
) -> dict[str, Any]:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    normalized_text = re.sub(r"[ \t]+", " ", text).strip()
    sentences = _sentences(normalized_text)
    heading = re.sub(
        r"^(?:标题|题目|title)\s*[:：]\s*",
        "",
        title.strip() or (lines[0][:180] if lines else source_name),
        flags=re.I,
    ).strip()
    detected_year = re.sub(r"^(?:年份|year)\s*[:：]\s*", "", year.strip(), flags=re.I) or next(
        (match.group(0) for match in re.finditer(r"\b(?:19|20)\d{2}\b", text[:1200])),
        "",
    )
    detected_doi = doi.strip() or next(
        (match.group(0).rstrip(".,;") for match in re.finditer(r"\b10\.\d{4,9}/[-._;()/:A-Za-z0-9]+\b", text)),
        "",
    )
    detected_authors = re.sub(r"^(?:作者|authors?)\s*[:：]\s*", "", authors.strip(), flags=re.I)
    if not detected_authors:
        author_match = re.search(r"(?:作者|authors?)[:：]\s*([^\n]{2,160})", text, re.I)
        detected_authors = author_match.group(1).strip() if author_match else ""
    sample_value, sample_text = _extract_sample(text)
    findings = _extract_sentences(
        text,
        [
            r"结果表明|研究发现|结果显示|本文发现|实验表明|实验结果显示|分析发现",
            r"\bresults?\b.{0,40}\b(show|showed|indicate|indicated|suggest|suggested|reveal|revealed)\b",
            r"\b(we|our)\b.{0,30}\b(find|found|show|showed|observe|observed|demonstrate|demonstrated)\b",
            r"\b(findings?|evidence)\b.{0,40}\b(show|suggest|indicate|support)\b",
            r"\b(outperform|improve|improved|reduce|reduced|increase|increased)\b",
        ],
        4,
    )
    limitations = _extract_sentences(
        text,
        [
            r"局限|不足|未来研究|仍需|有待|限制",
            r"\blimitation|\blimited\b|\bfuture research\b|\bcaution\b|\bweakness\b|\bconstraint\b",
        ],
        3,
    )
    research_questions = [
        sentence[:240]
        for sentence in sentences
        if "?" in sentence or "？" in sentence or re.search(r"研究问题|本文关注|aims? to|research question", sentence, re.I)
    ][:2]
    theoretical = [
        sentence[:240]
        for sentence in sentences
        if re.search(r"理论|框架|模型|机制|theory|framework|model|mechanism", sentence, re.I)
    ][:2]
    contributions = _extract_sentences(
        text,
        [r"贡献|创新|提出|拓展|contribution|contribute|novel|advance"],
        3,
    )
    future_directions = _extract_sentences(
        text,
        [r"未来|后续|进一步|建议|future|further|next step|should"],
        3,
    )
    explicit_keywords = re.search(r"(?:关键词|关键字|keywords?)\s*[:：]\s*([^\n]+)", text, re.I)
    stop = {
        "研究", "方法", "结果", "本文", "通过", "以及", "进行", "一个", "this", "that", "with",
        "from", "study", "research", "results", "method", "using", "were", "have", "their",
    }
    tokens = re.findall(r"[A-Za-z][A-Za-z-]{3,}|[\u4e00-\u9fff]{2,8}", " ".join([heading, *findings]))
    keywords = [
        word
        for word, _ in Counter(
            word.lower() if word.isascii() else word
            for word in tokens
            if word.lower() not in stop and word not in stop
        ).most_common(8)
    ][:6]
    if explicit_keywords:
        keywords = [
            item.strip()
            for item in re.split(r"[,，、;；|]", explicit_keywords.group(1))
            if item.strip()
        ][:8]
    if lang == "en":
        findings = findings or ["No result statement was detected in the supplied text."]
        limitations = limitations or ["Limitations were not reported in the supplied text."]
    else:
        findings = findings or ["输入文本中未识别到明确的结果陈述。"]
        limitations = limitations or ["输入文本中未报告研究局限。"]
    return {
        "title": heading,
        "authors": detected_authors,
        "year": detected_year,
        "venue": venue.strip(),
        "doi": detected_doi,
        "url": f"https://doi.org/{detected_doi}" if detected_doi else "",
        "method": _detect_method(text, lang),
        "sample": sample_value,
        "sample_text": sample_text,
        "findings": findings,
        "research_question": research_questions[0] if research_questions else "",
        "context": "",
        "theory": "；".join(theoretical),
        "contributions": contributions,
        "limitations": limitations,
        "future_directions": future_directions,
        "keywords": keywords,
        "abstract": text[:5000],
        "grounding": "local",
    }


def _extract_source(payload: dict[str, Any], text: str) -> dict[str, Any]:
    lang = _lang(str(payload.get("lang", "zh")))
    fallback = _local_source(
        text=text,
        title=str(payload.get("title", "")),
        authors=str(payload.get("authors", "")),
        year=str(payload.get("year", "")),
        venue=str(payload.get("venue", "")),
        doi=str(payload.get("doi", "")),
        source_name=str(payload.get("filename", "")),
        lang=lang,
    )
    try:
        from ai_client import call_llm, extract_json

        prompt = f"""
You extract evidence from a research source. Return strict JSON only.
Language: {"Chinese" if lang == "zh" else "English"}.
Use only the supplied text. Do not invent missing metadata.
Return:
{{"title":"","authors":"","year":"","venue":"","doi":"",
"research_question":"","method":"","sample":null,"sample_text":"",
"theory":"","findings":["1-4 concise evidence-based findings"],
"contributions":["0-3 specific contributions"],
"limitations":["0-3 limitations stated or directly supported by the text"],
"future_directions":["0-3 improvements suggested by the source"],
"keywords":["3-6 concepts"]}}
Source text:
{text[:30000]}
""".strip()
        data = extract_json(call_llm(prompt, timeout=45, json_mode=True, max_tokens=2200))
        for key in (
            "title",
            "authors",
            "year",
            "venue",
            "doi",
            "research_question",
            "method",
            "sample_text",
            "theory",
        ):
            if str(data.get(key, "")).strip():
                fallback[key] = str(data[key]).strip()
        if isinstance(data.get("sample"), (int, float)):
            fallback["sample"] = int(data["sample"])
        for key in (
            "findings",
            "contributions",
            "limitations",
            "future_directions",
            "keywords",
        ):
            values = data.get(key)
            if isinstance(values, list):
                cleaned = [str(item).strip() for item in values if str(item).strip()]
                if cleaned:
                    fallback[key] = cleaned[:6]
        if fallback["doi"]:
            fallback["url"] = f"https://doi.org/{fallback['doi']}"
        fallback["grounding"] = "ai"
    except Exception as exc:
        fallback["extraction_error"] = str(exc)[:300]
    if len(str(fallback.get("method", ""))) > 70:
        fallback["method_detail"] = str(fallback["method"]).strip()
        fallback["method"] = _detect_method(text, lang)
    fallback["title"] = re.sub(r"^(?:标题|题目|title)\s*[:：]\s*", "", fallback["title"], flags=re.I).strip()
    fallback["authors"] = re.sub(
        r"^(?:作者|authors?)\s*[:：]\s*", "", fallback["authors"], flags=re.I
    ).strip()
    fallback["year"] = re.sub(r"^(?:年份|year)\s*[:：]\s*", "", fallback["year"], flags=re.I).strip()
    for key, label in (
        ("findings", r"^(?:摘要|abstract|结果|results?|发现|findings?)\s*[:：]\s*"),
        ("limitations", r"^(?:局限|限制|limitations?| weaknesses?)\s*[:：]\s*"),
    ):
        fallback[key] = [
            re.sub(label, "", str(item), flags=re.I).strip()[:260]
            for item in fallback.get(key, [])
            if str(item).strip()
        ]
    for key in ("contributions", "future_directions", "keywords"):
        fallback[key] = [
            str(item).strip()[:260]
            for item in fallback.get(key, [])
            if str(item).strip()
        ][:8]
    return fallback


def _citation_label(source: dict[str, Any], index: int) -> str:
    author = (source.get("authors") or "").split(",")[0].strip()
    year = source.get("year") or "n.d."
    return f"[{index + 1}] {author + ' · ' if author else ''}{year}"


def _gap_candidates(sources: list[dict[str, Any]], lang: str) -> list[dict[str, Any]]:
    if not sources:
        return []
    ids = [source["id"] for source in sources]
    methods = Counter(str(source.get("method", "")) for source in sources)
    top_method, count = methods.most_common(1)[0]
    gaps = []
    if len(sources) < 4:
        gaps.append(
            {
                "type": "coverage",
                "title": "证据覆盖仍有限" if lang == "zh" else "Limited evidence base",
                "question": "新增独立样本或不同场景后，结论是否保持稳定？" if lang == "zh" else "Do the conclusions remain stable with an independent sample or setting?",
                "hypothesis": "核心效应在独立样本和不同任务场景中保持方向一致。" if lang == "zh" else "The core effect remains directionally consistent across an independent sample and task setting.",
                "source_ids": ids,
                "evidence_count": len(sources),
                "next_step": "补充至少一项独立研究" if lang == "zh" else "Add at least one independent study",
            }
        )
    if count / len(sources) >= 0.7:
        gaps.append(
            {
                "type": "method",
                "title": "方法结构较单一" if lang == "zh" else "Narrow method profile",
                "question": "换用实验、纵向或质性方法后，结果与机制是否一致？" if lang == "zh" else "Do experimental, longitudinal, or qualitative designs support the same result and mechanism?",
                "hypothesis": "不同研究设计将支持同一结果，并补足其作用机制。" if lang == "zh" else "Different designs support the same result and clarify its mechanism.",
                "source_ids": ids,
                "evidence_count": count,
                "next_step": f"补充非{top_method}证据" if lang == "zh" else f"Add evidence beyond {top_method}",
            }
        )
    sample_values = [int(source["sample"]) for source in sources if isinstance(source.get("sample"), int)]
    small = [source["id"] for source in sources if isinstance(source.get("sample"), int) and source["sample"] < 30]
    if small or len(sample_values) < len(sources):
        gaps.append(
            {
                "type": "sample",
                "title": "样本证据不足" if lang == "zh" else "Sample evidence is incomplete",
                "question": "扩大样本并报告效应量后，结果是否具有实际意义？" if lang == "zh" else "After increasing the sample and reporting effect sizes, are the results practically meaningful?",
                "hypothesis": "扩大样本并报告效应量后，训练效果仍达到实际意义阈值。" if lang == "zh" else "After increasing the sample and reporting effect sizes, the training effect remains practically meaningful.",
                "source_ids": small or ids,
                "evidence_count": len(small),
                "next_step": "补报样本量与效应量" if lang == "zh" else "Report sample sizes and effect sizes",
            }
        )
    longitudinal = [
        source["id"]
        for source in sources
        if re.search(r"纵向|追踪|longitudinal", " ".join(source.get("findings", []) + source.get("limitations", [])), re.I)
    ]
    if not longitudinal:
        gaps.append(
            {
                "type": "longitudinal",
                "title": "缺少时间维度" if lang == "zh" else "No longitudinal evidence",
                "question": "观察更长时间后，效应是持续、衰减还是反向变化？" if lang == "zh" else "Does the effect persist, decay, or reverse over a longer period?",
                "hypothesis": "训练效果在更长随访期内保持正向，但可能随时间衰减。" if lang == "zh" else "The training effect remains positive over a longer follow-up and may decay with time.",
                "source_ids": ids,
                "evidence_count": len(sources),
                "next_step": "设计纵向随访" if lang == "zh" else "Design a longitudinal follow-up",
            }
        )
    return gaps[:4]


def _local_synthesis(
    project: dict[str, Any],
    sources: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    lang: str,
) -> dict[str, Any]:
    keywords = Counter(
        keyword
        for source in sources
        for keyword in source.get("keywords", [])
        if keyword
    )
    shared = [keyword for keyword, count in keywords.most_common(6) if count >= 2][:4]
    methods = Counter(str(source.get("method", "")) for source in sources)
    method_text = "、".join(f"{name} {count} 篇" for name, count in methods.most_common(4))
    if lang == "zh":
        summary = (
            f"当前纳入 {len(sources)} 项来源"
            + (f"，共同关注{'、'.join(shared)}" if shared else "")
            + (f"；方法分布为{method_text}" if method_text else "")
            + "。以下结论仅基于已录入证据。"
        )
        hypothesis_prefix = "可检验假设"
    else:
        summary = (
            f"The project includes {len(sources)} sources"
            + (f" converging on {', '.join(shared)}" if shared else "")
            + (f"; methods: {method_text}" if method_text else "")
            + ". Claims are limited to the supplied evidence."
        )
        hypothesis_prefix = "Testable hypothesis"
    return {
        "summary": summary,
        "shared_concepts": shared,
        "tensions": [
            {
                "label": gap["title"],
                "text": gap["question"],
                "source_ids": gap["source_ids"],
            }
            for gap in gaps[:3]
        ],
        "hypotheses": [
            {
                "label": f"{hypothesis_prefix} {index + 1}",
                "text": gap.get("hypothesis") or gap["question"],
                "source_ids": gap["source_ids"],
            }
            for index, gap in enumerate(gaps[:3])
        ],
        "grounding": "local",
    }


def _enhance_synthesis(
    project: dict[str, Any],
    local: dict[str, Any],
    gaps: list[dict[str, Any]],
    lang: str,
) -> dict[str, Any]:
    sources = project.get("sources", [])
    if not sources:
        return local
    try:
        from ai_client import call_llm, extract_json

        evidence = [
            {
                "id": source["id"],
                "title": source.get("title", ""),
                "method": source.get("method", ""),
                "sample": source.get("sample_text", ""),
                "findings": source.get("findings", []),
                "limitations": source.get("limitations", []),
            }
            for source in sources
        ]
        prompt = f"""
You are an evidence-grounded research assistant. Return strict JSON only.
Language: {"Chinese" if lang == "zh" else "English"}.
Question: {project.get("question", "")}
Sources: {json.dumps(evidence, ensure_ascii=False)}
Candidate gaps: {json.dumps(gaps, ensure_ascii=False)}
Rules:
- Use only the supplied sources. Do not add facts.
- Every tension and hypothesis must include 1-3 exact source IDs from the input.
- Distinguish evidence from a proposed hypothesis.
Return:
{{"summary":"2-3 sentence synthesis",
"tensions":[{{"label":"short title","text":"evidence tension","source_ids":["id"]}}],
"hypotheses":[{{"label":"short title","text":"testable hypothesis","source_ids":["id"]}}]}}
""".strip()
        data = extract_json(call_llm(prompt, timeout=30, json_mode=True, max_tokens=2200))
        valid_ids = {source["id"] for source in sources}
        summary = str(data.get("summary", "")).strip()
        tensions = []
        hypotheses = []
        for key, target in (("tensions", tensions), ("hypotheses", hypotheses)):
            for item in data.get(key, []) if isinstance(data.get(key), list) else []:
                if not isinstance(item, dict):
                    continue
                refs = [
                    str(source_id)
                    for source_id in item.get("source_ids", [])
                    if str(source_id) in valid_ids
                ]
                text = str(item.get("text", "")).strip()
                if refs and text:
                    target.append(
                        {
                            "label": str(
                                item.get("label")
                                or (local["shared_concepts"][0] if local["shared_concepts"] else "Finding")
                            ),
                            "text": text,
                            "source_ids": refs,
                        }
                    )
        if summary:
            return {
                **local,
                "summary": summary,
                "tensions": tensions[:3] or local["tensions"],
                "hypotheses": hypotheses[:3] or local["hypotheses"],
                "grounding": "ai",
            }
    except Exception:
        pass
    return local


def _normalize_references(raw_refs: Any, sources: list[dict[str, Any]]) -> list[str]:
    if isinstance(raw_refs, (str, int)):
        raw_refs = [raw_refs]
    if not isinstance(raw_refs, list):
        return []
    by_id = {str(source.get("id")) for source in sources}
    resolved = []
    for raw in raw_refs:
        value = str(raw).strip().strip("[]")
        if value in by_id:
            resolved.append(value)
        elif value.isdigit() and 1 <= int(value) <= len(sources):
            resolved.append(str(sources[int(value) - 1].get("id")))
    return list(dict.fromkeys(resolved))


def _claim_items(value: Any, sources: list[dict[str, Any]], text_keys: tuple[str, ...]) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    result = []
    for item in value:
        if isinstance(item, str):
            text = item.strip()
            refs = []
        elif isinstance(item, dict):
            text = next(
                (str(item.get(key, "")).strip() for key in text_keys if str(item.get(key, "")).strip()),
                "",
            )
            refs = _normalize_references(
                item.get("source_ids") or item.get("citations") or [],
                sources,
            )
        else:
            continue
        if text:
            result.append({"text": text[:1200], "source_ids": refs})
    return result


def _reference_rows(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for index, source in enumerate(sources):
        rows.append(
            {
                "index": index + 1,
                "id": source.get("id", ""),
                "authors": source.get("authors") or "作者未提供",
                "year": source.get("year") or "n.d.",
                "title": source.get("title") or "题名未提供",
                "venue": source.get("venue") or "",
                "doi": source.get("doi") or "",
                "url": source.get("url") or "",
            }
        )
    return rows


def _local_formal_review(
    project: dict[str, Any],
    sources: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    lang: str,
) -> dict[str, Any]:
    keywords = Counter(
        keyword for source in sources for keyword in source.get("keywords", []) if keyword
    )
    shared = [word for word, count in keywords.most_common(8) if count >= 2][:6]
    methods = Counter(str(source.get("method", "实证研究")) for source in sources)
    status = []
    for method, _ in methods.most_common():
        grouped = [source for source in sources if str(source.get("method", "实证研究")) == method]
        findings = [
            item
            for source in grouped
            for item in source.get("findings", [])[:1]
            if item
        ]
        status.append(
            {
                "theme": f"{method}证据" if lang == "zh" else f"{method} evidence",
                "summary": "；".join(findings[:4]) or ("未提取到明确结果。" if lang == "zh" else "No explicit result was extracted."),
                "methods": [method],
                "source_ids": [source["id"] for source in grouped],
            }
        )
    question = project.get("question") or (
        sources[0].get("research_question", "") if sources else ""
    )
    all_ids = [source["id"] for source in sources]
    contributions = [
        {
            "text": (source.get("contributions") or source.get("findings") or ["未报告明确贡献。" if lang == "zh" else "No explicit contribution reported."])[0],
            "source_ids": [source["id"]],
        }
        for source in sources
    ]
    limitations = [
        {
            "text": (source.get("limitations") or ["未报告研究局限。" if lang == "zh" else "No limitation reported."])[0],
            "source_ids": [source["id"]],
        }
        for source in sources
    ]
    directions = [
        {
            "problem": gap["title"],
            "direction": gap["question"],
            "solution": gap["next_step"],
            "source_ids": gap["source_ids"],
        }
        for gap in gaps
    ]
    if lang == "zh":
        summary = (
            f"本文基于 {len(sources)} 项来源，围绕“{question or '研究问题'}”比较现有研究的方法、发现与局限。"
            "现有证据能够支持初步判断，但不同设计与样本条件仍限制结论的稳定性。"
        )
        background = [
            {
                "text": f"现有文献主要围绕{'、'.join(shared) if shared else '相关主题'}展开，研究设计包括{'、'.join(methods)}。",
                "source_ids": all_ids,
            }
        ]
        conclusion = [
            {
                "text": "综合现有证据，研究结论需要在方法、样本与任务情境的边界内理解。未来研究应优先弥补已识别缺口，并通过独立数据验证假设。",
                "source_ids": all_ids,
            }
        ]
        theoretical_rationale = [
            {
                "text": "从理论上看，需要比较不同研究对核心概念、作用机制和边界条件的解释，并检验其一致性。",
                "source_ids": all_ids,
            }
        ]
        practical_rationale = [
            {
                "text": "从实践上看，需要把研究发现转化为可验证的设计、评估或干预方案，并识别实施风险。",
                "source_ids": all_ids,
            }
        ]
    else:
        summary = (
            f"Based on {len(sources)} sources, this review compares methods, findings, and limitations around "
            f"“{question or 'the research question'}”."
        )
        background = [
            {
                "text": f"The literature focuses on {', '.join(shared) if shared else 'related themes'} and uses {', '.join(methods)}.",
                "source_ids": all_ids,
            }
        ]
        conclusion = [
            {
                "text": "The evidence supports conditional conclusions. Future work should address the identified gaps and test the hypotheses on independent data.",
                "source_ids": all_ids,
            }
        ]
        theoretical_rationale = [
            {
                "text": "Theoretically, the review compares how the sources define the central construct, explain its mechanism, and specify boundary conditions.",
                "source_ids": all_ids,
            }
        ]
        practical_rationale = [
            {
                "text": "Practically, the review translates the evidence into testable design, evaluation, or intervention decisions and identifies implementation risks.",
                "source_ids": all_ids,
            }
        ]
    return {
        "title": f"{project.get('title') or '研究'}综述" if lang == "zh" else f"Review of {project.get('title') or 'Research'}",
        "abstract": summary,
        "keywords": shared,
        "introduction": {
            "background": background,
            "research_question": question,
            "theoretical_rationale": theoretical_rationale,
            "practical_rationale": practical_rationale,
        },
        "status": status,
        "contributions": contributions,
        "limitations": limitations,
        "directions": directions,
        "conclusion": conclusion,
        "hypotheses": [
            {"text": gap.get("hypothesis") or gap["question"], "source_ids": gap["source_ids"]}
            for gap in gaps
        ],
        "references": _reference_rows(sources),
        "grounding": "local",
    }


def _formal_review(
    project: dict[str, Any],
    sources: list[dict[str, Any]],
    gaps: list[dict[str, Any]],
    lang: str,
) -> tuple[dict[str, Any], str, str]:
    fallback = _local_formal_review(project, sources, gaps, lang)
    if not sources:
        return fallback, "local", "No sources"
    try:
        from ai_client import call_llm, extract_json

        evidence = []
        for index, source in enumerate(sources):
            evidence.append(
                {
                    "source_id": source["id"],
                    "citation": f"[{index + 1}]",
                    "title": source.get("title", ""),
                    "authors": source.get("authors", ""),
                    "year": source.get("year", ""),
                    "venue": source.get("venue", ""),
                    "doi": source.get("doi", ""),
                    "research_question": source.get("research_question", ""),
                    "method": source.get("method", ""),
                    "sample": source.get("sample_text", ""),
                    "theory": source.get("theory", ""),
                    "findings": source.get("findings", []),
                    "contributions": source.get("contributions", []),
                    "limitations": source.get("limitations", []),
                    "future_directions": source.get("future_directions", []),
                    "keywords": source.get("keywords", []),
                    "text_excerpt": str(source.get("abstract", ""))[:3500],
                }
            )
        prompt = f"""
You are writing a formal academic literature review from the supplied evidence.
Return strict JSON only. Language: {"Chinese" if lang == "zh" else "English"}.

User research question:
{project.get("question", "")}

Sources:
{json.dumps(evidence, ensure_ascii=False)}

Requirements:
1. Do not invent studies, populations, outcomes, statistics, or citations.
2. Synthesize across sources; do not write an annotated bibliography.
3. Every factual claim must include exact source_id values from the supplied records.
4. Include: research background, a clearly stated research question, theoretical and practical rationale,
current-state synthesis grouped by themes, methodological comparison, main findings, contributions,
limitations, evidence-grounded research gaps, improvement directions and solutions, conclusion.
5. Proposed hypotheses must be clearly distinguished from observed findings.
6. Base the research gaps only on the supplied evidence. Do not force a gap if the sources do not support it.

Return:
{{
 "title":"formal review title",
 "abstract":"250-400 character abstract",
 "keywords":["4-7 keywords"],
 "introduction":{{
   "background":[{{"text":"","source_ids":["id"]}}],
   "research_question":"",
   "theoretical_rationale":[{{"text":"","source_ids":["id"]}}],
   "practical_rationale":[{{"text":"","source_ids":["id"]}}]
 }},
 "status":[{{
   "theme":"",
   "summary":"synthesis across sources",
   "methods":["method"],
   "source_ids":["id"]
 }}],
 "contributions":[{{"text":"","source_ids":["id"]}}],
 "limitations":[{{"text":"","source_ids":["id"]}}],
 "directions":[{{
   "problem":"specific evidence-backed problem",
   "direction":"research direction",
   "solution":"actionable solution",
   "source_ids":["id"]
 }}],
 "conclusion":[{{"text":"","source_ids":["id"]}}],
 "hypotheses":[{{"text":"testable hypothesis","source_ids":["id"]}}]
}}
""".strip()
        raw = None
        last_error = None
        for attempt in range(2):
            try:
                raw = call_llm(prompt, timeout=90, json_mode=True, max_tokens=5000)
                break
            except Exception as exc:
                last_error = exc
                if attempt == 0:
                    time.sleep(1)
        if raw is None:
            raise last_error or RuntimeError("No model response")
        data = extract_json(raw)
        introduction = data.get("introduction") if isinstance(data.get("introduction"), dict) else {}
        status = []
        for item in data.get("status", []) if isinstance(data.get("status"), list) else []:
            if not isinstance(item, dict):
                continue
            refs = _normalize_references(item.get("source_ids") or item.get("citations"), sources)
            theme = str(item.get("theme", "")).strip()
            summary = str(item.get("summary", "")).strip()
            if theme and summary and refs:
                status.append(
                    {
                        "theme": theme,
                        "summary": summary,
                        "methods": [str(method) for method in item.get("methods", []) if str(method).strip()],
                        "source_ids": refs,
                    }
                )
        directions = []
        for item in data.get("directions", []) if isinstance(data.get("directions"), list) else []:
            if not isinstance(item, dict):
                continue
            refs = _normalize_references(item.get("source_ids") or item.get("citations"), sources)
            problem = str(item.get("problem", "")).strip()
            if problem and refs:
                directions.append(
                    {
                        "problem": problem,
                        "direction": str(item.get("direction", "")).strip(),
                        "solution": str(item.get("solution", "")).strip(),
                        "source_ids": refs,
                    }
                )
        review = {
            "title": str(data.get("title") or fallback["title"]).strip(),
            "abstract": str(data.get("abstract") or fallback["abstract"]).strip(),
            "keywords": [
                str(item).strip()
                for item in (data.get("keywords") or fallback["keywords"])
                if str(item).strip()
            ][:8],
            "introduction": {
                "background": _claim_items(introduction.get("background"), sources, ("text", "summary")) or fallback["introduction"]["background"],
                "research_question": str(introduction.get("research_question") or project.get("question") or "").strip(),
                "theoretical_rationale": _claim_items(introduction.get("theoretical_rationale"), sources, ("text", "summary")) or fallback["introduction"]["theoretical_rationale"],
                "practical_rationale": _claim_items(introduction.get("practical_rationale"), sources, ("text", "summary")) or fallback["introduction"]["practical_rationale"],
            },
            "status": status or fallback["status"],
            "contributions": _claim_items(data.get("contributions"), sources, ("text", "contribution")) or fallback["contributions"],
            "limitations": _claim_items(data.get("limitations"), sources, ("text", "limitation")) or fallback["limitations"],
            "directions": directions or fallback["directions"],
            "conclusion": _claim_items(data.get("conclusion"), sources, ("text", "summary")) or fallback["conclusion"],
            "hypotheses": _claim_items(data.get("hypotheses"), sources, ("text", "hypothesis")) or fallback["hypotheses"],
            "references": _reference_rows(sources),
            "grounding": "ai",
        }
        grounded_sections = [
            *review["introduction"]["background"],
            *review["introduction"]["theoretical_rationale"],
            *review["introduction"]["practical_rationale"],
            *review["contributions"],
            *review["limitations"],
            *review["conclusion"],
        ]
        if (
            not status
            or not directions
            or not any(item.get("source_ids") for item in grounded_sections)
        ):
            raise ValueError("AI review did not provide sufficient source-grounded sections")
        return review, "ai", ""
    except Exception as exc:
        return fallback, "local", str(exc)[:300]


def _matrix_rows(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    matrix = []
    for index, source in enumerate(sources):
        matrix.append(
            {
                "id": source["id"],
                "citation": _citation_label(source, index),
                "title": source.get("title", ""),
                "year": source.get("year", ""),
                "method": source.get("method", ""),
                "sample": source.get("sample_text") or "未报告",
                "findings": source.get("findings", []),
                "limitations": source.get("limitations", []),
                "keywords": source.get("keywords", []),
            }
        )
    return matrix


def _analyze_project(project: dict[str, Any], lang: str) -> dict[str, Any]:
    sources = project.get("sources", [])
    matrix = _matrix_rows(sources)
    local_gaps = _gap_candidates(sources, lang)
    review, review_source, review_error = _formal_review(project, sources, local_gaps, lang)
    gaps = [
        {
            "type": "ai_direction" if review_source == "ai" else "local_direction",
            "title": item.get("problem", ""),
            "question": item.get("direction", ""),
            "hypothesis": next(
                (
                    hypothesis.get("text", "")
                    for hypothesis in review.get("hypotheses", [])
                    if set(hypothesis.get("source_ids", [])) & set(item.get("source_ids", []))
                ),
                "",
            ),
            "source_ids": item.get("source_ids", []),
            "evidence_count": len(item.get("source_ids", [])),
            "next_step": item.get("solution", ""),
        }
        for item in review.get("directions", [])
        if item.get("problem")
    ]
    synthesis = {
        "summary": review.get("abstract", ""),
        "shared_concepts": review.get("keywords", []),
        "tensions": [
            {"label": item["text"][:80], "text": item["text"], "source_ids": item.get("source_ids", [])}
            for item in review.get("limitations", [])[:4]
        ],
        "hypotheses": review.get("hypotheses", []),
        "grounding": review_source,
    }
    project["matrix"] = matrix
    project["gaps"] = gaps
    project["synthesis"] = synthesis
    project["review"] = review
    project["analysis_source"] = review_source
    project["analysis_error"] = review_error
    project["lang"] = lang
    project["manuscript"] = None
    project["analyzed_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return project


def _manuscript_length(manuscript: dict[str, Any]) -> int:
    text = " ".join(
        [
            manuscript.get("title_zh", ""),
            manuscript.get("abstract_zh", ""),
            manuscript.get("abstract_en", ""),
            *[
                paragraph.get("text", "")
                for section in manuscript.get("sections", [])
                for paragraph in (
                    [
                        item
                        for subsection in section.get("subsections", [])
                        for item in subsection.get("paragraphs", [])
                    ]
                    if section.get("subsections")
                    else section.get("paragraphs", [])
                )
            ],
        ]
    )
    chinese = len(re.findall(r"[\u4e00-\u9fff]", text))
    english = len(re.findall(r"\b[A-Za-z][A-Za-z'-]*\b", text))
    return chinese + english


def _manuscript_evidence(project: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "source_id": source["id"],
            "citation": f"[{index + 1}]",
            "title": source.get("title", ""),
            "authors": source.get("authors", ""),
            "year": source.get("year", ""),
            "venue": source.get("venue", ""),
            "method": source.get("method", ""),
            "sample": source.get("sample_text", ""),
            "research_question": source.get("research_question", ""),
            "findings": source.get("findings", []),
            "contributions": source.get("contributions", []),
            "limitations": source.get("limitations", []),
            "future_directions": source.get("future_directions", []),
            "keywords": source.get("keywords", []),
        }
        for index, source in enumerate(project.get("sources", []))
    ]


def _structured_chapter_outline(lang: str) -> list[dict[str, Any]]:
    if lang == "en":
        return [
            {
                "number": "1",
                "title": "Introduction",
                "subsections": [
                    {"number": "1.1", "title": "Research background"},
                    {"number": "1.2", "title": "Research question and significance"},
                    {"number": "1.3", "title": "Study inclusion and screening"},
                    {"number": "1.4", "title": "Review structure"},
                ],
            },
            {
                "number": "2",
                "title": "Core concepts and theoretical foundations",
                "subsections": [
                    {"number": "2.1", "title": "Definition of core concepts"},
                    {"number": "2.2", "title": "Theoretical framework and analytical dimensions"},
                    {"number": "2.3", "title": "Conceptual relationships and research boundaries"},
                ],
            },
            {
                "number": "3",
                "title": "Current research and included-study analysis",
                "subsections": [
                    {"number": "3.1", "title": "Research themes and methodological distribution"},
                    {"number": "3.2", "title": "Main findings and evidence consistency"},
                    {"number": "3.3", "title": "Cross-study comparison"},
                    {"number": "3.4", "title": "Contributions and limitations of included studies"},
                ],
            },
            {
                "number": "4",
                "title": "Research gaps in the current field",
                "subsections": [
                    {"number": "4.1", "title": "Evidence gaps in realistic settings"},
                    {"number": "4.2", "title": "Methodological, sampling, and measurement gaps"},
                    {"number": "4.3", "title": "Mechanism, boundary-condition, and application gaps"},
                ],
            },
            {
                "number": "5",
                "title": "Future research directions",
                "subsections": [
                    {"number": "5.1", "title": "Theoretical refinement and mechanism testing"},
                    {"number": "5.2", "title": "Research designs and evaluation protocols"},
                    {"number": "5.3", "title": "Application translation and long-term validation"},
                ],
            },
            {"number": "6", "title": "Conclusion", "subsections": []},
        ]
    return [
        {
            "number": "1",
            "title": "绪论",
            "subsections": [
                {"number": "1.1", "title": "研究背景"},
                {"number": "1.2", "title": "研究问题与研究意义"},
                {"number": "1.3", "title": "文献纳入与筛选说明"},
                {"number": "1.4", "title": "综述结构安排"},
            ],
        },
        {
            "number": "2",
            "title": "相关概念与理论基础",
            "subsections": [
                {"number": "2.1", "title": "核心概念界定"},
                {"number": "2.2", "title": "理论框架与分析维度"},
                {"number": "2.3", "title": "概念关系与研究边界"},
            ],
        },
        {
            "number": "3",
            "title": "研究现状与纳入文献分析",
            "subsections": [
                {"number": "3.1", "title": "研究主题与方法分布"},
                {"number": "3.2", "title": "主要发现与证据一致性"},
                {"number": "3.3", "title": "纳入文献横向对比"},
                {"number": "3.4", "title": "现有研究的贡献与局限"},
            ],
        },
        {
            "number": "4",
            "title": "当前领域研究缺口",
            "subsections": [
                {"number": "4.1", "title": "真实情境中的证据缺口"},
                {"number": "4.2", "title": "方法、样本与测量缺口"},
                {"number": "4.3", "title": "机制、边界条件与应用缺口"},
            ],
        },
        {
            "number": "5",
            "title": "未来研究展望",
            "subsections": [
                {"number": "5.1", "title": "理论深化与机制验证"},
                {"number": "5.2", "title": "研究设计与评估协议"},
                {"number": "5.3", "title": "应用转化与长期验证"},
            ],
        },
        {"number": "6", "title": "结论", "subsections": []},
    ]


def _clean_manuscript_title(value: Any, fallback: str) -> str:
    text = str(value or "").strip()
    text = re.sub(r"^[#>*\s]+", "", text)
    text = re.sub(r"\*+", "", text)
    text = re.sub(r"\b\d{4}-\d{2}-\d{2}\b.*?(?:字|words?)\b", "", text, flags=re.I)
    text = re.sub(r"约\s*\d+\s*字", "", text)
    text = re.sub(r"文献综述", "", text)
    text = re.sub(r"\b(?:a\s+)?literature\s+review\b", "", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip(" ：:·-—_")
    return text or str(fallback or "研究主题").strip()


def _split_long_academic_text(text: str, limit: int = 420) -> list[str]:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(value) <= limit:
        return [value] if value else []
    sentences = re.split(r"(?<=[。！？.!?])\s*", value)
    chunks = []
    current = ""
    for sentence in sentences:
        if len(current) + len(sentence) <= limit:
            current += sentence
            continue
        if current:
            chunks.append(current.strip())
        current = sentence
    if current.strip():
        chunks.append(current.strip())
    return chunks


def _reference_type_code(item: dict[str, Any], title: str = "") -> str:
    venue = str(item.get("venue", "")).lower()
    if re.search(r"arxiv|preprint|预印本|eb/ol", venue):
        return "EB/OL"
    if re.search(r"conference|proceedings|会议|研讨会", venue):
        return "C"
    if venue:
        return "J"
    if item.get("doi") or item.get("url"):
        return "EB/OL"
    return "Z"


def _format_gbt_authors(authors: str) -> str:
    value = str(authors or "").strip()
    if not value:
        return "佚名"
    if not re.search(r"[A-Za-z]", value):
        return value
    parts = []
    for author in re.split(r"\s*[;；]\s*", value):
        if "," in author:
            surname, given = [part.strip() for part in author.split(",", 1)]
        else:
            words = author.split()
            surname = words[-1] if words else author
            given = " ".join(words[:-1])
        initials = " ".join(
            f"{word[0].upper()}." for word in re.split(r"[\s-]+", given) if word
        )
        parts.append(f"{surname.upper()} {initials}".strip())
    return ", ".join(parts)


def _format_gbt_reference(item: dict[str, Any]) -> str:
    index = item.get("index", "")
    authors = _format_gbt_authors(str(item.get("authors", ""))).rstrip(".")
    title = str(item.get("title", "")).strip() or "未命名研究"
    year = str(item.get("year", "")).strip() or "n.d."
    venue = str(item.get("venue", "")).strip()
    doi = str(item.get("doi", "")).strip()
    url = str(item.get("url", "")).strip()
    code = _reference_type_code(item, title)
    accessed = datetime.now().strftime("%Y-%m-%d")
    head = f"[{index}] {authors}. {title}[{code}]."
    if code == "J":
        body = f" {venue}, {year}."
    elif code == "C":
        body = f" {venue}, {year}."
    elif code == "EB/OL":
        body = f" ({year})[{accessed}]."
        if url:
            body += f" {url}."
        elif doi:
            body += f" DOI: {doi}."
    else:
        body = f" {year}."
        if doi:
            body += f" DOI: {doi}."
    return f"{head}{body}".replace("  ", " ").strip()


def _manuscript_section(
    project: dict[str, Any],
    prompt: str,
    timeout: int = 90,
) -> dict[str, Any]:
    from ai_client import call_llm, extract_json

    try:
        raw = call_llm(
            prompt,
            timeout=timeout,
            temperature=0.18,
            json_mode=True,
            max_tokens=5000,
        )
        data = extract_json(raw)
        if isinstance(data, dict):
            return data
        return {"sections": [], "_fallback_reason": "Model returned non-object JSON"}
    except Exception as exc:
        return {"sections": [], "_fallback_reason": str(exc)[:300]}


def _source_fragments(source: dict[str, Any], key: str, limit: int = 2) -> list[str]:
    value = source.get(key, [])
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [
        re.sub(r"\s+", " ", str(item)).strip()
        for item in value
        if str(item).strip()
    ][:limit]


def _local_manuscript_fallbacks(
    project: dict[str, Any],
    lang: str,
) -> dict[str, list[dict[str, Any]]]:
    """Create a publication-shaped local manuscript from extracted evidence."""
    sources = project.get("sources", [])
    review = project.get("review") or {}
    question = str(project.get("question") or project.get("title") or "").strip()
    all_ids = [source["id"] for source in sources]
    methods = Counter(str(source.get("method") or "未报告") for source in sources)
    keywords = Counter(
        str(keyword)
        for source in sources
        for keyword in source.get("keywords", [])
        if str(keyword).strip()
    )
    shared_keywords = [word for word, _ in keywords.most_common(8)]
    source_rows = []
    finding_paragraphs = []
    comparison_paragraphs = []
    contribution_paragraphs = []
    limitation_paragraphs = []
    direction_paragraphs = []
    for index, source in enumerate(sources):
        citation = f"[{index + 1}]"
        title = str(source.get("title") or "未命名研究").strip()
        method = str(source.get("method") or "未报告").strip()
        sample = str(source.get("sample_text") or "未报告").strip()
        source_rows.append(f"{citation}《{title}》采用{method}，样本信息为{sample}")
        findings = _source_fragments(source, "findings", 2)
        contributions = _source_fragments(source, "contributions", 2)
        limitations = _source_fragments(source, "limitations", 2)
        directions = _source_fragments(source, "future_directions", 2)
        if lang == "zh":
            if findings:
                finding_paragraphs.append(
                    {
                        "text": f"{citation}报告的主要发现包括：{'；'.join(findings)}。这些结果构成本文比较不同研究证据的组成部分。",
                        "source_ids": [source["id"]],
                    }
                )
            comparison_paragraphs.append(
                {
                    "text": (
                        f"{citation}采用{method}，样本或分析对象为{sample}。"
                        f"该研究的主要发现是{'；'.join(findings) if findings else '未提取到明确结果'}，"
                        "因此在横向比较时需要同时考虑其研究设计与证据覆盖范围。"
                    ),
                    "source_ids": [source["id"]],
                }
            )
            if contributions or limitations:
                contribution_paragraphs.append(
                    {
                        "text": (
                            f"从研究贡献看，{citation}主要体现为{'；'.join(contributions) if contributions else '提供了可比较的经验材料'}。"
                            f"其局限主要包括{'；'.join(limitations) if limitations else '仍缺少对边界条件的充分报告'}。"
                        ),
                        "source_ids": [source["id"]],
                    }
                )
            if limitations:
                limitation_paragraphs.append(
                    {
                        "text": f"{citation}报告的局限为：{'；'.join(limitations)}。这一限制会影响研究结论在更广泛情境中的外推。",
                        "source_ids": [source["id"]],
                    }
                )
            if directions or limitations:
                direction_paragraphs.append(
                    {
                        "text": (
                            f"针对{citation}暴露的问题，后续研究可优先验证"
                            f"{'；'.join(directions) if directions else '更完整的样本、任务条件与长期运行结果'}"
                            "，并明确数据来源、评价指标和失败条件。"
                        ),
                        "source_ids": [source["id"]],
                    }
                )
        else:
            if findings:
                finding_paragraphs.append(
                    {
                        "text": f"{citation} reports the following findings: {'; '.join(findings)}. These results form part of the cross-study evidence base.",
                        "source_ids": [source["id"]],
                    }
                )
            comparison_paragraphs.append(
                {
                    "text": (
                        f"{citation} uses {method}, with a sample or analysis object of {sample}. "
                        f"Its main findings are {'; '.join(findings) if findings else 'not explicitly reported'}, "
                        "so the study design and evidence coverage must be considered in any comparison."
                    ),
                    "source_ids": [source["id"]],
                }
            )
            if contributions or limitations:
                contribution_paragraphs.append(
                    {
                        "text": (
                            f"{citation} contributes {'; '.join(contributions) if contributions else 'comparable empirical material'}. "
                            f"Its limitations include {'; '.join(limitations) if limitations else 'incomplete reporting of boundary conditions'}."
                        ),
                        "source_ids": [source["id"]],
                    }
                )
            if limitations:
                limitation_paragraphs.append(
                    {
                        "text": f"{citation} reports that {'; '.join(limitations)}. This constrains extrapolation to broader settings.",
                        "source_ids": [source["id"]],
                    }
                )
            if directions or limitations:
                direction_paragraphs.append(
                    {
                        "text": (
                            f"To address the gap exposed by {citation}, future work should test "
                            f"{'; '.join(directions) if directions else 'more complete samples, task conditions, and long-term outcomes'}, "
                            "with explicit data, metrics, and failure criteria."
                        ),
                        "source_ids": [source["id"]],
                    }
                )
    method_text = "、".join(f"{method}（{count}篇）" for method, count in methods.items())
    comparison_summary = "；".join(source_rows)
    if lang == "zh":
        return {
            "1.1": [
                {
                    "text": (
                        f"本文围绕“{question or '当前研究问题'}”开展结构化综述，共纳入{len(sources)}篇代表性文献。"
                        f"这些来源主要采用{method_text or '多种研究设计'}，为比较研究方法、核心发现和局限提供了证据基础。"
                    ),
                    "source_ids": all_ids,
                }
            ],
            "1.2": [
                {
                    "text": (
                        f"本文的核心研究问题是：{question or '现有研究在方法、证据和应用边界上呈现何种特征'}。"
                        "研究意义在于把分散的文献证据转化为可比较的分析维度，并据此识别后续研究需要验证的问题。"
                    ),
                    "source_ids": all_ids,
                }
            ],
            "1.3": [
                {
                    "text": (
                        f"本文采用结构化综述方法，纳入{len(sources)}篇与主题直接相关的代表性文献，"
                        "依据主题相关性、方法透明度、证据可追溯性和研究情境覆盖进行筛选。"
                        "本综述强调证据比较与来源可追溯性，不宣称穷尽全部数据库记录。"
                    ),
                    "source_ids": all_ids,
                }
            ],
            "1.4": [
                {
                    "text": "全文依次界定核心概念与理论基础，归纳研究主题和方法分布，开展纳入文献横向比较，提炼领域级研究缺口，提出未来研究方向，并以简明结论回应研究问题。",
                    "source_ids": all_ids,
                }
            ],
            "2.1": [
                {
                    "text": (
                        f"纳入文献共同关注的主题包括{'、'.join(shared_keywords) if shared_keywords else '与研究问题相关的核心概念'}。"
                        "这些主题构成后续分析概念关系、方法差异和研究边界的基础。"
                    ),
                    "source_ids": all_ids,
                }
            ],
            "2.2": [
                {
                    "text": (
                        f"从研究方法分布看，{method_text or '纳入研究采用多种设计'}。"
                        "本文将研究设计、样本或分析对象、主要发现和证据局限作为统一比较维度，以减少逐篇摘要式叙述。"
                    ),
                    "source_ids": all_ids,
                }
            ],
            "2.3": [
                {
                    "text": (
                        "核心概念之间的关系需要结合具体任务、研究情境和评价方式理解。"
                        "当样本规模、研究设计或指标定义不一致时，研究结论只能作为条件性证据，而不能直接视为跨情境的普遍规律。"
                    ),
                    "source_ids": all_ids,
                }
            ],
            "3.1": [
                {
                    "text": f"证据矩阵显示，{method_text or '纳入研究的方法信息有限'}。方法差异会影响样本代表性、结果可重复性和结论外推范围。",
                    "source_ids": all_ids,
                }
            ],
            "3.2": finding_paragraphs,
            "3.3": [
                {
                    "text": f"纳入文献的横向对比如下：{comparison_summary}。",
                    "source_ids": all_ids,
                },
                *comparison_paragraphs,
            ],
            "3.4": contribution_paragraphs,
            "4.1": limitation_paragraphs,
            "4.2": [
                {
                    "text": (
                        "方法、样本与测量口径的不一致构成领域级证据缺口。"
                        "部分研究未充分报告样本构成、评价指标或任务边界，使结论之间难以进行严格的可重复比较。"
                    ),
                    "source_ids": all_ids,
                }
            ],
            "4.3": [
                {
                    "text": (
                        "现有研究仍需进一步说明作用机制、边界条件和真实应用中的长期表现。"
                        "如果机制证据与应用验证相互脱节，研究结论就可能只适用于有限任务或短期实验环境。"
                    ),
                    "source_ids": all_ids,
                }
            ],
            "5.1": direction_paragraphs,
            "5.2": [
                {
                    "text": (
                        "后续研究应预先定义样本纳入标准、对照条件、评价指标、失败判据和数据分析方案，"
                        "并通过独立数据或重复实验检验假设，以提高结果的可复现性。"
                    ),
                    "source_ids": all_ids,
                },
                *[
                    {"text": f"可检验假设：{item.get('direction') or item.get('problem')}。", "source_ids": item.get("source_ids", all_ids)}
                    for item in review.get("directions", [])
                    if item.get("direction") or item.get("problem")
                ],
            ],
            "5.3": [
                {
                    "text": (
                        "应用转化研究应在真实任务和真实用户条件下评估效果，并持续记录数据质量、运行成本、失败类型和长期稳定性，"
                        "从而判断研究结论能否从受控实验扩展到实际场景。"
                    ),
                    "source_ids": all_ids,
                }
            ],
            "6": [
                {
                    "text": "综合纳入证据，现有研究已形成可比较的方法与发现，但方法异质性、样本限制和真实情境验证不足仍影响结论稳定性。未来研究应以统一评价协议、机制检验和长期应用验证为优先方向。",
                    "source_ids": all_ids,
                }
            ],
        }
    return {
        "1.1": [{"text": f"This structured review examines {question or 'the research question'} across {len(sources)} representative sources using {method_text or 'multiple research designs'}.", "source_ids": all_ids}],
        "1.2": [{"text": f"The central question is: {question or 'How do the included studies differ in methods, evidence, and application boundaries?'} The review converts dispersed findings into comparable evidence dimensions.", "source_ids": all_ids}],
        "1.3": [{"text": f"The review includes {len(sources)} representative sources selected for topical relevance, methodological transparency, traceability, and contextual coverage. It is structured and representative rather than exhaustive.", "source_ids": all_ids}],
        "1.4": [{"text": "The review defines core concepts, compares research themes and methods, synthesizes findings and limitations, identifies field-level gaps, and proposes future research directions.", "source_ids": all_ids}],
        "2.1": [{"text": f"The shared concepts include {', '.join(shared_keywords) if shared_keywords else 'the core concepts of the research question'}.", "source_ids": all_ids}],
        "2.2": [{"text": f"The included methods are {method_text or 'not consistently reported'}. Research design, sample, findings, and limitations form the comparison framework.", "source_ids": all_ids}],
        "2.3": [{"text": "Conceptual relationships must be interpreted within task, sample, and measurement boundaries; heterogeneous designs do not support unconditional generalization.", "source_ids": all_ids}],
        "3.1": [{"text": f"The evidence matrix shows {method_text or 'limited methodological information'}. These differences affect representativeness, reproducibility, and transferability.", "source_ids": all_ids}],
        "3.2": finding_paragraphs,
        "3.3": [{"text": f"Cross-study comparison: {comparison_summary}.", "source_ids": all_ids}, *comparison_paragraphs],
        "3.4": contribution_paragraphs,
        "4.1": limitation_paragraphs,
        "4.2": [{"text": "Inconsistent methods, samples, and measures constitute a field-level evidence gap and limit strict comparison across studies.", "source_ids": all_ids}],
        "4.3": [{"text": "Mechanistic evidence and validation in realistic long-term settings remain insufficiently connected.", "source_ids": all_ids}],
        "5.1": direction_paragraphs,
        "5.2": [{"text": "Future studies should predefine inclusion criteria, controls, metrics, failure conditions, and analysis protocols, then test hypotheses on independent or repeated samples.", "source_ids": all_ids}],
        "5.3": [{"text": "Translation studies should evaluate effectiveness, data quality, cost, failure modes, and long-term stability in real settings.", "source_ids": all_ids}],
        "6": [{"text": "The evidence supports conditional conclusions. Standardized evaluation, mechanism testing, and long-term application validation are the main priorities.", "source_ids": all_ids}],
    }


def _build_manuscript(project: dict[str, Any], lang: str) -> dict[str, Any]:
    review = project.get("review")
    if not review:
        raise ValueError("Generate the evidence review before exporting a manuscript")
    sources = project.get("sources", [])
    evidence = _manuscript_evidence(project)
    outline = _structured_chapter_outline(lang)
    all_ids = [source["id"] for source in sources]
    question = str(project.get("question") or project.get("title") or "").strip()
    common = f"""
You are drafting a formal structured review for academic publication.
Use only the supplied evidence and review. Do not invent facts, authors, datasets, outcomes, or citations.
Every factual paragraph must include exact source_id values from the input.
Do not output Markdown fences. Return one JSON object only.
Do not include date stamps, word counts, or the phrase “文献综述” in the article title.
This is a Structured Review, not a fully exhaustive Systematic Review.
Explain how representative sources were selected, compared, and synthesized.
Avoid repeating the same limitations in multiple chapters.

Research title: {project.get("title", "")}
Research question: {project.get("question", "")}
Sources: {json.dumps(evidence, ensure_ascii=False)}
Current evidence review: {json.dumps(review, ensure_ascii=False)}
""".strip()
    first = _manuscript_section(
        project,
        f"""
{common}

Write the front matter and Chapters 1-2.
Target: at least 2,800 Chinese characters (or 1,300 English words).
The abstract must contain background, structured-review method, core findings, limitations, and implications.
Return:
{{
 "title_zh":"specific title without the words 文献综述",
 "title_en":"specific English title",
 "abstract_zh":"350-500 Chinese characters",
 "keywords_zh":["4-7"],
 "abstract_en":"180-260 English words",
 "keywords_en":["4-7"],
 "sections":[
  {{"number":"1","title":"绪论","subsections":[
   {{"number":"1.1","title":"研究背景","paragraphs":[{{"text":"","source_ids":["id"]}}]}},
   {{"number":"1.2","title":"研究问题与研究意义","paragraphs":[{{"text":"","source_ids":["id"]}}]}},
   {{"number":"1.3","title":"文献纳入与筛选说明","paragraphs":[{{"text":"explain inclusion logic, source coverage, exclusion boundaries, and evidence synthesis method","source_ids":["id"]}}]}},
   {{"number":"1.4","title":"综述结构安排","paragraphs":[{{"text":"explain the chapter sequence","source_ids":["id"]}}]}}
  ]}},
  {{"number":"2","title":"相关概念与理论基础","subsections":[
   {{"number":"2.1","title":"核心概念界定","paragraphs":[{{"text":"","source_ids":["id"]}}]}},
   {{"number":"2.2","title":"理论框架与分析维度","paragraphs":[{{"text":"","source_ids":["id"]}}]}},
   {{"number":"2.3","title":"概念关系与研究边界","paragraphs":[{{"text":"","source_ids":["id"]}}]}}
  ]}}
 ]
}}
""".strip(),
    )
    second = _manuscript_section(
        project,
        f"""
{common}

Write Chapters 3-4.
Target: at least 3,400 Chinese characters (or 1,600 English words).
Chapter 3 must synthesize themes and compare studies, including each study's contributions and limitations.
Chapter 4 must synthesize field-level gaps without repeating the same paper-level limitations.
Return:
{{"sections":[
 {{"number":"3","title":"研究现状与纳入文献分析","subsections":[
  {{"number":"3.1","title":"研究主题与方法分布","paragraphs":[{{"text":"","source_ids":["id"]}}]}},
  {{"number":"3.2","title":"主要发现与证据一致性","paragraphs":[{{"text":"","source_ids":["id"]}}]}},
  {{"number":"3.3","title":"纳入文献横向对比","paragraphs":[{{"text":"compare methods, samples, findings, contributions, and limitations","source_ids":["id"]}}]}},
  {{"number":"3.4","title":"现有研究的贡献与局限","paragraphs":[{{"text":"cross-study contributions and limitations without verbatim repetition","source_ids":["id"]}}]}}
 ]}},
 {{"number":"4","title":"当前领域研究缺口","subsections":[
  {{"number":"4.1","title":"真实情境中的证据缺口","paragraphs":[{{"text":"","source_ids":["id"]}}]}},
  {{"number":"4.2","title":"方法、样本与测量缺口","paragraphs":[{{"text":"","source_ids":["id"]}}]}},
  {{"number":"4.3","title":"机制、边界条件与应用缺口","paragraphs":[{{"text":"","source_ids":["id"]}}]}}
 ]}}
]}}
""".strip(),
    )
    third = _manuscript_section(
        project,
        f"""
{common}

Write Chapters 5-6.
Target: at least 2,800 Chinese characters (or 1,300 English words).
Chapter 5 should translate evidence-grounded gaps into research designs, evaluation protocols,
mechanism tests, and application validation. Chapter 6 must be concise and should not repeat the body.
Return:
{{"sections":[
 {{"number":"5","title":"未来研究展望","subsections":[
  {{"number":"5.1","title":"理论深化与机制验证","paragraphs":[{{"text":"","source_ids":["id"]}}]}},
  {{"number":"5.2","title":"研究设计与评估协议","paragraphs":[{{"text":"","source_ids":["id"]}}]}},
  {{"number":"5.3","title":"应用转化与长期验证","paragraphs":[{{"text":"","source_ids":["id"]}}]}}
 ]}},
 {{"number":"6","title":"结论","paragraphs":[{{"text":"concise conclusion with core findings and boundary","source_ids":["id"]}}]}}
]}}
""".strip(),
    )
    raw_sections = [
        *(
            first.get("sections", [])
            if isinstance(first.get("sections"), list)
            else []
        ),
        *(
            second.get("sections", [])
            if isinstance(second.get("sections"), list)
            else []
        ),
        *(
            third.get("sections", [])
            if isinstance(third.get("sections"), list)
            else []
        ),
    ]
    fallback_reasons = [
        str(section_block.get("_fallback_reason", "")).strip()
        for section_block in (first, second, third)
        if isinstance(section_block, dict) and section_block.get("_fallback_reason")
    ]
    used_local_fallback = bool(fallback_reasons)
    by_number = {
        str(section.get("number", "")).strip(): section
        for section in raw_sections
        if isinstance(section, dict)
    }
    introduction = review.get("introduction", {})
    status_claims = [
        {
            "text": str(item.get("summary", "")).strip(),
            "source_ids": item.get("source_ids", all_ids),
        }
        for item in review.get("status", [])
        if str(item.get("summary", "")).strip()
    ]
    direction_claims = [
        {
            "text": " ".join(
                part
                for part in (
                    str(item.get("problem", "")).strip(),
                    str(item.get("direction", "")).strip(),
                    str(item.get("solution", "")).strip(),
                )
                if part
            ),
            "source_ids": item.get("source_ids", all_ids),
        }
        for item in review.get("directions", [])
    ]
    fallback_by_key = {
        "1.1": introduction.get("background", []),
        "1.2": [
            {"text": f"本文聚焦的研究问题是：{question}。", "source_ids": all_ids},
            *introduction.get("practical_rationale", []),
        ],
        "1.3": [
            {
                "text": (
                    f"本文采用结构化综述方法，纳入 {len(sources)} 篇代表性文献，"
                    "依据研究问题相关性、方法透明度和证据可追溯性完成筛选，"
                    "并从研究设计、样本对象、核心发现与局限四个维度进行证据综合。"
                    "该设计强调代表性证据比较，不宣称覆盖全部数据库文献。"
                ),
                "source_ids": all_ids,
            }
        ],
        "1.4": [
            {
                "text": "全文依次界定核心概念与理论基础，分析研究现状并比较纳入文献，归纳领域级研究缺口，提出未来研究设计，最后给出简要结论。",
                "source_ids": [],
            }
        ],
        "2.1": introduction.get("theoretical_rationale", []),
        "2.2": introduction.get("theoretical_rationale", []),
        "2.3": introduction.get("theoretical_rationale", []),
        "3.1": status_claims,
        "3.2": status_claims,
        "3.3": review.get("contributions", []),
        "3.4": review.get("limitations", []),
        "4.1": review.get("limitations", []),
        "4.2": direction_claims,
        "4.3": direction_claims,
        "5.1": direction_claims,
        "5.2": review.get("hypotheses", []),
        "5.3": direction_claims,
    }
    local_fallbacks = _local_manuscript_fallbacks(project, lang)
    sections = []
    seen_paragraphs: set[str] = set()
    for chapter_spec in outline:
        raw_chapter = by_number.get(chapter_spec["number"], {})
        raw_subsections = {
            str(item.get("number", "")).strip(): item
            for item in raw_chapter.get("subsections", [])
            if isinstance(item, dict)
        }
        subsections = []
        for subsection_spec in chapter_spec.get("subsections", []):
            raw_subsection = raw_subsections.get(subsection_spec["number"], {})
            paragraphs = _claim_items(
                raw_subsection.get("paragraphs"),
                sources,
                ("text",),
            )
            if not paragraphs:
                paragraphs = _claim_items(
                    [
                        *local_fallbacks.get(subsection_spec["number"], []),
                        *fallback_by_key.get(subsection_spec["number"], []),
                    ],
                    sources,
                    ("text",),
                )
            unique = []
            for paragraph in paragraphs:
                key = re.sub(r"\s+", "", paragraph.get("text", ""))[:240]
                if key and key not in seen_paragraphs:
                    seen_paragraphs.add(key)
                    unique.append(paragraph)
            subsections.append({**subsection_spec, "paragraphs": unique})
        if chapter_spec["number"] == "6":
            chapter_paragraphs = _claim_items(
                raw_chapter.get("paragraphs"),
                sources,
                ("text",),
            ) or _claim_items(
                [
                    *local_fallbacks.get("6", []),
                    *review.get("conclusion", []),
                ],
                sources,
                ("text",),
            )
        else:
            chapter_paragraphs = [
                paragraph
                for subsection in subsections
                for paragraph in subsection.get("paragraphs", [])
            ]
        sections.append(
            {
                "number": chapter_spec["number"],
                "title": chapter_spec["title"],
                "subsections": subsections,
                "paragraphs": chapter_paragraphs,
            }
        )
    method_statement_zh = (
        f"本文采用结构化综述方法，纳入 {len(sources)} 篇代表性文献，"
        f"围绕“{question}”开展证据筛选、方法比较与跨研究综合。"
    )
    method_statement_en = (
        f"This study uses a structured review method, including {len(sources)} representative sources, "
        f"to screen evidence, compare methods, and synthesize findings around “{question}”."
    )
    abstract_zh = str(first.get("abstract_zh") or review.get("abstract", "")).strip()
    abstract_en = str(first.get("abstract_en") or review.get("abstract", "")).strip()
    if lang == "zh" and "结构化综述" not in abstract_zh:
        abstract_zh = f"{abstract_zh} {method_statement_zh}".strip()
    if lang == "en" and "structured review" not in abstract_en.lower():
        abstract_en = f"{abstract_en} {method_statement_en}".strip()
    manuscript = {
        "title_zh": _clean_manuscript_title(
            first.get("title_zh"),
            project.get("title") or question,
        ),
        "title_en": _clean_manuscript_title(
            first.get("title_en"),
            project.get("title") or question,
        ),
        "abstract_zh": abstract_zh,
        "abstract_en": abstract_en,
        "keywords_zh": [
            str(item).strip()
            for item in first.get("keywords_zh", [])
            if str(item).strip()
        ][:8],
        "keywords_en": [
            str(item).strip()
            for item in first.get("keywords_en", [])
            if str(item).strip()
        ][:8],
        "sections": sections,
        "references": _reference_rows(sources),
        "matrix": _matrix_rows(sources),
        "language": lang,
        "review_type": "structured_review",
        "format_version": 2,
        "method_statement_zh": method_statement_zh,
        "method_statement_en": method_statement_en,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_count": len(sources),
        "generation_mode": "local-fallback" if used_local_fallback else "llm",
        "generation_note": (
            "在线模型暂时不可用，已使用证据矩阵与本地证据综述生成结构化正文。"
            if used_local_fallback and lang == "zh"
            else "The online model was unavailable; structured text was generated locally from the evidence matrix and evidence review."
            if used_local_fallback
            else ""
        ),
        "model_error": fallback_reasons[0] if fallback_reasons else "",
    }
    manuscript["keywords_zh"] = manuscript["keywords_zh"] or [
        str(item) for item in review.get("keywords", [])[:6]
    ]
    manuscript["keywords_en"] = manuscript["keywords_en"] or manuscript["keywords_zh"]
    manuscript["character_count"] = _manuscript_length(manuscript)
    if manuscript["character_count"] < 7000 and not used_local_fallback:
        raise ValueError(
            f"Generated manuscript is too short ({manuscript['character_count']}); please retry"
        )
    return manuscript


@router.get("/research/latest")
def research_latest(request: Request):
    owner_id = _owner_id(request)
    _ensure_all_research_memories(owner_id)
    project = _latest_project(owner_id)
    if project and research_memory.ensure_source_memories(owner_id, project):
        _save_project(project, owner_id)
    if project and project.get("review") and not project.get("memory_id"):
        memory = research_memory.save_project_memory(owner_id, project)
        if memory:
            project["memory_id"] = memory["id"]
            _save_project(project, owner_id)
    return {"ok": True, "project": project}


@router.get("/research/memory/brief")
def research_memory_brief(
    request: Request,
    project_id: str = "",
    source_id: str = "",
):
    owner_id = _owner_id(request)
    _ensure_all_research_memories(owner_id)
    try:
        project = (
            _load_project(project_id, owner_id)
            if project_id
            else _latest_project(owner_id)
        )
    except (ValueError, KeyError):
        project = None
    if not project:
        return {"ok": True, "brief": {"counts": {}, "related": [], "conflicts": [], "methods": [], "supports": [], "gaps": []}}
    if research_memory.ensure_source_memories(owner_id, project):
        _save_project(project, owner_id)
    if project.get("review") and not project.get("memory_id"):
        memory = research_memory.save_project_memory(owner_id, project)
        if memory:
            project["memory_id"] = memory["id"]
            _save_project(project, owner_id)
    source = next(
        (item for item in project.get("sources", []) if item.get("id") == source_id),
        None,
    )
    brief = research_memory.briefing(owner_id, project, source)
    project["memory_brief"] = brief
    if project.get("review"):
        project["memory_impact"] = research_memory.memory_impact(owner_id, project)
    _save_project(project, owner_id)
    return {
        "ok": True,
        "brief": brief,
        "memory_impact": project.get("memory_impact"),
    }


@router.post("/research/project")
def research_project(request: Request, payload: dict[str, Any] = Body(...)):
    owner_id = _owner_id(request)
    project_id = str(payload.get("id", "")).strip()
    if project_id:
        try:
            project = _load_project(project_id, owner_id)
        except (ValueError, KeyError):
            return {"code": -1, "error": "Research project not found"}
    else:
        project = {
            "id": uuid.uuid4().hex[:24],
            "title": "",
            "question": "",
            "sources": [],
            "matrix": [],
            "gaps": [],
            "synthesis": None,
            "review": None,
            "manuscript": None,
            "analysis_source": "",
            "analysis_error": "",
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
    next_title = str(payload.get("title", project.get("title", ""))).strip()[:120] or "研究项目"
    next_question = str(payload.get("question", project.get("question", ""))).strip()[:500]
    if project.get("title") != next_title or project.get("question") != next_question:
        project["manuscript"] = None
    project["title"] = next_title
    project["question"] = next_question
    _save_project(project, owner_id)
    return {"ok": True, "project": project}


@router.post("/research/source")
def research_source(request: Request, payload: dict[str, Any] = Body(...)):
    owner_id = _owner_id(request)
    try:
        project = _load_project(str(payload.get("project_id", "")), owner_id)
    except (ValueError, KeyError):
        return {"code": -1, "error": "Research project not found"}
    if len(project.get("sources", [])) >= MAX_SOURCES:
        return {"code": -1, "error": "A project can contain at most 40 sources"}
    text = str(payload.get("text", "")).strip()
    filename = str(payload.get("filename", "")).strip()
    if payload.get("content_base64"):
        try:
            raw = base64.b64decode(str(payload["content_base64"]), validate=True)
        except Exception:
            return {"code": -1, "error": "Invalid file content"}
        if len(raw) > MAX_SOURCE_BYTES:
            return {"code": -1, "error": "Source file exceeds 12 MB"}
        suffix = Path(filename).suffix.lower()
        if suffix == ".pdf":
            try:
                text = _pdf_text(raw)
            except Exception:
                return {"code": -1, "error": "Could not read this PDF"}
        elif suffix in {".txt", ".md", ".csv"}:
            text = _plain_text(raw)
        else:
            return {"code": -1, "error": "Upload TXT, Markdown, CSV, or PDF"}
    if len(text) < 20:
        return {"code": -1, "error": "Add a source with enough text to extract evidence"}
    source = _extract_source(payload, text)
    source["id"] = uuid.uuid4().hex[:16]
    source["filename"] = filename
    source["created_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    source_memory = research_memory.save_source_memory(owner_id, project, source)
    if source_memory:
        source["memory_id"] = source_memory["id"]
    project.setdefault("sources", []).append(source)
    if not project.get("title") or project["title"] == "研究项目":
        project["title"] = source["title"][:120]
    project["matrix"] = _matrix_rows(project.get("sources", []))
    project["gaps"] = []
    project["synthesis"] = None
    project["review"] = None
    project["analysis_source"] = ""
    project["analysis_error"] = ""
    project["manuscript"] = None
    project["memory_brief"] = research_memory.briefing(owner_id, project, source)
    project["memory_impact"] = None
    _save_project(project, owner_id)
    return {"ok": True, "project": project, "source": source}


@router.delete("/research/source/{project_id}/{source_id}")
def delete_research_source(
    request: Request,
    project_id: str,
    source_id: str,
    lang: str = "zh",
):
    owner_id = _owner_id(request)
    try:
        project = _load_project(project_id, owner_id)
    except (ValueError, KeyError):
        return {"code": -1, "error": "Research project not found"}
    removed_source = next(
        (source for source in project.get("sources", []) if source.get("id") == source_id),
        None,
    )
    project["sources"] = [
        source for source in project.get("sources", []) if source.get("id") != source_id
    ]
    project["matrix"] = _matrix_rows(project["sources"])
    project["gaps"] = []
    project["synthesis"] = None
    project["review"] = None
    project["analysis_source"] = ""
    project["analysis_error"] = ""
    project["manuscript"] = None
    project["memory_brief"] = research_memory.briefing(owner_id, project)
    project["memory_impact"] = None
    if owner_id and removed_source and removed_source.get("memory_id"):
        memory_assistant.archive_memory(owner_id, removed_source["memory_id"])
    _save_project(project, owner_id)
    return {"ok": True, "project": project}


@router.post("/research/analyze")
def analyze_research_project(request: Request, payload: dict[str, Any] = Body(...)):
    owner_id = _owner_id(request)
    try:
        project = _load_project(str(payload.get("project_id", "")), owner_id)
    except (ValueError, KeyError):
        return {"code": -1, "error": "Research project not found"}
    project["question"] = str(payload.get("question", project.get("question", ""))).strip()[:500]
    research_memory.ensure_source_memories(owner_id, project)
    project = _analyze_project(project, _lang(str(payload.get("lang", "zh"))))
    project["memory_impact"] = research_memory.memory_impact(owner_id, project)
    project_memory = research_memory.save_project_memory(owner_id, project)
    if project_memory:
        project["memory_id"] = project_memory["id"]
    _save_project(project, owner_id)
    return {"ok": True, "project": project, "memory_impact": project["memory_impact"]}


@router.post("/research/manuscript")
def build_research_manuscript(request: Request, payload: dict[str, Any] = Body(...)):
    owner_id = _owner_id(request)
    try:
        project = _load_project(str(payload.get("project_id", "")), owner_id)
    except (ValueError, KeyError):
        return {"code": -1, "error": "Research project not found"}
    if (project.get("manuscript") or {}).get("format_version") == 2:
        return {"ok": True, "cached": True, "project": project}
    try:
        project["manuscript"] = _build_manuscript(
            project,
            _lang(str(payload.get("lang", project.get("lang", "zh")))),
        )
        _save_project(project, owner_id)
        return {"ok": True, "cached": False, "project": project}
    except Exception as exc:
        return {
            "code": -1,
            "error": f"Manuscript generation failed: {str(exc)[:240]}",
        }


def _citation_numbers(project: dict[str, Any], source_ids: list[str]) -> str:
    citation_by_id = {
        source["id"]: index + 1 for index, source in enumerate(project.get("sources", []))
    }
    return " ".join(
        f"[{citation_by_id[source_id]}]"
        for source_id in source_ids
        if source_id in citation_by_id
    )


def _review_markdown(project: dict[str, Any]) -> bytes:
    manuscript = project.get("manuscript") or {}
    if not manuscript:
        return ("# 研究项目\n\n请先生成正式综述。\n").encode("utf-8")
    lines = [
        f"# {manuscript.get('title_zh') or project.get('title', '研究综述')}",
        "",
        manuscript.get("title_en", ""),
        "",
        "## 中文摘要",
        "",
        str(manuscript.get("abstract_zh", "")),
        "",
        f"**关键词：** {'；'.join(manuscript.get('keywords_zh', []))}",
        "",
        "## Abstract",
        "",
        str(manuscript.get("abstract_en", "")),
        "",
        f"**Keywords:** {'; '.join(manuscript.get('keywords_en', []))}",
        "",
        "## 目录",
        "",
        *[
            f"{section.get('number')} {section.get('title')}"
            for section in manuscript.get("sections", [])
        ],
        "参考文献",
        "",
    ]
    for section in manuscript.get("sections", []):
        lines.extend(
            [
                f"## {section.get('number')} {section.get('title')}",
                "",
                *[
                    f"{item.get('text', '')} {_citation_numbers(project, item.get('source_ids', []))}".strip()
                    for item in section.get("paragraphs", [])
                ],
                "",
            ]
        )
    lines.extend(["## 附录：证据矩阵", ""])
    lines.append("| 来源 | 方法 | 样本 | 主要发现 | 局限 |")
    lines.append("| --- | --- | --- | --- | --- |")
    for row in project.get("matrix", []):
        lines.append(
            "| "
            + " | ".join(
                [
                    row.get("citation", ""),
                    row.get("method", ""),
                    row.get("sample", ""),
                    "；".join(row.get("findings", [])),
                    "；".join(row.get("limitations", [])),
                ]
            ).replace("|", "/")
            + " |"
        )
    lines.extend(["", "## 参考文献", ""])
    for item in manuscript.get("references", []):
        lines.append(
            f"[{item.get('index')}] {item.get('authors', '')}. {item.get('title', '')}. "
            f"{item.get('venue') or '来源未提供'}, {item.get('year', '')}. "
            f"{item.get('doi') or item.get('url') or ''}".strip()
        )
    return "\n".join(lines).encode("utf-8")


def _set_docx_east_asia(run) -> None:
    run.font.name = "宋体"
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")


def _add_docx_paragraph(document, text: str, *, bold: bool = False, size: int = 10.5):
    paragraph = document.add_paragraph()
    run = paragraph.add_run(text)
    run.bold = bold
    run.font.size = Pt(size)
    _set_docx_east_asia(run)
    paragraph.paragraph_format.space_after = Pt(6)
    paragraph.paragraph_format.line_spacing = 1.35
    return paragraph


def _review_docx(project: dict[str, Any]) -> bytes:
    if Document is None:
        raise RuntimeError("Word export requires python-docx")
    review = project.get("review") or {}
    document = Document()
    section = document.sections[0]
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.2)
    section.left_margin = Cm(2.4)
    section.right_margin = Cm(2.4)
    title = document.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = title.add_run(review.get("title") or project.get("title", "研究综述"))
    run.bold = True
    run.font.size = Pt(18)
    run.font.color.rgb = RGBColor(0, 0, 0)
    _set_docx_east_asia(run)
    meta = document.add_paragraph()
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta_run = meta.add_run(
        "智谱 AI 证据分析" if project.get("analysis_source") == "ai" else "本地结构分析"
    )
    meta_run.font.size = Pt(9)
    meta_run.font.color.rgb = RGBColor(95, 105, 100)
    _set_docx_east_asia(meta_run)

    heading = document.add_heading("摘要", level=1)
    _set_docx_east_asia(heading.runs[0])
    _add_docx_paragraph(document, review.get("abstract", ""))
    _add_docx_paragraph(document, f"关键词：{'；'.join(review.get('keywords', []))}", bold=True)

    heading = document.add_heading("1. 研究背景与问题", level=1)
    _set_docx_east_asia(heading.runs[0])
    for item in review.get("introduction", {}).get("background", []):
        _add_docx_paragraph(
            document,
            f"{item.get('text', '')} {_citation_numbers(project, item.get('source_ids', []))}".strip(),
        )
    _add_docx_paragraph(
        document,
        f"研究问题：{review.get('introduction', {}).get('research_question', '')}",
        bold=True,
    )
    _add_docx_paragraph(document, "理论依据", bold=True)
    for item in review.get("introduction", {}).get(
        "theoretical_rationale",
        review.get("introduction", {}).get("importance", []),
    ):
        _add_docx_paragraph(
            document,
            f"{item.get('text', '')} {_citation_numbers(project, item.get('source_ids', []))}".strip(),
        )
    _add_docx_paragraph(document, "现实意义", bold=True)
    for item in review.get("introduction", {}).get(
        "practical_rationale",
        review.get("introduction", {}).get("importance", []),
    ):
        _add_docx_paragraph(
            document,
            f"{item.get('text', '')} {_citation_numbers(project, item.get('source_ids', []))}".strip(),
        )

    heading = document.add_heading("2. 研究现状", level=1)
    _set_docx_east_asia(heading.runs[0])
    for index, item in enumerate(review.get("status", []), 1):
        sub = document.add_heading(f"2.{index} {item.get('theme', '')}", level=2)
        _set_docx_east_asia(sub.runs[0])
        _add_docx_paragraph(
            document,
            f"{item.get('summary', '')} {_citation_numbers(project, item.get('source_ids', []))}".strip(),
        )
        _add_docx_paragraph(document, f"研究方法：{'；'.join(item.get('methods', [])) or '未报告'}")

    heading = document.add_heading("3. 研究贡献与局限", level=1)
    _set_docx_east_asia(heading.runs[0])
    _add_docx_paragraph(document, "主要贡献", bold=True)
    for item in review.get("contributions", []):
        _add_docx_paragraph(
            document,
            f"• {item.get('text', '')} {_citation_numbers(project, item.get('source_ids', []))}".strip(),
        )
    _add_docx_paragraph(document, "研究局限", bold=True)
    for item in review.get("limitations", []):
        _add_docx_paragraph(
            document,
            f"• {item.get('text', '')} {_citation_numbers(project, item.get('source_ids', []))}".strip(),
        )

    heading = document.add_heading("4. 研究缺口、改进方向与解决方案", level=1)
    _set_docx_east_asia(heading.runs[0])
    for index, item in enumerate(review.get("directions", []), 1):
        sub = document.add_heading(f"4.{index} {item.get('problem', '')}", level=2)
        _set_docx_east_asia(sub.runs[0])
        _add_docx_paragraph(
            document,
            f"研究改进：{item.get('direction', '')} {_citation_numbers(project, item.get('source_ids', []))}".strip(),
        )
        _add_docx_paragraph(document, f"解决方案：{item.get('solution', '')}")

    heading = document.add_heading("5. 结论", level=1)
    _set_docx_east_asia(heading.runs[0])
    for item in review.get("conclusion", []):
        _add_docx_paragraph(
            document,
            f"{item.get('text', '')} {_citation_numbers(project, item.get('source_ids', []))}".strip(),
        )
    _add_docx_paragraph(document, "可检验假设", bold=True)
    for index, item in enumerate(review.get("hypotheses", []), 1):
        _add_docx_paragraph(
            document,
            f"{index}. {item.get('text', '')} {_citation_numbers(project, item.get('source_ids', []))}".strip(),
        )

    heading = document.add_heading("6. 证据矩阵", level=1)
    _set_docx_east_asia(heading.runs[0])
    matrix = project.get("matrix", [])
    if matrix:
        table = document.add_table(rows=1, cols=5)
        table.style = "Table Grid"
        headers = ["来源", "方法", "样本", "主要发现", "局限"]
        for index, text in enumerate(headers):
            table.rows[0].cells[index].text = text
        for row in matrix:
            cells = table.add_row().cells
            cells[0].text = row.get("citation", "")
            cells[1].text = row.get("method", "")
            cells[2].text = row.get("sample", "")
            cells[3].text = "；".join(row.get("findings", []))
            cells[4].text = "；".join(row.get("limitations", []))
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    for run in paragraph.runs:
                        run.font.size = Pt(9)
                        _set_docx_east_asia(run)

    heading = document.add_heading("7. 参考文献", level=1)
    _set_docx_east_asia(heading.runs[0])
    for item in review.get("references", []):
        _add_docx_paragraph(
            document,
            f"[{item.get('index')}] {item.get('authors', '')}. {item.get('title', '')}. "
            f"{item.get('venue') or '来源未提供'}, {item.get('year', '')}. "
            f"{item.get('doi') or item.get('url') or ''}".strip(),
            size=9,
        )
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def _docx_heading(document, text: str, level: int):
    heading = document.add_heading(text, level=level)
    for run in heading.runs:
        run.font.color.rgb = RGBColor(0, 0, 0)
        _set_docx_east_asia(run)
    return heading


def _set_docx_font(
    run,
    *,
    east_asia: str = "宋体",
    latin: str = "Times New Roman",
    size: float = 12,
    bold: bool = False,
) -> None:
    run.font.name = latin
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = RGBColor(0, 0, 0)
    run._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), east_asia)
    run._element.get_or_add_rPr().rFonts.set(qn("w:ascii"), latin)
    run._element.get_or_add_rPr().rFonts.set(qn("w:hAnsi"), latin)


def _configure_docx_styles(document) -> None:
    title_style = document.styles["Title"]
    title_style.font.name = "Times New Roman"
    title_style.font.size = Pt(20)
    title_style.font.bold = True
    title_style.font.underline = False
    title_style.font.color.rgb = RGBColor(0, 0, 0)
    title_style._element.rPr.rFonts.set(qn("w:eastAsia"), "黑体")
    title_style.paragraph_format.first_line_indent = Pt(0)
    title_style.paragraph_format.space_after = Pt(18)

    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(12)
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.first_line_indent = Pt(24)

    for level, size in ((1, 16), (2, 14), (3, 12)):
        style = document.styles[f"Heading {level}"]
        style.font.name = "Times New Roman"
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = RGBColor(0, 0, 0)
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "黑体")
        style.paragraph_format.first_line_indent = Pt(0)
        style.paragraph_format.keep_with_next = True
        style.paragraph_format.space_before = Pt(12 if level == 1 else 8)
        style.paragraph_format.space_after = Pt(10 if level == 1 else 6)
        style.paragraph_format.line_spacing = 1.25
        if level == 1:
            style.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER

    try:
        caption = document.styles["Caption"]
    except KeyError:
        caption = document.styles.add_style("Caption", WD_STYLE_TYPE.PARAGRAPH)
    caption.font.name = "Times New Roman"
    caption.font.size = Pt(10.5)
    caption.font.bold = False
    caption.font.color.rgb = RGBColor(0, 0, 0)
    caption._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    caption.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    caption.paragraph_format.first_line_indent = Pt(0)
    caption.paragraph_format.space_before = Pt(4)
    caption.paragraph_format.space_after = Pt(8)


def _humanize_internal_citations(text: str, project: dict[str, Any]) -> str:
    citation_by_id = {
        source["id"]: index + 1 for index, source in enumerate(project.get("sources", []))
    }

    def replace(match: re.Match[str]) -> str:
        source_id = match.group(1)
        return f"[{citation_by_id[source_id]}]" if source_id in citation_by_id else ""

    value = str(text or "").replace("**", "")
    value = re.sub(r"^#{1,6}\s*", "", value.strip())
    value = re.sub(r"\[([a-f0-9]{16,32})\]", replace, value, flags=re.I)
    value = re.sub(r"\s+([。，；：！？])", r"\1", value)
    return re.sub(r"[ \t]+", " ", value).strip()


def _add_word_body_paragraph(
    document,
    text: str,
    *,
    citation: str = "",
    indent: bool = True,
    project: dict[str, Any] | None = None,
):
    clean = _humanize_internal_citations(text, project or {})
    chunks = _split_long_academic_text(clean)
    if not chunks:
        return None
    paragraph = None
    for index, chunk in enumerate(chunks):
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        paragraph.paragraph_format.first_line_indent = Pt(24) if indent else Pt(0)
        paragraph.paragraph_format.line_spacing = 1.5
        paragraph.paragraph_format.space_after = Pt(4)
        paragraph.paragraph_format.widow_control = True
        content = chunk
        if index == len(chunks) - 1 and citation and not content.rstrip().endswith(citation):
            content = f"{content}{citation}"
        run = paragraph.add_run(content)
        _set_docx_font(run, size=12)
    return paragraph


def _add_bookmark(paragraph, name: str, bookmark_id: int) -> None:
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(bookmark_id))
    start.set(qn("w:name"), name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(bookmark_id))
    paragraph._p.insert(0, start)
    paragraph._p.append(end)


def _add_internal_hyperlink(paragraph, text: str, anchor: str) -> None:
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("w:anchor"), anchor)
    paragraph._p.append(hyperlink)
    run = paragraph.add_run(text)
    paragraph._p.remove(run._r)
    hyperlink.append(run._r)
    _set_docx_font(run, size=11)


def _add_simple_field(paragraph, instruction: str, result: str) -> None:
    run = paragraph.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {instruction} "
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = result
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.extend([begin, instr, separate, text, end])
    _set_docx_font(run, size=10.5)


def _add_toc_entry(document, text: str, anchor: str, level: int) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.first_line_indent = Pt(0)
    paragraph.paragraph_format.left_indent = Cm(0 if level == 1 else 0.75)
    paragraph.paragraph_format.space_after = Pt(3)
    paragraph.paragraph_format.tab_stops.add_tab_stop(
        Cm(15.4),
        WD_TAB_ALIGNMENT.RIGHT,
        WD_TAB_LEADER.DOTS,
    )
    _add_internal_hyperlink(paragraph, text, anchor)
    tab_run = paragraph.add_run("\t")
    _set_docx_font(tab_run, size=10.5)
    _add_simple_field(paragraph, f"PAGEREF {anchor} \\h", "1")


def _enable_update_fields(document) -> None:
    settings = document.settings.element
    update = OxmlElement("w:updateFields")
    update.set(qn("w:val"), "true")
    settings.append(update)


def _set_cell_shading(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shading = tc_pr.find(qn("w:shd"))
    if shading is None:
        shading = OxmlElement("w:shd")
        tc_pr.append(shading)
    shading.set(qn("w:fill"), fill)


def _set_table_borders(table, color: str = "D9D9D9") -> None:
    table_properties = table._tbl.tblPr
    borders = table_properties.first_child_found_in("w:tblBorders")
    if borders is None:
        borders = OxmlElement("w:tblBorders")
        table_properties.append(borders)
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = borders.find(qn(f"w:{edge}"))
        if element is None:
            element = OxmlElement(f"w:{edge}")
            borders.append(element)
        element.set(qn("w:val"), "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:space"), "0")
        element.set(qn("w:color"), color)


def _set_cell_margins(cell, top: int = 90, start: int = 120, bottom: int = 90, end: int = 120) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    margins = tc_pr.first_child_found_in("w:tcMar")
    if margins is None:
        margins = OxmlElement("w:tcMar")
        tc_pr.append(margins)
    for edge, value in (("top", top), ("left", start), ("bottom", bottom), ("right", end)):
        node = margins.find(qn(f"w:{edge}"))
        if node is None:
            node = OxmlElement(f"w:{edge}")
            margins.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def _format_word_table(
    document,
    headers: list[str],
    rows: list[list[str]],
    widths: list[float],
) -> Any:
    table = document.add_table(rows=1, cols=len(headers))
    table.autofit = False
    table.style = "Table Grid"
    _set_table_borders(table)
    header_row = table.rows[0]
    tr_pr = header_row._tr.get_or_add_trPr()
    repeat = OxmlElement("w:tblHeader")
    repeat.set(qn("w:val"), "true")
    tr_pr.append(repeat)
    for index, text in enumerate(headers):
        cell = header_row.cells[index]
        cell.width = Cm(widths[index])
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
        _set_cell_shading(cell, "1F4E78")
        _set_cell_margins(cell)
        paragraph = cell.paragraphs[0]
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.first_line_indent = Pt(0)
        run = paragraph.add_run(text)
        _set_docx_font(run, east_asia="黑体", size=9.5, bold=True)
        run.font.color.rgb = RGBColor(255, 255, 255)
    for row_index, values in enumerate(rows):
        row = table.add_row()
        tr_pr = row._tr.get_or_add_trPr()
        cant_split = OxmlElement("w:cantSplit")
        tr_pr.append(cant_split)
        for index, value in enumerate(values):
            cell = row.cells[index]
            cell.width = Cm(widths[index])
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            _set_cell_margins(cell)
            if row_index % 2 == 1:
                _set_cell_shading(cell, "EEF5FA")
            paragraph = cell.paragraphs[0]
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER if index < 3 else WD_ALIGN_PARAGRAPH.LEFT
            paragraph.paragraph_format.first_line_indent = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.25
            paragraph.paragraph_format.space_after = Pt(0)
            run = paragraph.add_run(str(value))
            _set_docx_font(run, size=9)
    return table


def _add_caption(document, text: str, keep_with_next: bool = False):
    paragraph = document.add_paragraph(style="Caption")
    paragraph.paragraph_format.keep_with_next = keep_with_next
    paragraph.paragraph_format.first_line_indent = Pt(0)
    run = paragraph.add_run(text)
    _set_docx_font(run, size=10.5, bold=True)
    return paragraph


def _evidence_chart_png(project: dict[str, Any]) -> io.BytesIO | None:
    import textwrap

    from PIL import Image, ImageDraw, ImageFont

    sources = project.get("sources", [])
    if not sources:
        return None
    width, height = 1800, 900
    image = Image.new("RGB", (width, height), "#FFFFFF")
    draw = ImageDraw.Draw(image)
    regular_path = Path(r"C:\Windows\Fonts\msyh.ttc")
    bold_path = Path(r"C:\Windows\Fonts\msyhbd.ttc")
    regular = ImageFont.truetype(str(regular_path), 28) if regular_path.exists() else ImageFont.load_default()
    small = ImageFont.truetype(str(regular_path), 22) if regular_path.exists() else regular
    bold = ImageFont.truetype(str(bold_path), 34) if bold_path.exists() else regular
    draw.text((70, 48), "纳入研究的方法分布与证据覆盖", font=bold, fill="#111415")

    methods = Counter(str(source.get("method") or "未报告") for source in sources)
    method_items = methods.most_common(7)
    max_method = max((count for _, count in method_items), default=1)
    draw.text((70, 125), "研究方法分布", font=bold, fill="#203743")
    bar_left, bar_top, bar_width = 330, 175, 420
    for index, (label, count) in enumerate(method_items):
        y = bar_top + index * 88
        wrapped_label = "\n".join(textwrap.wrap(label, width=22)[:2])
        draw.multiline_text((70, y + 2), wrapped_label, font=small, fill="#43555E", spacing=2)
        draw.rounded_rectangle(
            (bar_left, y, bar_left + bar_width, y + 44),
            radius=14,
            fill="#E7F0F5",
        )
        actual = max(22, int(bar_width * count / max_method))
        draw.rounded_rectangle(
            (bar_left, y, bar_left + actual, y + 44),
            radius=14,
            fill="#78A9C9" if index else "#DDFE29",
        )
        draw.text((bar_left + actual + 16, y + 7), str(count), font=small, fill="#203743")

    draw.text((930, 125), "各纳入研究的证据元素数量", font=bold, fill="#203743")
    row_top = 180
    for index, source in enumerate(sources[:8]):
        y = row_top + index * 78
        findings = min(len(source.get("findings", [])), 5)
        limitations = min(len(source.get("limitations", [])), 4)
        draw.text((930, y + 12), f"[{index + 1}]", font=small, fill="#43555E")
        x = 1000
        for _ in range(findings):
            draw.rounded_rectangle((x, y, x + 56, y + 44), radius=10, fill="#7AA9C8")
            x += 64
        for _ in range(limitations):
            draw.rounded_rectangle((x, y, x + 56, y + 44), radius=10, fill="#24445A")
            x += 64
        draw.text((x + 10, y + 10), source.get("title", "")[:18], font=small, fill="#43555E")
    draw.rounded_rectangle((930, 805, 990, 837), radius=8, fill="#7AA9C8")
    draw.text((1002, 804), "主要发现", font=small, fill="#43555E")
    draw.rounded_rectangle((1170, 805, 1230, 837), radius=8, fill="#24445A")
    draw.text((1242, 804), "研究局限", font=small, fill="#43555E")
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    output.seek(0)
    return output


def _manuscript_docx(project: dict[str, Any]) -> bytes:
    if Document is None:
        raise RuntimeError("Word export requires python-docx")
    manuscript = project.get("manuscript") or {}
    if not manuscript:
        raise RuntimeError("Generate the formal manuscript before export")

    document = Document()
    _configure_docx_styles(document)
    title_zh = _clean_manuscript_title(
        manuscript.get("title_zh"),
        project.get("title") or project.get("question") or "研究主题",
    )
    title_en = _clean_manuscript_title(
        manuscript.get("title_en"),
        project.get("title") or project.get("question") or "Research topic",
    )
    document.core_properties.title = title_zh
    document.core_properties.subject = "结构化证据综述"
    document.core_properties.author = "MindPile Research Assistant"

    section = document.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(2.8)
    section.right_margin = Cm(2.8)
    section.header_distance = Cm(1.4)
    section.footer_distance = Cm(1.3)

    footer_paragraph = section.footer.paragraphs[0]
    footer_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer_paragraph.paragraph_format.first_line_indent = Pt(0)
    _add_simple_field(footer_paragraph, "PAGE", "1")

    outline = _structured_chapter_outline(manuscript.get("language", "zh"))
    toc_entries: list[tuple[str, str, int]] = [
        ("中文摘要", "mp_abstract_zh", 1),
        ("Abstract", "mp_abstract_en", 1),
    ]
    for chapter in outline:
        toc_entries.append(
            (
                f"{chapter['number']}  {chapter['title']}",
                f"mp_chapter_{chapter['number'].replace('.', '_')}",
                1,
            )
        )
        for subsection in chapter.get("subsections", []):
            toc_entries.append(
                (
                    f"{subsection['number']}  {subsection['title']}",
                    f"mp_section_{subsection['number'].replace('.', '_')}",
                    2,
                )
            )
    toc_entries.extend(
        [
            ("参考文献", "mp_references", 1),
            ("附录 A  纳入研究证据矩阵", "mp_appendix_a", 1),
        ]
    )
    bookmark_ids = {anchor: index + 1 for index, (_, anchor, _) in enumerate(toc_entries)}

    for _ in range(4):
        document.add_paragraph()
    title = document.add_paragraph(style="Title")
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title.paragraph_format.first_line_indent = Pt(0)
    run = title.add_run(title_zh)
    _set_docx_font(run, east_asia="黑体", size=20, bold=True)
    english_title = document.add_paragraph()
    english_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    english_title.paragraph_format.first_line_indent = Pt(0)
    run = english_title.add_run(title_en)
    _set_docx_font(run, east_asia="宋体", latin="Times New Roman", size=13)
    document.add_page_break()

    abstract_zh = _docx_heading(document, "中文摘要", 1)
    _add_bookmark(abstract_zh, "mp_abstract_zh", bookmark_ids["mp_abstract_zh"])
    _add_word_body_paragraph(
        document,
        manuscript.get("abstract_zh", ""),
        project=project,
    )
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.first_line_indent = Pt(0)
    run = paragraph.add_run(f"关键词：{'；'.join(manuscript.get('keywords_zh', []))}")
    _set_docx_font(run, size=11, bold=True)
    document.add_page_break()

    abstract_en = _docx_heading(document, "Abstract", 1)
    _add_bookmark(abstract_en, "mp_abstract_en", bookmark_ids["mp_abstract_en"])
    _add_word_body_paragraph(
        document,
        manuscript.get("abstract_en", ""),
        indent=False,
        project=project,
    )
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.first_line_indent = Pt(0)
    run = paragraph.add_run(f"Keywords: {'; '.join(manuscript.get('keywords_en', []))}")
    _set_docx_font(run, size=11, bold=True)
    document.add_page_break()

    toc_heading = _docx_heading(document, "目录", 1)
    toc_heading.paragraph_format.page_break_before = False
    for text, anchor, level in toc_entries:
        _add_toc_entry(document, text, anchor, level)
    _enable_update_fields(document)
    document.add_page_break()

    matrix = manuscript.get("matrix") or project.get("matrix") or []
    directions = (project.get("review") or {}).get("directions", [])
    chart_used = False
    table_one_used = False
    table_two_used = False

    for chapter in manuscript.get("sections", []):
        chapter_anchor = f"mp_chapter_{str(chapter.get('number', '')).replace('.', '_')}"
        heading = _docx_heading(
            document,
            f"{chapter.get('number', '')}  {chapter.get('title', '')}".strip(),
            1,
        )
        heading.paragraph_format.page_break_before = True
        _add_bookmark(heading, chapter_anchor, bookmark_ids[chapter_anchor])
        for subsection in chapter.get("subsections", []):
            subsection_number = str(subsection.get("number", ""))
            subsection_anchor = f"mp_section_{subsection_number.replace('.', '_')}"
            subheading = _docx_heading(
                document,
                f"{subsection_number}  {subsection.get('title', '')}".strip(),
                2,
            )
            _add_bookmark(subheading, subsection_anchor, bookmark_ids[subsection_anchor])
            for paragraph in subsection.get("paragraphs", []):
                refs = _citation_numbers(project, paragraph.get("source_ids", []))
                _add_word_body_paragraph(
                    document,
                    paragraph.get("text", ""),
                    citation=refs,
                    project=project,
                )
            if subsection_number == "3.2" and not chart_used:
                chart = _evidence_chart_png(project)
                if chart:
                    image_paragraph = document.add_paragraph()
                    image_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    image_paragraph.paragraph_format.first_line_indent = Pt(0)
                    image_paragraph.paragraph_format.keep_with_next = True
                    image_paragraph.add_run().add_picture(chart, width=Cm(15.2))
                    _add_caption(document, "图 1  纳入研究的方法分布与证据覆盖")
                    chart_used = True
            if subsection_number == "3.3" and matrix and not table_one_used:
                _add_caption(document, "表 1  纳入文献横向比较", keep_with_next=True)
                rows = [
                    [
                        row.get("citation", f"[{index + 1}]"),
                        row.get("method", "未报告"),
                        row.get("sample", "未报告"),
                        "；".join(row.get("findings", [])[:2]) or "未报告",
                        "；".join(row.get("limitations", [])[:2]) or "未报告",
                    ]
                    for index, row in enumerate(matrix)
                ]
                _format_word_table(
                    document,
                    ["文献编号", "研究方法", "样本/分析对象", "主要发现", "研究局限"],
                    rows,
                    [2.2, 3.3, 2.2, 4.5, 3.2],
                )
                table_one_used = True
        if chapter.get("number") == "4" and directions and not table_two_used:
            _add_caption(document, "表 2  研究缺口与未来验证路径", keep_with_next=True)
            rows = [
                [
                    item.get("problem", ""),
                    _citation_numbers(project, item.get("source_ids", [])) or "—",
                    "；".join(
                        part
                        for part in (
                            str(item.get("direction", "")).strip(),
                            str(item.get("solution", "")).strip(),
                        )
                        if part
                    ),
                ]
                for item in directions
            ]
            _format_word_table(
                document,
                ["研究缺口", "证据依据", "未来验证路径"],
                rows,
                [4.0, 3.0, 8.4],
            )
            table_two_used = True
        if chapter.get("number") == "6":
            for paragraph in chapter.get("paragraphs", []):
                refs = _citation_numbers(project, paragraph.get("source_ids", []))
                _add_word_body_paragraph(
                    document,
                    paragraph.get("text", ""),
                    citation=refs,
                    project=project,
                )

    references_heading = _docx_heading(document, "参考文献", 1)
    references_heading.paragraph_format.page_break_before = True
    _add_bookmark(references_heading, "mp_references", bookmark_ids["mp_references"])
    for item in manuscript.get("references", []):
        paragraph = document.add_paragraph()
        paragraph.paragraph_format.first_line_indent = Pt(-21)
        paragraph.paragraph_format.left_indent = Pt(21)
        paragraph.paragraph_format.line_spacing = 1.25
        paragraph.paragraph_format.space_after = Pt(4)
        run = paragraph.add_run(_format_gbt_reference(item))
        _set_docx_font(run, size=9.5)

    appendix_heading = _docx_heading(document, "附录 A  纳入研究证据矩阵", 1)
    appendix_heading.paragraph_format.page_break_before = True
    _add_bookmark(appendix_heading, "mp_appendix_a", bookmark_ids["mp_appendix_a"])
    if matrix:
        _add_caption(document, "表 A1  纳入研究证据矩阵", keep_with_next=True)
        rows = [
            [
                row.get("citation", f"[{index + 1}]"),
                row.get("method", "未报告"),
                row.get("sample", "未报告"),
                "；".join(row.get("findings", [])) or "未报告",
                "；".join(row.get("limitations", [])) or "未报告",
            ]
            for index, row in enumerate(matrix)
        ]
        _format_word_table(
            document,
            ["文献编号", "研究方法", "样本/分析对象", "主要发现", "研究局限"],
            rows,
            [2.1, 3.2, 2.1, 5.0, 3.0],
        )
    output = io.BytesIO()
    document.save(output)
    return output.getvalue()


def _manuscript_pdf(project: dict[str, Any]) -> bytes:
    manuscript = project.get("manuscript") or {}
    if not manuscript:
        raise RuntimeError("Generate the formal manuscript before export")
    output = io.BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        rightMargin=22 * mm,
        leftMargin=22 * mm,
        topMargin=20 * mm,
        bottomMargin=20 * mm,
        title=manuscript.get("title_zh") or project.get("title", ""),
        author="MindPile Research Assistant",
    )
    styles = getSampleStyleSheet()
    styles.add(
        ParagraphStyle(
            "ResearchTitle",
            parent=styles["Title"],
            fontName=PDF_FONT,
            fontSize=20,
            leading=28,
            alignment=TA_CENTER,
            textColor=colors.black,
        )
    )
    styles.add(
        ParagraphStyle(
            "ResearchBody",
            parent=styles["BodyText"],
            fontName=PDF_FONT,
            fontSize=10.5,
            leading=18,
            alignment=TA_LEFT,
            textColor=colors.black,
            spaceAfter=7,
        )
    )
    styles.add(
        ParagraphStyle(
            "ResearchH1",
            parent=styles["Heading1"],
            fontName=PDF_FONT,
            fontSize=15,
            leading=22,
            textColor=colors.black,
            spaceBefore=12,
            spaceAfter=8,
        )
    )
    styles.add(
        ParagraphStyle(
            "ResearchSmall",
            parent=styles["BodyText"],
            fontName=PDF_FONT,
            fontSize=8.5,
            leading=13,
            textColor=colors.black,
            spaceAfter=4,
        )
    )

    def safe_pdf(value: Any) -> str:
        from xml.sax.saxutils import escape

        return escape(str(value or "")).replace("\n", "<br/>")

    def footer(canvas, document):
        canvas.saveState()
        canvas.setFont(PDF_FONT, 8)
        canvas.setFillColor(colors.black)
        canvas.drawString(22 * mm, 11 * mm, manuscript.get("title_zh") or "")
        canvas.drawRightString(A4[0] - 22 * mm, 11 * mm, f"第 {document.page} 页")
        canvas.restoreState()

    story = [
        Spacer(1, 58 * mm),
        Paragraph(safe_pdf(manuscript.get("title_zh")), styles["ResearchTitle"]),
        Spacer(1, 5 * mm),
        Paragraph(safe_pdf(manuscript.get("title_en")), styles["ResearchBody"]),
        Spacer(1, 5 * mm),
        Paragraph("文献综述", styles["ResearchTitle"]),
        Spacer(1, 10 * mm),
        Paragraph(
            f"{datetime.now().strftime('%Y-%m-%d')} · 约 {manuscript.get('character_count', 0)} 字",
            styles["ResearchBody"],
        ),
        PageBreak(),
        Paragraph("中文摘要", styles["ResearchH1"]),
        Paragraph(safe_pdf(manuscript.get("abstract_zh")), styles["ResearchBody"]),
        Paragraph(
            safe_pdf(f"关键词：{'；'.join(manuscript.get('keywords_zh', []))}"),
            styles["ResearchBody"],
        ),
        Paragraph("Abstract", styles["ResearchH1"]),
        Paragraph(safe_pdf(manuscript.get("abstract_en")), styles["ResearchBody"]),
        Paragraph(
            safe_pdf(f"Keywords: {'; '.join(manuscript.get('keywords_en', []))}"),
            styles["ResearchBody"],
        ),
        Paragraph("目录", styles["ResearchH1"]),
    ]
    for item in manuscript.get("sections", []):
        story.append(
            Paragraph(
                safe_pdf(f"{item.get('number', '')}  {item.get('title', '')}"),
                styles["ResearchBody"],
            )
        )
    story.append(Paragraph("参考文献", styles["ResearchBody"]))
    story.append(PageBreak())
    for item in manuscript.get("sections", []):
        story.append(
            Paragraph(
                safe_pdf(f"{item.get('number', '')} {item.get('title', '')}"),
                styles["ResearchH1"],
            )
        )
        for paragraph in item.get("paragraphs", []):
            refs = _citation_numbers(project, paragraph.get("source_ids", []))
            story.append(
                Paragraph(
                    safe_pdf(f"{paragraph.get('text', '')} {refs}".strip()),
                    styles["ResearchBody"],
                )
            )
    story.append(Paragraph("附录：证据矩阵", styles["ResearchH1"]))
    matrix_data = [
        [
            Paragraph("来源", styles["ResearchSmall"]),
            Paragraph("方法", styles["ResearchSmall"]),
            Paragraph("样本", styles["ResearchSmall"]),
            Paragraph("主要发现", styles["ResearchSmall"]),
            Paragraph("局限", styles["ResearchSmall"]),
        ]
    ]
    for row in manuscript.get("matrix", []):
        matrix_data.append(
            [
                Paragraph(safe_pdf(row.get("citation", "")), styles["ResearchSmall"]),
                Paragraph(safe_pdf(row.get("method", "")), styles["ResearchSmall"]),
                Paragraph(safe_pdf(row.get("sample", "")), styles["ResearchSmall"]),
                Paragraph(safe_pdf("；".join(row.get("findings", []))), styles["ResearchSmall"]),
                Paragraph(safe_pdf("；".join(row.get("limitations", []))), styles["ResearchSmall"]),
            ]
        )
    table = Table(matrix_data, colWidths=[22 * mm, 30 * mm, 18 * mm, 50 * mm, 40 * mm])
    table.setStyle(
        TableStyle(
            [
                ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(table)
    story.append(Paragraph("参考文献", styles["ResearchH1"]))
    for item in manuscript.get("references", []):
        story.append(
            Paragraph(
                safe_pdf(
                    f"[{item.get('index')}] {item.get('authors', '')}. {item.get('title', '')}. "
                    f"{item.get('venue') or '来源未提供'}, {item.get('year', '')}. "
                    f"{item.get('doi') or item.get('url') or ''}".strip()
                ),
                styles["ResearchSmall"],
            )
        )
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return output.getvalue()


@router.get("/research/export/{project_id}")
def export_research_review(request: Request, project_id: str, format: str = "docx"):
    try:
        project = _load_project(project_id, _owner_id(request))
    except (ValueError, KeyError):
        return Response("Research project not found", status_code=404)
    export_format = str(format).lower()
    if not project.get("manuscript"):
        return Response("Generate the formal manuscript first", status_code=409)
    if export_format in {"md", "markdown"}:
        content = _review_markdown(project)
        media_type = "text/markdown; charset=utf-8"
        filename = "research_review.md"
    elif export_format == "pdf":
        content = _manuscript_pdf(project)
        media_type = "application/pdf"
        filename = "research_review.pdf"
    else:
        try:
            content = _manuscript_docx(project)
        except RuntimeError as exc:
            return Response(str(exc), status_code=503)
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        filename = "research_review.docx"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
