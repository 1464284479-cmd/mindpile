# -*- coding: utf-8 -*-
"""Persistent, referenceable data-analysis memory."""

from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any

import app_db
import memory_assistant


def _clip(value: Any, limit: int = 220) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip("，。；;,. ") + "…"


def _tokens(value: Any) -> set[str]:
    text = str(value or "").lower()
    words = set(re.findall(r"[a-z0-9_]{2,}", text))
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", text))
    words.update(chinese[index : index + 2] for index in range(max(0, len(chinese) - 1)))
    return words


def _analysis_title(question: str, spec: dict[str, Any]) -> str:
    title = str(spec.get("title") or question or "数据分析").strip()
    return _clip(title, 88)


def _method_label(result: dict[str, Any]) -> str:
    visualization = result.get("visualization") or {}
    if visualization.get("method"):
        return str(visualization["method"])
    spec = result.get("spec") or {}
    if spec.get("aggregation") == "avg":
        return "分组平均值"
    return f"分组{spec.get('type', 'bar')}图"


def _number_text(value: Any) -> str:
    if isinstance(value, bool) or value is None:
        return ""
    if not isinstance(value, (int, float)):
        return str(value)
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.4f}".rstrip("0").rstrip(".")


def analysis_metrics(analysis: dict[str, Any], lang: str = "zh") -> dict[str, Any]:
    """Extract a compact, comparison-ready metric from a saved analysis."""
    snapshot = analysis.get("snapshot") or {}
    visualization = snapshot.get("visualization") or {}
    quality = analysis.get("quality") or {}
    metric_label = "核心结果" if lang == "zh" else "Key result"
    metric_value = ""
    boundary = ""

    chart_type = visualization.get("type")
    if chart_type == "box":
        groups = visualization.get("groups") or []
        if groups:
            top = max(groups, key=lambda item: float(item.get("median") or 0))
            metric_label = "最高中位数" if lang == "zh" else "Highest median"
            metric_value = f"{top.get('label', '')} · {_number_text(top.get('median'))} (n={top.get('count', 0)})"
            boundary = "组间分布不等于因果差异" if lang == "zh" else "Distribution does not prove causality"
    elif chart_type == "scatter":
        correlation = visualization.get("correlation")
        if correlation is not None:
            metric_label = "相关系数" if lang == "zh" else "Correlation"
            metric_value = f"Pearson r={_number_text(correlation)}"
            boundary = "线性相关不代表因果" if lang == "zh" else "Linear association is not causation"
    elif chart_type == "heatmap":
        labels = visualization.get("labels") or []
        matrix = visualization.get("matrix") or []
        candidates = [
            (abs(matrix[row][column]), row, column, matrix[row][column])
            for row in range(len(labels))
            for column in range(row + 1, len(labels))
            if row < len(matrix)
            and column < len(matrix[row])
            and isinstance(matrix[row][column], (int, float))
        ]
        if candidates:
            _, row, column, value = max(candidates)
            metric_label = "最强相关" if lang == "zh" else "Strongest correlation"
            metric_value = f"{labels[row]} / {labels[column]} · r={_number_text(value)}"
            boundary = "相关矩阵不能单独证明因果" if lang == "zh" else "Correlation does not establish causation"
    if not metric_value:
        points = snapshot.get("points") or []
        numeric_points = [
            item for item in points if isinstance(item.get("value"), (int, float))
        ]
        if numeric_points:
            top = max(numeric_points, key=lambda item: float(item.get("value") or 0))
            metric_label = "最高汇总值" if lang == "zh" else "Highest aggregate"
            metric_value = (
                f"{top.get('label', '')} · {_number_text(top.get('value'))}"
                f" (n={top.get('count', 0)})"
            )
    if not metric_value:
        insights = analysis.get("insights") or []
        metric_value = _clip(insights[0] if insights else analysis.get("summary", ""), 90)
        boundary = _clip(analysis.get("summary", ""), 90)

    overall = quality.get("overall") if isinstance(quality, dict) else {}
    interval = ""
    if isinstance(overall, dict):
        lower = overall.get("lower")
        upper = overall.get("upper")
        if lower is not None and upper is not None:
            interval = f"95% CI {_number_text(lower)}–{_number_text(upper)}"
    issue_count = quality.get("issue_count", quality.get("issues", 0)) if isinstance(quality, dict) else 0
    return {
        "sample_size": int(snapshot.get("row_count") or analysis.get("row_count") or 0),
        "metric_label": metric_label,
        "metric_value": metric_value,
        "interval": interval,
        "method": str(analysis.get("method") or ""),
        "quality_score": quality.get("score") if isinstance(quality, dict) else None,
        "issue_count": issue_count,
        "boundary": boundary,
    }


