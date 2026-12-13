# -*- coding: utf-8 -*-
"""Per-user memory recall and personalization for MindPile."""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any

import app_db


CAPABILITY_LABELS = {
    "structure": {"zh": "结构表达", "en": "Structure"},
    "pressure": {"zh": "压力稳定", "en": "Pressure"},
    "accuracy": {"zh": "证据准确", "en": "Accuracy"},
    "adaptability": {"zh": "灵活应变", "en": "Adaptability"},
    "data": {"zh": "数据判断", "en": "Data judgement"},
    "execution": {"zh": "行动执行", "en": "Execution"},
}

MODULE_LABELS = {
    "practice": {"zh": "实战陪练", "en": "Practice"},
    "research": {"zh": "研究助手", "en": "Research"},
    "data": {"zh": "数据画布", "en": "Data"},
    "evidence": {"zh": "证据局", "en": "Evidence Court"},
    "plan": {"zh": "任务便签", "en": "Task Notes"},
}

TRACK_LABELS = {
    "interview": {"zh": "技术面试", "en": "Technical interview"},
    "defense": {"zh": "学术答辩", "en": "Academic defence"},
    "workplace": {"zh": "职场沟通", "en": "Workplace communication"},
    "relationship": {"zh": "关系沟通", "en": "Relationship communication"},
}

VALID_TRACKS = set(TRACK_LABELS)


def _lang(value: str | None) -> str:
    return "en" if str(value or "").lower().startswith("en") else "zh"


