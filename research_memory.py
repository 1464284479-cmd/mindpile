# -*- coding: utf-8 -*-
"""Structured, source-grounded memory for the research assistant."""

from __future__ import annotations

import hashlib
import re
from typing import Any

import memory_assistant


POSITIVE_TERMS = (
    "提高", "改善", "增强", "优于", "显著", "支持", "有效", "正向",
    "increase", "improve", "better", "effective", "significant", "support",
)
NEGATIVE_TERMS = (
    "没有显著", "无显著", "未发现", "无效", "降低", "削弱", "相反", "冲突",
    "no significant", "not significant", "no effect", "reduce", "weaken", "contradict",
)


def _clip(value: Any, limit: int = 240) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip("，。；;,. ") + "…"


def _tokens(value: Any) -> set[str]:
    text = str(value or "").lower()
    words = set(re.findall(r"[a-z0-9_]{3,}", text))
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", text))
    words.update(chinese[index : index + 2] for index in range(max(0, len(chinese) - 1)))
    return words


def _unique(items: list[Any], limit: int = 8) -> list[str]:
    result = []
    seen = set()
    for item in items:
        text = _clip(item, 260)
        key = re.sub(r"\s+", "", text).lower()
        if not text or key in seen:
            continue
        seen.add(key)
        result.append(text)
        if len(result) >= limit:
            break
    return result