def save_analysis(
    user_id: int,
    dataset: dict[str, Any],
    question: str,
    result: dict[str, Any],
    quality: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    if not user_id:
        return None
    analysis_id = "data_analysis_" + uuid.uuid4().hex[:20]
    title = _analysis_title(question, result.get("spec") or {})
    quality = quality if isinstance(quality, dict) else {}
    insights = [str(item) for item in result.get("insights", []) if str(item).strip()][:5]
    summary = str(result.get("summary") or "")
    snapshot = {
        "columns": dataset.get("columns", []),
        "row_count": result.get("row_count") or len(dataset.get("rows", [])),
        "spec": result.get("spec") or {},
        "visualization": {
            key: value
            for key, value in (result.get("visualization") or {}).items()
            if key != "points"
        },
        "points": result.get("points", [])[:80],
        "analysis_source": result.get("analysis_source", "local"),
        "quality": quality,
    }
    memory_content = "\n".join(
        item
        for item in [
            f"数据集：{_clip(dataset.get('filename') or '未命名数据', 120)}",
            f"分析问题：{_clip(question, 260)}",
            f"图表与口径：{_method_label(result)}",
            f"样本量：{snapshot['row_count']} 行",
            f"核心结果：{_clip(summary, 400)}",
            f"主要发现：{'；'.join(_clip(item, 220) for item in insights)}" if insights else "",
            f"数据质量：{quality.get('score', '未记录')} 分；待处理问题 {quality.get('issue_count', quality.get('issues', 0))}" if quality else "",
        ]
        if item
    )
    memory = memory_assistant.save_memory(
        user_id,
        memory_content,
        memory_id="data_analysis_" + analysis_id.removeprefix("data_analysis_"),
        kind="data_analysis",
        category="data",
        module="data",
        title=f"数据分析｜{title}",
        source_type="data_analysis",
        source_id=analysis_id,
        confidence=0.88 if result.get("analysis_source") == "ai" else 0.76,
        importance=0.72,
        practice_scope=False,
    )
    record = app_db.save_data_analysis(
        user_id,
        {
            "id": analysis_id,
            "dataset_id": str(dataset.get("dataset_id") or dataset.get("id") or ""),
            "dataset_name": str(dataset.get("filename") or "未命名数据"),
            "title": title,
            "alias": "",
            "question": question,
            "chart_type": str((result.get("spec") or {}).get("type") or "bar"),
            "method": _method_label(result),
            "summary": summary,
            "insights": insights,
            "quality": quality,
            "spec": result.get("spec") or {},
            "snapshot": snapshot,
            "memory_id": memory["id"] if memory else "",
            "status": "active",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
    )
    return record


def list_analyses(
    user_id: int,
    limit: int = 100,
    query: str = "",
    status: str = "active",
) -> list[dict[str, Any]]:
    return app_db.list_data_analyses(user_id, limit, query=query, status=status)


def analysis_label(analysis: dict[str, Any], lang: str = "zh") -> str:
    label = str(analysis.get("alias") or analysis.get("title") or analysis.get("question") or "数据分析")
    dataset = str(analysis.get("dataset_name") or "")
    created = str(analysis.get("created_at") or "")[:16].replace("T", " ")
    return f"{label} · {dataset} · {created}" if dataset else f"{label} · {created}"


def _analysis_score(
    analysis: dict[str, Any],
    query: str,
    current_dataset_id: str = "",
) -> float:
    query_tokens = _tokens(query)
    fields = [
        analysis.get("title", ""),
        analysis.get("alias", ""),
        analysis.get("question", ""),
        analysis.get("dataset_name", ""),
        analysis.get("summary", ""),
        " ".join(str(item) for item in analysis.get("insights", [])),
    ]
    overlap = query_tokens & _tokens(" ".join(fields))
    score = len(overlap) * 1.5
    if current_dataset_id and analysis.get("dataset_id") == current_dataset_id:
        score += 3.0
    return score


def related_analyses(
    user_id: int,
    current_dataset: dict[str, Any] | None,
    query: str = "",
    limit: int = 5,
) -> list[dict[str, Any]]:
    if not user_id:
        return []
    current_columns = {
        str(item.get("name") or "")
        for item in (current_dataset or {}).get("columns", [])
        if item.get("name")
    }
    current_dataset_id = str((current_dataset or {}).get("dataset_id") or (current_dataset or {}).get("id") or "")
    ranked = []
    for analysis in list_analyses(user_id, limit=200):
        score = _analysis_score(analysis, query, current_dataset_id)
        analysis_columns = {
            str(item.get("name") or "")
            for item in (analysis.get("snapshot") or {}).get("columns", [])
            if item.get("name")
        }
        shared = current_columns & analysis_columns
        score += min(4.0, len(shared) * 0.5)
        if not query and current_dataset_id and analysis.get("dataset_id") != current_dataset_id:
            score += 0.5
        if score <= 0:
            continue
        relation = (
            "same_dataset"
            if current_dataset_id and analysis.get("dataset_id") == current_dataset_id
            else "similar_schema"
            if shared
            else "topic"
        )
        ranked.append(
            {
                **analysis,
                "score": round(score, 2),
                "relation": relation,
                "shared_columns": sorted(shared)[:6],
            }
        )
    ranked.sort(key=lambda item: (item["score"], item["created_at"]), reverse=True)
    return ranked[: max(1, min(limit, 12))]


def resolve_analysis_reference(
    user_id: int,
    message: str,
    *,
    current_dataset_id: str = "",
    current_analysis_id: str = "",
    attached_ids: list[str] | None = None,
) -> dict[str, Any]:
    analyses = list_analyses(user_id, limit=300)
    by_id = {item["id"]: item for item in analyses}
    text = str(message or "")
    explicit = next((analysis_id for analysis_id in by_id if analysis_id in text), "")
    if explicit:
        return {
            "status": "resolved",
            "analysis": by_id[explicit],
            "analyses": [by_id[explicit]],
            "candidates": [by_id[explicit]],
            "reason": "explicit_id",
        }
    direct = [
        item
        for item in analyses
        if item.get("alias") and item["alias"].lower() in text.lower()
    ]
    if len(direct) == 1:
        return {
            "status": "resolved",
            "analysis": direct[0],
            "analyses": direct,
            "candidates": direct,
            "reason": "alias",
        }
    if len(direct) > 1:
        return {
            "status": "ambiguous",
            "analysis": None,
            "analyses": [],
            "candidates": direct[:3],
            "reason": "ambiguous_alias",
        }
    attached = [by_id[item] for item in (attached_ids or []) if item in by_id]
    if attached:
        return {
            "status": "resolved",
            "analysis": attached[0],
            "analyses": attached,
            "candidates": attached,
            "reason": "attached",
        }
    if current_analysis_id and re.search(r"这个分析|这次分析|刚才的图|当前分析|this analysis", text, re.I):
        current = by_id.get(current_analysis_id)
        if current:
            return {
                "status": "resolved",
                "analysis": current,
                "analyses": [current],
                "candidates": [current],
                "reason": "current_context",
            }
    ranked = related_analyses(
        user_id,
        {"dataset_id": current_dataset_id},
        query=text,
        limit=5,
    )
    if not ranked:
        return {
            "status": "none",
            "analysis": None,
            "analyses": [],
            "candidates": [],
            "reason": "no_match",
        }
    top_score = ranked[0]["score"]
    close = [item for item in ranked if top_score - item["score"] <= 1.0]
    if len(close) > 1 and not re.search(r"上次|最近|刚才|最新|last|latest", text, re.I):
        return {
            "status": "ambiguous",
            "analysis": None,
            "analyses": [],
            "candidates": close[:3],
            "reason": "multiple_matches",
        }
    return {
        "status": "resolved",
        "analysis": ranked[0],
        "analyses": [ranked[0]],
        "candidates": ranked[:3],
        "reason": "semantic",
    }


def analysis_prompt_context(analysis: dict[str, Any], lang: str = "zh") -> str:
    snapshot = analysis.get("snapshot") or {}
    metrics = analysis_metrics(analysis, lang)
    return "\n".join(
        [
            f"Analysis: {analysis_label(analysis, lang)}",
            f"Question: {analysis.get('question', '')}",
            f"Method: {analysis.get('method', '')}",
            f"Summary: {analysis.get('summary', '')}",
            f"Insights: {'; '.join(analysis.get('insights', []))}",
            f"Rows: {snapshot.get('row_count', '')}",
            f"Key metric: {metrics.get('metric_label')}: {metrics.get('metric_value')}",
            f"Interval: {metrics.get('interval') or 'not recorded'}",
            f"Boundary: {metrics.get('boundary') or 'not recorded'}",
            f"Quality: {json_dumps(analysis.get('quality', {}))}",
        ]
    )


def json_dumps(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)