def _safe_number(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _age_days(created_at: str) -> float:
    try:
        created = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
    except ValueError:
        return 365.0
    return max(0.0, (datetime.now(timezone.utc) - created).total_seconds() / 86400)


def _decay(created_at: str) -> float:
    return math.exp(-_age_days(created_at) / 75.0)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _payload(event: dict[str, Any]) -> dict[str, Any]:
    value = event.get("payload")
    return value if isinstance(value, dict) else {}


def _episode_text(event: dict[str, Any]) -> str:
    payload = _payload(event)
    module = event.get("module", "")
    if module in {"data", "plan"}:
        return str(payload.get("title") or event.get("summary") or event.get("title") or "")
    if module == "research":
        return str(event.get("summary") or payload.get("summary") or event.get("title") or "")
    if module == "practice":
        return str(payload.get("question") or event.get("summary") or event.get("title") or "")
    return str(event.get("summary") or payload.get("explanation") or event.get("title") or "")


def _tokens(text: str) -> set[str]:
    normalized = str(text or "").lower()
    words = set(re.findall(r"[a-z0-9_]{2,}|[\u4e00-\u9fff]{2,8}", normalized))
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", normalized))
    words.update(chinese[index : index + 2] for index in range(max(0, len(chinese) - 1)))
    return {word for word in words if word}


def _load_profile(user_id: int) -> dict[str, Any]:
    with app_db.connect() as connection:
        row = connection.execute(
            """
            SELECT id, username, display_name, profession, industry,
                   career_stage, focus_goal, preferences_json
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return {}
    profile = dict(row)
    try:
        preferences = json.loads(profile.pop("preferences_json", "{}"))
    except json.JSONDecodeError:
        preferences = {}
    profile["preferences"] = preferences if isinstance(preferences, dict) else {}
    return profile


def _calculate_capabilities(events: list[dict[str, Any]]) -> dict[str, float]:
    values: dict[str, list[tuple[float, float]]] = defaultdict(list)
    aliases = {
        "logic": "structure",
        "mainline": "structure",
        "pressure": "pressure",
        "accuracy": "accuracy",
        "adaptability": "adaptability",
    }
    for event in events:
        payload = _payload(event)
        weight = _decay(str(event.get("createdAt", "")))
        module = str(event.get("module", ""))
        dimensions = payload.get("dimensions")
        if isinstance(dimensions, dict):
            for key, target in aliases.items():
                if key in dimensions:
                    values[target].append((_safe_number(dimensions[key]), weight))
        if module == "practice" and _safe_number(payload.get("score")) > 0:
            values["structure"].append((_safe_number(payload.get("score")), weight * 0.35))
        if module == "data":
            quality = _safe_number(payload.get("quality_score"), _safe_number(payload.get("score"), 55))
            values["data"].append((quality, weight))
        if module == "evidence":
            score = _safe_number(payload.get("score"))
            hits = _safe_number(payload.get("hits"))
            total = max(1.0, _safe_number(payload.get("total"), 1))
            accuracy = score / 2.2 if score else (hits / total) * 100
            values["accuracy"].append((_clamp(accuracy), weight * 0.8))
        if module == "plan" and event.get("type") == "task_completed":
            values["execution"].append((82, weight * 0.8))
        if module == "research":
            values["structure"].append((72, weight * 0.35))

    result = {}
    for key in CAPABILITY_LABELS:
        samples = values.get(key, [])
        if not samples:
            result[key] = 55.0
            continue
        total_weight = sum(weight for _, weight in samples) or 1.0
        result[key] = round(
            _clamp(sum(value * weight for value, weight in samples) / total_weight),
            1,
        )
    return result


def _module_weights(events: list[dict[str, Any]]) -> dict[str, float]:
    scores: Counter[str] = Counter()
    for event in events:
        module = str(event.get("module", ""))
        if module not in {"practice", "research", "data"}:
            continue
        payload = _payload(event)
        quality = 0.6
        if module == "practice":
            quality += _safe_number(payload.get("score"), 60) / 200
        elif module == "data":
            quality += _safe_number(payload.get("quality_score"), 60) / 250
        elif module == "research":
            quality += min(0.35, _safe_number(payload.get("source_count")) * 0.04)
        scores[module] += _decay(str(event.get("createdAt", ""))) * quality
    for module in ("practice", "research", "data"):
        scores[module] += 0.2
    total = sum(scores.values()) or 1.0
    return {module: round(scores[module] / total, 3) for module in ("practice", "research", "data")}


def _top_episodes(events: list[dict[str, Any]], limit: int = 16) -> list[dict[str, Any]]:
    episodes = []
    seen = set()
    for event in events:
        text = _episode_text(event).strip()
        module = str(event.get("module", ""))
        if not text or module in {"evidence", "plan"}:
            continue
        key = (module, text)
        if key in seen:
            continue
        seen.add(key)
        episodes.append(
            {
                "id": str(event.get("id", "")),
                "module": module,
                "title": text[:180],
                "summary": str(event.get("summary", ""))[:220],
                "created_at": str(event.get("createdAt", "")),
                "strength": round(_decay(str(event.get("createdAt", ""))), 3),
            }
        )
    episodes.sort(key=lambda item: (item["strength"], item["created_at"]), reverse=True)
    return episodes[:limit]


def rebuild_user_memory(user_id: int) -> None:
    events = app_db.list_events(user_id, 500)
    profile = _load_profile(user_id)
    preferences = profile.get("preferences", {})
    capabilities = _calculate_capabilities(events)
    module_weights = _module_weights(events)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rows: list[tuple[Any, ...]] = []
    for key, value in capabilities.items():
        rows.append(
            (
                user_id,
                "capability",
                "all",
                key,
                json.dumps({"score": value}, ensure_ascii=False),
                round(value / 100, 4),
                now,
                now,
            )
        )
    for module, weight in module_weights.items():
        rows.append(
            (
                user_id,
                "module_affinity",
                module,
                module,
                MODULE_LABELS[module]["zh"],
                weight,
                now,
                now,
            )
        )
    for key, value in preferences.items():
        if value:
            rows.append((user_id, "preference", "all", key, str(value)[:120], 0.8, now, now))
    for episode in _top_episodes(events, 60):
        rows.append(
            (
                user_id,
                "episode",
                episode["module"],
                episode["id"] or episode["title"][:80],
                episode["title"],
                episode["strength"],
                episode["created_at"] or now,
                now,
            )
        )
    with app_db.connect() as connection:
        connection.execute("DELETE FROM user_memory WHERE user_id = ?", (user_id,))
        connection.executemany(
            """
            INSERT INTO user_memory
            (user_id, kind, module, memory_key, content, strength, last_seen, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )


def _ensure_memory(user_id: int) -> None:
    with app_db.connect() as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS count FROM user_memory WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    if not row or int(row["count"]) == 0:
        rebuild_user_memory(user_id)


def _read_memories(user_id: int) -> list[dict[str, Any]]:
    with app_db.connect() as connection:
        rows = connection.execute(
            """
            SELECT kind, module, memory_key, content, strength, last_seen
            FROM user_memory WHERE user_id = ?
            ORDER BY strength DESC, last_seen DESC
            """,
            (user_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def _recall(
    episodes: list[dict[str, Any]],
    query: str,
    module: str,
    limit: int = 6,
) -> list[dict[str, Any]]:
    query_tokens = _tokens(query)
    ranked = []
    for episode in episodes:
        episode_tokens = _tokens(episode["title"])
        overlap = query_tokens & episode_tokens
        text_score = len(overlap) / max(1, len(query_tokens)) if query_tokens else 0.0
        module_score = 0.22 if module and episode["module"] == module else 0.0
        ranked.append(
            {
                **episode,
                "recall_score": round(text_score * 0.55 + episode["strength"] * 0.35 + module_score, 4),
                "matched_terms": sorted(overlap)[:5],
            }
        )
    ranked.sort(key=lambda item: item["recall_score"], reverse=True)
    return ranked[:limit]


def _recommendation_for(
    module: str,
    lang: str,
    capabilities: dict[str, float],
    module_weights: dict[str, float],
    preferences: dict[str, str],
    episodes: list[dict[str, Any]],
) -> dict[str, Any]:
    interest = next(
        (
            item["title"]
            for item in episodes
            if item["module"] == module and item["title"]
        ),
        "",
    )
    weakest = min(capabilities, key=capabilities.get)
    if module == "practice":
        track = preferences.get("practice_track", "")
        if track not in VALID_TRACKS:
            if weakest == "pressure":
                track = "interview"
            elif weakest == "adaptability":
                track = "relationship"
            elif weakest == "structure":
                track = "workplace"
            elif module_weights.get("research", 0) > 0.38:
                track = "defense"
            else:
                track = "interview"
        style = "stress" if preferences.get("memory_style") == "challenge" or weakest == "pressure" else "focus"
        title = TRACK_LABELS[track][lang]
        reason = (
            f"记忆索引显示「{CAPABILITY_LABELS[weakest][lang]}」最值得补强"
            if lang == "zh"
            else f"Memory recall flags {CAPABILITY_LABELS[weakest][lang]} as the next constraint"
        )
        return {"module": module, "track": track, "mode": style, "title": title, "reason": reason}
    if module == "research":
        focus = preferences.get("research_focus", "mechanism")
        subject = interest or preferences.get("interests", "") or ("记忆系统" if lang == "zh" else "memory systems")
        templates = {
            "mechanism": (
                f"“{subject}”背后的机制、边界条件与可检验假设是什么？",
                f"What mechanisms, boundary conditions, and testable hypotheses explain “{subject}”?",
            ),
            "evidence": (
                f"现有研究对“{subject}”提供了哪些一致证据、冲突证据与空白？",
                f"What convergent, conflicting, and missing evidence exists around “{subject}”?",
            ),
            "method": (
                f"研究“{subject}”所用方法、样本与效应量是否具有可比性？",
                f"How comparable are the methods, samples, and effect sizes used to study “{subject}”?",
            ),
            "application": (
                f"如何把“{subject}”的研究发现转化为可验证的应用干预？",
                f"How can findings on “{subject}” become a testable applied intervention?",
            ),
        }
        question = templates.get(focus, templates["mechanism"])[0 if lang == "zh" else 1]
        return {
            "module": module,
            "focus": focus,
            "title": "机制导向综述" if lang == "zh" else "Mechanism-led review",
            "question": question,
            "reason": (
                "结合你的研究记忆与证据偏好"
                if lang == "zh"
                else "Based on your research memories and evidence preference"
            ),
        }
    focus = preferences.get("data_focus", "compare")
    templates = {
        "trend": ("比较核心指标随时间的变化趋势与拐点", "Compare the trend and turning points of key metrics over time"),
        "compare": ("对比不同分组的核心指标差异与置信区间", "Compare key metrics across groups with confidence intervals"),
        "anomaly": ("识别异常值并定位对应的数据质量问题", "Identify outliers and trace related data-quality issues"),
        "causal": ("检查关键结果与可能影响因素的关系及替代解释", "Test the relationship and alternative explanations behind the outcome"),
    }
    question = templates.get(focus, templates["compare"])[0 if lang == "zh" else 1]
    if interest:
        question = (
            f"围绕“{interest[:48]}”，{question}"
            if lang == "zh"
            else f"For “{interest[:48]}”, {question[0].lower() + question[1:]}"
        )
    preferred_chart = preferences.get("preferred_chart", "")
    if preferred_chart not in {"heatmap", "scatter", "box", "bar", "line", "doughnut"}:
        preferred_chart = ""
    return {
        "module": module,
        "focus": focus,
        "chart_type": preferred_chart,
        "title": "数据记忆推荐" if lang == "zh" else "Data memory recommendation",
        "question": question,
        "reason": (
            "沿用你最近的数据问题与偏好"
            if lang == "zh"
            else "Uses your latest data questions and preference"
        ),
    }


def memory_context(user_id: int, lang: str = "zh", query: str = "", module: str = "") -> dict[str, Any]:
    lang = _lang(lang)
    _ensure_memory(user_id)
    profile = _load_profile(user_id)
    events = app_db.list_events(user_id, 500)
    memories = _read_memories(user_id)
    capabilities = {
        item["memory_key"]: _safe_number(json.loads(item["content"]).get("score"))
        for item in memories
        if item["kind"] == "capability"
    }
    if not capabilities:
        capabilities = _calculate_capabilities(events)
    module_weights = {
        item["module"]: round(_safe_number(item["strength"]), 3)
        for item in memories
        if item["kind"] == "module_affinity"
    }
    for key in ("practice", "research", "data"):
        module_weights.setdefault(key, 0.333)
    preferences = profile.get("preferences", {})
    episodes = [
        {
            "id": item["memory_key"],
            "module": item["module"],
            "title": item["content"],
            "summary": "",
            "created_at": item["last_seen"],
            "strength": round(_safe_number(item["strength"]), 3),
        }
        for item in memories
        if item["kind"] == "episode"
    ]
    recalled = _recall(episodes, query, module, 6) if query or module else [
        {**item, "recall_score": item["strength"], "matched_terms": []}
        for item in episodes[:6]
    ]
    recommendations = {
        name: _recommendation_for(
            name,
            lang,
            capabilities,
            module_weights,
            preferences,
            episodes,
        )
        for name in ("practice", "research", "data")
    }
    weakest = min(capabilities, key=capabilities.get)
    ordered_modules = sorted(
        ("practice", "research", "data"),
        key=lambda name: (1 - sum(capabilities.values()) / 600 + module_weights[name]),
        reverse=True,
    )
    next_module = ordered_modules[0]
    recommendation = recommendations[next_module]
    today_text = recommendation.get("question") or recommendation.get("title")
    if next_module == "practice":
        today_text = (
            f"用「{recommendation['title']}」补强{CAPABILITY_LABELS[weakest][lang]}"
            if lang == "zh"
            else f"Strengthen {CAPABILITY_LABELS[weakest][lang]} with {recommendation['title']}"
        )
    return {
        "personalized": True,
        "memory_id": f"MP-{int(user_id):04d}",
        "owner": profile.get("display_name") or profile.get("username") or "",
        "capabilities": [
            {
                "key": key,
                "label": CAPABILITY_LABELS[key][lang],
                "score": round(value),
            }
            for key, value in capabilities.items()
        ],
        "module_weights": module_weights,
        "preferences": preferences,
        "recalled_memories": recalled,
        "recommendations": recommendations,
        "next_action": {
            "module": next_module,
            "text": today_text,
            "reason": recommendation["reason"],
        },
        "trace": {
            "event_count": len(events),
            "memory_count": len(episodes),
            "weakest_capability": CAPABILITY_LABELS[weakest][lang],
            "query": query,
            "module": module,
        },
    }