def source_digest(project: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    title = _clip(source.get("title") or "未命名文献", 180)
    doi = _clip(source.get("doi") or "", 120)
    normalized_title = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", title.lower())
    fingerprint_source = doi.lower() if doi else normalized_title
    fingerprint = hashlib.sha1(fingerprint_source.encode("utf-8")).hexdigest()[:20]
    return {
        "fingerprint": fingerprint,
        "title": title,
        "authors": _clip(source.get("authors") or "", 160),
        "year": _clip(source.get("year") or "", 16),
        "venue": _clip(source.get("venue") or "", 120),
        "doi": doi,
        "question": _clip(
            source.get("research_question")
            or project.get("question")
            or source.get("title")
            or "",
            260,
        ),
        "method": _clip(source.get("method") or "未报告", 80),
        "sample": _clip(source.get("sample_text") or "未报告", 100),
        "theory": _clip(source.get("theory") or "", 220),
        "keywords": _unique(list(source.get("keywords") or []), 8),
        "findings": _unique(list(source.get("findings") or []), 4),
        "contributions": _unique(list(source.get("contributions") or []), 3),
        "limitations": _unique(list(source.get("limitations") or []), 3),
        "future_directions": _unique(list(source.get("future_directions") or []), 3),
        "source_id": str(source.get("id") or ""),
        "project_id": str(project.get("id") or ""),
    }


def memory_content(digest: dict[str, Any]) -> str:
    def line(label: str, values: list[str] | str) -> str:
        value = values if isinstance(values, str) else "；".join(values)
        return f"{label}：{value}" if value else ""

    lines = [
        line("文献", digest["title"]),
        line("作者与年份", " · ".join(item for item in (digest["authors"], digest["year"]) if item)),
        line("研究问题", digest["question"]),
        line("方法", digest["method"]),
        line("样本", digest["sample"]),
        line("理论基础", digest["theory"]),
        line("主要发现", digest["findings"]),
        line("主要贡献", digest["contributions"]),
        line("研究局限", digest["limitations"]),
        line("未来方向", digest["future_directions"]),
        line("关键词", "、".join(digest["keywords"])),
        line("DOI", digest["doi"]),
    ]
    return "\n".join(item for item in lines if item and not item.endswith("："))


def save_source_memory(
    user_id: int,
    project: dict[str, Any],
    source: dict[str, Any],
) -> dict[str, Any] | None:
    if not user_id:
        return None
    digest = source_digest(project, source)
    return memory_assistant.save_memory(
        user_id,
        memory_content(digest),
        memory_id=f"research_source_{digest['fingerprint']}",
        kind="research_source",
        category="research",
        module="research",
        title=f"文献｜{_clip(digest['title'], 54)}",
        source_type="research_source",
        source_id=f"{project.get('id', '')}:{source.get('id', '')}",
        confidence=0.9 if source.get("grounding") == "ai" else 0.78,
        importance=0.78,
        practice_scope=False,
    )


def ensure_source_memories(user_id: int, project: dict[str, Any]) -> bool:
    if not user_id:
        return False
    changed = False
    for source in project.get("sources", []):
        if source.get("memory_id"):
            continue
        memory = save_source_memory(user_id, project, source)
        if memory:
            source["memory_id"] = memory["id"]
            changed = True
    return changed


def _relation(feature_text: str, method: str, memory: dict[str, Any]) -> tuple[str, float, str]:
    content = str(memory.get("content") or "")
    overlap = _tokens(feature_text) & _tokens(content)
    score = len(overlap)
    source_positive = any(term in feature_text.lower() for term in POSITIVE_TERMS)
    source_negative = any(term in feature_text.lower() for term in NEGATIVE_TERMS)
    memory_positive = any(term in content.lower() for term in POSITIVE_TERMS)
    memory_negative = any(term in content.lower() for term in NEGATIVE_TERMS)
    if (source_positive and memory_negative) or (source_negative and memory_positive):
        return "conflict", score + 3.0, "结论方向可能不一致"
    method_terms = [
        item.strip()
        for item in re.split(r"[；;、,，]+", method or "")
        if item.strip() and item.strip() != "未报告"
    ]
    method_families = ("实验", "实证", "调查", "问卷", "案例", "访谈", "纵向", "综述", "元分析")
    if any(item in content for item in method_terms) or any(
        item in method and item in content for item in method_families
    ):
        return "method", score + 1.5, "方法或研究设计可比较"
    if score >= 2:
        return "support", score, "主题与证据线索相近"
    return "related", score, "研究主题相关"


def related_memories(
    user_id: int,
    project: dict[str, Any],
    source: dict[str, Any] | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    if not user_id:
        return []
    digest = source_digest(project, source or {})
    feature_text = " ".join(
        [
            digest["title"],
            digest["question"],
            digest["method"],
            digest["theory"],
            *digest["keywords"],
            *digest["findings"],
            *digest["limitations"],
        ]
    )
    project_prefix = f"{project.get('id', '')}:"
    records = memory_assistant.list_memories(
        user_id,
        limit=240,
        category="research",
        status="active",
    )
    ranked = []
    for record in records:
        if str(record.get("source_id", "")).startswith(project_prefix):
            continue
        relation, score, reason = _relation(feature_text, digest["method"], record)
        if score < 2 and relation not in {"conflict", "method"}:
            continue
        ranked.append(
            {
                "id": record["id"],
                "title": record["title"],
                "content": _clip(record["content"], 420),
                "relation": relation,
                "reason": reason,
                "score": round(score, 2),
                "created_at": record.get("created_at", ""),
            }
        )
    ranked.sort(key=lambda item: item["score"], reverse=True)
    return ranked[: max(1, min(limit, 12))]


def briefing(user_id: int, project: dict[str, Any], source: dict[str, Any] | None = None) -> dict[str, Any]:
    brief_source = source
    if brief_source is None:
        sources = project.get("sources") or []
        brief_source = {
            "title": project.get("title", ""),
            "research_question": project.get("question", ""),
            "method": "；".join(_unique([item.get("method", "") for item in sources], 6)),
            "findings": _unique(
                [finding for item in sources for finding in item.get("findings", [])],
                10,
            ),
            "limitations": _unique(
                [item for source_item in sources for item in source_item.get("limitations", [])],
                8,
            ),
            "keywords": _unique(
                [keyword for item in sources for keyword in item.get("keywords", [])],
                12,
            ),
            "theory": "；".join(_unique([item.get("theory", "") for item in sources], 6)),
        }
    related = related_memories(user_id, project, brief_source)
    conflicts = [item for item in related if item["relation"] == "conflict"]
    methods = [item for item in related if item["relation"] == "method"]
    supports = [item for item in related if item["relation"] == "support"]
    return {
        "counts": {
            "related": len(related),
            "conflicts": len(conflicts),
            "methods": len(methods),
            "supports": len(supports),
            "gaps": len(project.get("gaps") or []),
        },
        "related": related,
        "conflicts": conflicts[:3],
        "methods": methods[:3],
        "supports": supports[:3],
        "gaps": (project.get("gaps") or [])[:3],
    }


def memory_impact(user_id: int, project: dict[str, Any]) -> dict[str, Any]:
    sources = project.get("sources") or []
    if not user_id or not sources:
        return {
            "counts": {"new": 0, "reinforced": 0, "conflicts": 0, "methods": 0},
            "new": [],
            "reinforced": [],
            "conflicts": [],
            "methods": [],
            "boundaries": [],
        }
    combined = {
        "id": "",
        "title": project.get("title", ""),
        "research_question": project.get("question", ""),
        "method": "；".join(_unique([item.get("method", "") for item in sources], 4)),
        "keywords": _unique([kw for item in sources for kw in item.get("keywords", [])], 12),
        "findings": _unique([finding for item in sources for finding in item.get("findings", [])], 8),
        "limitations": _unique([item for source in sources for item in source.get("limitations", [])], 6),
        "theory": "；".join(_unique([item.get("theory", "") for item in sources], 4)),
    }
    related = related_memories(user_id, project, combined, limit=12)
    related_tokens = _tokens(" ".join(item["content"] for item in related))
    new_claims = []
    reinforced = []
    for claim in combined["findings"][:6]:
        overlap = _tokens(claim) & related_tokens
        target = reinforced if len(overlap) >= 2 else new_claims
        target.append(
            {
                "text": claim,
                "matched_terms": sorted(overlap)[:5],
            }
        )
    conflicts = [item for item in related if item["relation"] == "conflict"]
    methods = [item for item in related if item["relation"] == "method"]
    return {
        "counts": {
            "new": len(new_claims),
            "reinforced": len(reinforced),
            "conflicts": len(conflicts),
            "methods": len(methods),
        },
        "new": new_claims[:4],
        "reinforced": reinforced[:4],
        "conflicts": conflicts[:3],
        "methods": methods[:3],
        "boundaries": combined["limitations"][:4],
    }


def save_project_memory(
    user_id: int,
    project: dict[str, Any],
) -> dict[str, Any] | None:
    if not user_id:
        return None
    project_id = str(project.get("id") or "")
    if not project_id:
        return None
    review = project.get("review") or {}
    synthesis = project.get("synthesis") or {}
    conclusion = synthesis.get("summary") or ""
    if not conclusion:
        conclusion_items = review.get("conclusion") or []
        conclusion = " ".join(str(item.get("text") or "") for item in conclusion_items if isinstance(item, dict))
    gaps = [
        f"{item.get('title', '研究缺口')}：{item.get('question', '')}"
        for item in (project.get("gaps") or [])[:4]
    ]
    methods = _unique([item.get("method", "") for item in project.get("sources", [])], 6)
    content = "\n".join(
        item
        for item in [
            f"研究项目：{_clip(project.get('title') or '未命名项目', 120)}",
            f"研究问题：{_clip(project.get('question') or '', 260)}",
            f"纳入来源：{len(project.get('sources') or [])} 篇",
            f"研究方法：{'、'.join(methods)}" if methods else "",
            f"综合判断：{_clip(conclusion, 500)}" if conclusion else "",
            f"当前缺口：{'；'.join(_unique(gaps, 4))}" if gaps else "",
        ]
        if item
    )
    memory_id = "research_project_" + hashlib.sha1(project_id.encode("utf-8")).hexdigest()[:20]
    return memory_assistant.save_memory(
        user_id,
        content,
        memory_id=memory_id,
        kind="research_synthesis",
        category="research",
        module="research",
        title=f"研究项目｜{_clip(project.get('title') or '未命名项目', 48)}",
        source_type="research_project",
        source_id=project_id,
        confidence=0.82 if project.get("analysis_source") == "ai" else 0.72,
        importance=0.86,
        practice_scope=True,
    )
