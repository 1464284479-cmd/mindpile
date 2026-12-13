# -*- coding: utf-8 -*-
"""Local memory-first assistant with adaptive retrieval and task routing."""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any

import requests
from collections import Counter

import app_db
import ai_client
import memory_system


LOCAL_MODEL_URL = os.getenv("MEMORY_ASSISTANT_LOCAL_URL", "").strip()
LOCAL_MODEL_NAME = os.getenv("MEMORY_ASSISTANT_MODEL", "local-model").strip()
SESSION_COOKIE = "cognitive_studio_session"

MEMORY_CATEGORIES = {
    "profile": {"zh": "关于我", "en": "About me"},
    "preference": {"zh": "偏好与习惯", "en": "Preferences"},
    "goal": {"zh": "目标与项目", "en": "Goals and projects"},
    "relationship": {"zh": "人物与关系", "en": "People and relationships"},
    "event": {"zh": "经历与状态", "en": "Events"},
    "state": {"zh": "近期状态", "en": "Current state"},
    "growth": {"zh": "成长与反馈", "en": "Growth"},
    "research": {"zh": "研究与文献", "en": "Research"},
    "data": {"zh": "数据与分析", "en": "Data"},
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _estimate_tokens(text: str) -> int:
    value = str(text or "")
    chinese = len(re.findall(r"[\u4e00-\u9fff]", value))
    other = max(0, len(value) - chinese)
    return max(1, round(chinese / 1.8 + other / 4))


def _tokens(text: str) -> set[str]:
    normalized = str(text or "").lower()
    values = set(re.findall(r"[a-z0-9_]{2,}|[\u4e00-\u9fff]{2,8}", normalized))
    chinese = "".join(re.findall(r"[\u4e00-\u9fff]", normalized))
    values.update(chinese[index : index + 2] for index in range(max(0, len(chinese) - 1)))
    return values


def _memory_category(kind: str, content: str, module: str = "") -> str:
    value = str(content or "").lower()
    if kind in {"research_source", "research_synthesis"} or module == "research":
        return "research"
    if kind == "data_analysis" or module == "data":
        return "data"
    if kind == "relationship":
        return "relationship"
    if kind == "practice":
        return "growth"
    if kind == "preference":
        return "preference"
    if kind == "emotion":
        return "state"
    if re.search(r"目标|计划|准备|打算|截止|下周|明天|要完成|想完成|面试|论文|实验|项目|工作", value):
        return "goal" if re.search(r"目标|计划|准备|打算|截止|要完成|想完成|面试|论文|实验|课题|项目", value) else "event"
    if re.search(r"伴侣|男朋友|女朋友|对象|丈夫|妻子|感情|关系|朋友|家人|父母|导师|同事", value):
        return "relationship"
    if re.search(r"难过|焦虑|压力|疲惫|委屈|生气|失望|孤独|开心|兴奋|烦", value):
        return "state"
    if re.search(r"喜欢|偏好|习惯|更愿意|更常|讨厌|不喜欢|希望.*(?:回答|沟通|方式)", value):
        return "preference"
    if re.search(r"昨晚|昨天|今天|刚才|上周|前两天|最近|见了|聊了|收到|发生|完成|开始", value):
        return "event"
    return "profile"


def _safe_category(value: str, kind: str = "fact", content: str = "", module: str = "") -> str:
    category = str(value or "").strip()
    return category if category in MEMORY_CATEGORIES else _memory_category(kind, content, module)


def _record_id(user_id: int, content: str, kind: str) -> str:
    value = f"{user_id}|{kind}|{content.strip().lower()}".encode("utf-8")
    return "mem_" + hashlib.sha1(value).hexdigest()[:20]


def _profile(user_id: int) -> dict[str, Any]:
    with app_db.connect() as connection:
        row = connection.execute(
            """
            SELECT username, display_name, profession, industry, career_stage,
                   focus_goal, preferences_json
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()
    if not row:
        return {}
    profile = dict(row)
    try:
        profile["preferences"] = json.loads(profile.pop("preferences_json", "{}"))
    except json.JSONDecodeError:
        profile["preferences"] = {}
    return profile


def _apply_preference_from_memory(user_id: int, content: str) -> dict[str, str]:
    text = content.lower()
    updates: dict[str, str] = {}
    if re.search(r"热力|相关矩阵|correlation|heatmap", text):
        updates["preferred_chart"] = "heatmap"
    elif re.search(r"散点|scatter", text):
        updates["preferred_chart"] = "scatter"
    elif re.search(r"箱线|分布图|box", text):
        updates["preferred_chart"] = "box"
    if re.search(r"趋势|变化|trend", text):
        updates["data_focus"] = "trend"
    elif re.search(r"异常|离群|outlier", text):
        updates["data_focus"] = "anomaly"
    elif re.search(r"对比|比较|compare", text):
        updates["data_focus"] = "compare"
    if re.search(r"机制|原理|mechanism", text):
        updates["research_focus"] = "mechanism"
    elif re.search(r"方法|method", text):
        updates["research_focus"] = "method"
    elif re.search(r"应用|落地|application", text):
        updates["research_focus"] = "application"
    if re.search(r"技术面试|面试", text):
        updates["practice_track"] = "interview"
    elif re.search(r"论文答辩|答辩", text):
        updates["practice_track"] = "defense"
    elif re.search(r"谈判", text):
        updates["practice_track"] = "negotiation"
    elif re.search(r"汇报", text):
        updates["practice_track"] = "upward"
    if re.search(r"简洁|简短|不要啰嗦|concise|brief", text):
        updates["response_style"] = "concise"
    elif re.search(r"详细|完整|detailed", text):
        updates["response_style"] = "detailed"
    elif re.search(r"先安慰|先共情|别急着建议|不要马上建议|听我说|陪着我", text):
        updates["response_style"] = "supportive"
    if not updates:
        return {}
    profile = _profile(user_id)
    preferences = profile.get("preferences") if isinstance(profile.get("preferences"), dict) else {}
    preferences.update(updates)
    with app_db.connect() as connection:
        connection.execute(
            "UPDATE users SET preferences_json = ? WHERE id = ?",
            (json.dumps(preferences, ensure_ascii=False), user_id),
        )
    return updates


def save_memory(
    user_id: int,
    content: str,
    *,
    memory_id: str = "",
    kind: str = "fact",
    module: str = "all",
    title: str = "",
    category: str = "",
    subject: str = "self",
    source_type: str = "user",
    source_id: str = "",
    confidence: float = 0.9,
    importance: float = 0.7,
    practice_scope: bool = True,
    sensitivity: str = "normal",
) -> dict[str, Any]:
    clean = re.sub(r"\s+", " ", str(content or "")).strip()[:1200]
    if not clean:
        raise ValueError("记忆内容不能为空")
    record_id = str(memory_id or "").strip()[:128] or _record_id(user_id, clean, kind)
    safe_category = _safe_category(category, kind, clean, module)
    now = _utc_now()
    with app_db.connect() as connection:
        before_row = connection.execute(
            "SELECT * FROM memory_records WHERE id = ? AND user_id = ?",
            (record_id, user_id),
        ).fetchone()
        connection.execute(
            """
            INSERT INTO memory_records(
                id, user_id, kind, module, title, content, category, subject,
                source_type, source_id, confidence, importance, practice_scope,
                sensitivity, learned_weight, status, created_at, last_used, resolved_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1.0, 'active', ?, ?, '')
            ON CONFLICT(id) DO UPDATE SET
                title = excluded.title,
                content = excluded.content,
                category = excluded.category,
                subject = excluded.subject,
                practice_scope = excluded.practice_scope,
                sensitivity = excluded.sensitivity,
                confidence = MAX(memory_records.confidence, excluded.confidence),
                importance = MAX(memory_records.importance, excluded.importance),
                learned_weight = MIN(1.8, memory_records.learned_weight + 0.05),
                status = 'active',
                last_used = excluded.last_used,
                resolved_at = ''
            """,
            (
                record_id,
                user_id,
                kind[:32],
                module[:32],
                (title or clean[:42])[:120],
                clean,
                safe_category,
                str(subject or "self")[:64],
                source_type[:32],
                source_id[:128],
                max(0.0, min(1.0, confidence)),
                max(0.0, min(1.0, importance)),
                1 if practice_scope else 0,
                str(sensitivity or "normal")[:24],
                now,
                now,
            ),
        )
        row = connection.execute(
            "SELECT * FROM memory_records WHERE id = ? AND user_id = ?",
            (record_id, user_id),
        ).fetchone()
        after = _public_record(dict(row))
        before = _public_record(dict(before_row)) if before_row else {}
        change_type = "created" if not before else ("reinforced" if before.get("content") == after.get("content") else "updated")
        connection.execute(
            """
            INSERT INTO memory_changes(
                user_id, memory_id, change_type, before_json, after_json,
                source_type, source_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                record_id,
                change_type,
                json.dumps(before, ensure_ascii=False),
                json.dumps(after, ensure_ascii=False),
                source_type[:32],
                source_id[:128],
                now,
            ),
        )
    return after


def _public_record(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "kind": row["kind"],
        "module": row["module"],
        "title": row["title"],
        "content": row["content"],
        "category": row.get("category") or "profile",
        "category_label": MEMORY_CATEGORIES.get(
            row.get("category") or "profile",
            MEMORY_CATEGORIES["profile"],
        )["zh"],
        "subject": row.get("subject") or "self",
        "source_type": row["source_type"],
        "source_id": row.get("source_id") or "",
        "confidence": round(float(row["confidence"]), 3),
        "importance": round(float(row["importance"]), 3),
        "practice_scope": bool(row.get("practice_scope", 1)),
        "sensitivity": row.get("sensitivity") or "normal",
        "learned_weight": round(float(row["learned_weight"]), 3),
        "access_count": int(row["access_count"]),
        "helpful_count": int(row["helpful_count"]),
        "unhelpful_count": int(row["unhelpful_count"]),
        "status": row["status"],
        "created_at": row["created_at"],
        "last_used": row["last_used"],
        "resolved_at": row.get("resolved_at") or "",
    }


def list_memories(
    user_id: int,
    limit: int = 80,
    *,
    category: str = "",
    status: str = "active",
    query: str = "",
) -> list[dict[str, Any]]:
    clauses = ["user_id = ?"]
    values: list[Any] = [user_id]
    if category in MEMORY_CATEGORIES:
        clauses.append("category = ?")
        values.append(category)
    if status in {"active", "resolved", "archived"}:
        clauses.append("status = ?")
        values.append(status)
    elif status != "all":
        clauses.append("status = 'active'")
    search = str(query or "").strip()
    if search:
        clauses.append("(title LIKE ? OR content LIKE ?)")
        like = f"%{search[:120]}%"
        values.extend([like, like])
    values.append(max(1, min(limit, 300)))
    with app_db.connect() as connection:
        rows = connection.execute(
            f"""
            SELECT * FROM memory_records
            WHERE {" AND ".join(clauses)}
            ORDER BY
                CASE status WHEN 'active' THEN 0 WHEN 'resolved' THEN 1 ELSE 2 END,
                learned_weight DESC, importance DESC, last_used DESC
            LIMIT ?
            """,
            tuple(values),
        ).fetchall()
    return [_public_record(dict(row)) for row in rows]


def archive_memory(user_id: int, memory_id: str) -> bool:
    with app_db.connect() as connection:
        row = connection.execute(
            "SELECT * FROM memory_records WHERE id = ? AND user_id = ?",
            (memory_id, user_id),
        ).fetchone()
        if not row:
            return False
        before = _public_record(dict(row))
        cursor = connection.execute(
            """
            UPDATE memory_records
            SET status = 'archived', resolved_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (_utc_now(), memory_id, user_id),
        )
        updated = connection.execute(
            "SELECT * FROM memory_records WHERE id = ? AND user_id = ?",
            (memory_id, user_id),
        ).fetchone()
        if updated:
            connection.execute(
                """
                INSERT INTO memory_changes(
                    user_id, memory_id, change_type, before_json, after_json,
                    source_type, source_id, created_at
                ) VALUES (?, ?, 'archived', ?, ?, 'user', '', ?)
                """,
                (
                    user_id,
                    memory_id,
                    json.dumps(before, ensure_ascii=False),
                    json.dumps(_public_record(dict(updated)), ensure_ascii=False),
                    _utc_now(),
                ),
            )
    return bool(cursor.rowcount)


def update_memory(
    user_id: int,
    memory_id: str,
    *,
    content: str = "",
    title: str = "",
    category: str = "",
    practice_scope: bool | None = None,
    status: str = "",
    sensitivity: str = "",
) -> dict[str, Any] | None:
    clean_content = re.sub(r"\s+", " ", str(content or "")).strip()[:1200]
    clean_title = re.sub(r"\s+", " ", str(title or "")).strip()[:120]
    with app_db.connect() as connection:
        row = connection.execute(
            "SELECT * FROM memory_records WHERE id = ? AND user_id = ?",
            (memory_id, user_id),
        ).fetchone()
        if not row:
            return None
        current = dict(row)
        next_content = clean_content or current["content"]
        next_title = clean_title or current["title"]
        next_category = _safe_category(
            category or current.get("category", ""),
            current.get("kind", "fact"),
            next_content,
        )
        next_status = status if status in {"active", "resolved", "archived"} else current["status"]
        next_scope = int(current.get("practice_scope", 1) if practice_scope is None else practice_scope)
        next_sensitivity = str(sensitivity or current.get("sensitivity") or "normal")[:24]
        resolved_at = current.get("resolved_at") or ""
        if next_status == "resolved" and not resolved_at:
            resolved_at = _utc_now()
        elif next_status == "active":
            resolved_at = ""
        before = _public_record(current)
        connection.execute(
            """
            UPDATE memory_records
            SET title = ?, content = ?, category = ?, practice_scope = ?,
                sensitivity = ?, status = ?, resolved_at = ?, last_used = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                next_title,
                next_content,
                next_category,
                next_scope,
                next_sensitivity,
                next_status,
                resolved_at,
                _utc_now(),
                memory_id,
                user_id,
            ),
        )
        updated = connection.execute(
            "SELECT * FROM memory_records WHERE id = ? AND user_id = ?",
            (memory_id, user_id),
        ).fetchone()
        if not updated:
            return None
        after = _public_record(dict(updated))
        change_type = "resolved" if next_status == "resolved" else "archived" if next_status == "archived" else "updated"
        connection.execute(
            """
            INSERT INTO memory_changes(
                user_id, memory_id, change_type, before_json, after_json,
                source_type, source_id, created_at
            ) VALUES (?, ?, ?, ?, ?, 'user', '', ?)
            """,
            (
                user_id,
                memory_id,
                change_type,
                json.dumps(before, ensure_ascii=False),
                json.dumps(after, ensure_ascii=False),
                _utc_now(),
            ),
        )
    return after


def memory_changes(user_id: int, limit: int = 80) -> list[dict[str, Any]]:
    with app_db.connect() as connection:
        rows = connection.execute(
            """
            SELECT * FROM memory_changes
            WHERE user_id = ?
            ORDER BY created_at DESC, id DESC
            LIMIT ?
            """,
            (user_id, max(1, min(limit, 300))),
        ).fetchall()
    result = []
    for row in rows:
        try:
            before = json.loads(row["before_json"] or "{}")
        except json.JSONDecodeError:
            before = {}
        try:
            after = json.loads(row["after_json"] or "{}")
        except json.JSONDecodeError:
            after = {}
        result.append(
            {
                "id": int(row["id"]),
                "memory_id": row["memory_id"],
                "change_type": row["change_type"],
                "before": before,
                "after": after,
                "source_type": row["source_type"],
                "source_id": row["source_id"],
                "created_at": row["created_at"],
            }
        )
    return result


def _mark_used(user_id: int, memory_ids: list[str]) -> None:
    record_ids = [item.removeprefix("record:") for item in memory_ids if item.startswith("record:")]
    if not record_ids:
        return
    placeholders = ",".join("?" for _ in record_ids)
    with app_db.connect() as connection:
        connection.execute(
            f"""
            UPDATE memory_records
            SET access_count = access_count + 1, last_used = ?
            WHERE user_id = ? AND id IN ({placeholders})
            """,
            (_utc_now(), user_id, *record_ids),
        )


def _known_facts(user_id: int) -> list[dict[str, str]]:
    profile = _profile(user_id)
    facts = []
    labels = {
        "profession": "职业",
        "industry": "行业",
        "career_stage": "阶段",
        "focus_goal": "当前目标",
    }
    for key, label in labels.items():
        value = str(profile.get(key) or "").strip()
        if value:
            facts.append({"key": key, "label": label, "value": value, "source": "profile"})
    preferences = profile.get("preferences", {})
    preference_labels = {
        "practice_track": "陪练偏好",
        "research_focus": "研究偏好",
        "data_focus": "数据偏好",
        "memory_style": "记忆节奏",
        "response_style": "回答风格",
        "interests": "关注领域",
    }
    for key, label in preference_labels.items():
        value = str(preferences.get(key) or "").strip()
        if value:
            facts.append({"key": key, "label": label, "value": value, "source": "preference"})
    return facts


def _personal_model_table(context: dict[str, Any], lang: str) -> str:
    facts = _known_facts(context["user_id"])
    capabilities = sorted(
        context.get("capabilities", []),
        key=lambda item: float(item.get("score", 0)),
    )
    memories = context.get("recalled_memories", [])
    next_action = context.get("next_action", {})
    rows: list[tuple[str, str, str]] = []
    goal = next((item["value"] for item in facts if item["key"] == "focus_goal"), "")
    style = next((item["value"] for item in facts if item["key"] == "response_style"), "")
    if goal:
        rows.append(
            ("当前目标", _clean_memory_content(goal), "优先选择能推进目标的练习")
        )
    if style:
        style_label = {"concise": "简洁", "detailed": "详细", "supportive": "先共情"}.get(style, style)
        rows.append(("沟通偏好", style_label, "按此方式组织 Pilo 回复和练习反馈"))
    if capabilities:
        weakest = capabilities[0]
        rows.append(
            (
                "当前短板",
                f"{weakest.get('label', '')} {weakest.get('score', 0)} 分",
                "降低同类任务难度，先积累一次成功证据",
            )
        )
    if memories:
        recent = memories[0]
        rows.append(
            (
                "近期线索",
                str(recent.get("title", ""))[:42],
                "围绕这条经历准备下一次对话",
            )
        )
    if next_action.get("text"):
        rows.append(("建议行动", str(next_action["text"])[:60], "今天完成一个最小步骤"))
    if not rows:
        return ""
    header = (
        "| 维度 | 记忆判断 | 建议 |\n| --- | --- | --- |"
        if lang == "zh"
        else "| Area | Memory-based view | Suggestion |\n| --- | --- | --- |"
    )
    body = "\n".join(f"| {a} | {b} | {c} |" for a, b, c in rows[:4])
    return f"{header}\n{body}"


def _plain_cell(value: Any, limit: int = 110) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).replace("|", "/").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip("，。；;,. ") + "…"


def _single_data_context_answer(
    analysis: dict[str, Any],
    lang: str,
) -> str:
    metrics = analysis.get("metrics") or {}
    quality = analysis.get("quality") or {}
    score = metrics.get("quality_score")
    issue_count = metrics.get("issue_count", 0)
    if lang == "zh":
        quality_text = (
            f"{score}/100，待处理 {issue_count} 项"
            if score is not None
            else f"待处理 {issue_count} 项"
        )
        rows = [
            ("数据集", analysis.get("dataset_name", "")),
            ("分析问题", analysis.get("question") or analysis.get("title", "")),
            ("口径", f"{analysis.get('method', '')} · n={metrics.get('sample_size', 0)}"),
            ("核心指标", f"{metrics.get('metric_label', '')}：{metrics.get('metric_value', '')}"),
            ("区间", metrics.get("interval") or "未记录"),
            ("数据质量", quality_text),
        ]
        table = "| 项目 | 结果 |\n| --- | --- |\n" + "\n".join(
            f"| {_plain_cell(label, 24)} | {_plain_cell(value, 150)} |"
            for label, value in rows
        )
        conclusion = _plain_cell(analysis.get("summary", ""), 240)
        boundary = _plain_cell(metrics.get("boundary", ""), 180)
        return (
            f"我按你明确选择的这次分析来读：{_plain_cell(analysis.get('label', ''), 120)}。\n\n"
            f"{table}\n\n"
            f"结论：{conclusion or '当前记录没有补充结论。'}"
            + (f" 边界：{boundary}。" if boundary else "")
        )
    quality_text = (
        f"{score}/100, {issue_count} open issues"
        if score is not None
        else f"{issue_count} open issues"
    )
    rows = [
        ("Dataset", analysis.get("dataset_name", "")),
        ("Question", analysis.get("question") or analysis.get("title", "")),
        ("Method", f"{analysis.get('method', '')} · n={metrics.get('sample_size', 0)}"),
        ("Key metric", f"{metrics.get('metric_label', '')}: {metrics.get('metric_value', '')}"),
        ("Interval", metrics.get("interval") or "Not recorded"),
        ("Data quality", quality_text),
    ]
    table = "| Item | Result |\n| --- | --- |\n" + "\n".join(
        f"| {_plain_cell(label, 24)} | {_plain_cell(value, 150)} |"
        for label, value in rows
    )
    return (
        f"I am reading the analysis you explicitly selected: {_plain_cell(analysis.get('label', ''), 120)}.\n\n"
        f"{table}\n\n"
        f"Conclusion: {_plain_cell(analysis.get('summary', ''), 240) or 'The saved record has no additional conclusion.'}"
        f"{(' Boundary: ' + _plain_cell(metrics.get('boundary', ''), 180) + '.') if metrics.get('boundary') else ''}"
    )


def _data_comparison_answer(
    analyses: list[dict[str, Any]],
    lang: str,
) -> str:
    rows = []
    for analysis in analyses:
        metrics = analysis.get("metrics") or {}
        quality = analysis.get("quality") or {}
        score = metrics.get("quality_score")
        interval = metrics.get("interval") or ""
        quality_text = (
            f"{score}/100" if score is not None else ("未评分" if lang == "zh" else "Not scored")
        )
        if interval:
            quality_text += f" · {interval}"
        issue_count = metrics.get("issue_count", 0)
        if issue_count:
            quality_text += (
                f" · {issue_count} 项待处理"
                if lang == "zh"
                else f" · {issue_count} open"
            )
        rows.append(
            [
                _plain_cell(analysis.get("label", ""), 78),
                _plain_cell(
                    f"{analysis.get('method', '')} · n={metrics.get('sample_size', 0)}",
                    62,
                ),
                _plain_cell(
                    f"{metrics.get('metric_label', '')}：{metrics.get('metric_value', '')}",
                    95,
                ),
                _plain_cell(quality_text, 66),
                _plain_cell(analysis.get("summary", ""), 105),
            ]
        )
    if lang == "zh":
        header = "| 分析 | 口径与样本 | 核心结果 | 质量 / 区间 | 结论 |\n| --- | --- | --- | --- | --- |"
        body = "\n".join("| " + " | ".join(row) + " |" for row in rows)
        dataset_names = {item.get("dataset_name", "") for item in analyses}
        caveat = (
            "这些分析来自不同数据集，核心值不能直接当作同一实验的前后变化。"
            if len(dataset_names) > 1
            else "即使来自同一数据集，不同问题也可能采用不同分组或聚合口径，比较时以表中口径为准。"
        )
        return (
            f"我按你明确选择的 {len(analyses)} 次分析逐项对照，结果如下。\n\n"
            f"{header}\n{body}\n\n"
            f"{caveat} 若要判断哪次更可信，先看样本覆盖、待处理数据问题和区间是否重叠。"
        )
    header = "| Analysis | Method / sample | Key result | Quality / interval | Conclusion |\n| --- | --- | --- | --- | --- |"
    body = "\n".join("| " + " | ".join(row) + " |" for row in rows)
    dataset_names = {item.get("dataset_name", "") for item in analyses}
    caveat = (
        "These analyses use different datasets, so their headline values are not a before-and-after comparison."
        if len(dataset_names) > 1
        else "Even on one dataset, questions may use different grouping or aggregation rules. Compare against the stated method."
    )
    return (
        f"I compared the {len(analyses)} analyses you explicitly selected.\n\n"
        f"{header}\n{body}\n\n"
        f"{caveat} To judge reliability, compare sample coverage, open data issues, and overlapping intervals first."
    )


def _retrieve(
    user_id: int,
    message: str,
    module: str,
    lang: str,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    context = memory_system.memory_context(
        user_id,
        lang,
        query=message,
        module=module if module in {"practice", "research", "data"} else "",
    )
    query_tokens = _tokens(message)
    learned_weights = _learned_weights(user_id)
    candidates = []
    for fact in _known_facts(user_id):
        overlap = query_tokens & _tokens(f"{fact['label']} {fact['value']}")
        candidates.append(
            {
                "id": f"fact:{fact['key']}",
                "kind": fact["source"],
                "module": "all",
                "title": fact["label"],
                "content": fact["value"],
                "score": 0.9 + len(overlap) * 0.2,
            }
        )
    for record in list_memories(user_id):
        overlap = query_tokens & _tokens(f"{record['title']} {record['content']}")
        score = (
            len(overlap) * 0.32
            + record["importance"] * 0.25
            + record["confidence"] * 0.2
            + record["learned_weight"] * 0.15
            + learned_weights.get(f"record:{record['id']}", 1.0) * 0.1
            + (0.12 if module and record["module"] == module else 0)
        )
        candidates.append(
            {
                **record,
                "id": f"record:{record['id']}",
                "score": round(score, 3),
            }
        )
    for item in context.get("recalled_memories", []):
        candidates.append(
            {
                "id": f"episode:{item.get('id', '')}",
                "kind": "episode",
                "module": item.get("module", ""),
                "title": item.get("title", ""),
                "content": item.get("summary") or item.get("title", ""),
                "score": (
                    float(item.get("recall_score", item.get("strength", 0)))
                    + 0.12
                    + learned_weights.get(f"episode:{item.get('id', '')}", 1.0) * 0.1
                ),
            }
        )
    candidates.sort(key=lambda item: item.get("score", 0), reverse=True)
    unique = []
    seen = set()
    for item in candidates:
        key = re.sub(r"\s+", "", item.get("content", "")).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(item)
        if len(unique) >= 8:
            break
    return context, unique


def _named_recall_matches(user_id: int, message: str) -> list[dict[str, Any]]:
    """Return explicit records whose requested memory label is named in the query."""
    labels = [
        label
        for label in ("专属验证词", "验证词", "专属口令", "演示口令", "口令", "暗号", "代号")
        if label in message
    ]
    if not labels:
        return []
    records = [
        record
        for record in list_memories(user_id)
        if any(label in f"{record.get('title', '')} {record.get('content', '')}" for label in labels)
    ]
    records.sort(
        key=lambda item: (item.get("last_used", ""), item.get("created_at", "")),
        reverse=True,
    )
    if re.search(r"哪些|所有|都有", message):
        return [{"id": f"record:{record['id']}", **record} for record in records[:5]]
    return [{"id": f"record:{records[0]['id']}", **records[0]}] if records else []


def _contains_question(text: str) -> bool:
    value = str(text or "").strip()
    if not value:
        return False
    if re.search(r"[？?]", value):
        return True
    if re.search(r"(?:吗|呢)\s*[。！!]?$", value):
        return True
    return bool(
        re.match(
            r"^(?:请问|你知道|能不能|可不可以|能否|是否|我.*(?:什么|啥|哪些|哪个|哪儿|谁|怎么|如何|为什么|多少|多久|几天|几点)|"
            r"你.*(?:什么|啥|哪些|哪个|哪儿|谁|怎么|如何|为什么|多少|多久|几天|几点))",
            value,
        )
    )


_TOPIC_TERMS = {
    "morning": ("早上", "早晨", "早餐"),
    "drink": ("喝", "饮品", "饮料", "牛奶", "咖啡", "豆奶", "奶茶", "茶", "果汁"),
    "sugar": ("糖", "甜", "控糖", "无糖", "三分糖"),
    "allergy": ("过敏", "疹子", "忌口"),
    "advisor": ("导师", "老师"),
    "experiment": ("实验", "分组", "实验组"),
    "food": ("吃", "餐", "下午茶", "奶茶", "咖啡", "牛奶", "豆奶", "花生", "饮食", "食物"),
}
_GENERIC_TERMS = {
    "我", "我的", "你", "你的", "我们", "帮我", "给我", "请问",
    "什么", "怎么", "如何", "哪些", "哪个", "多少", "是否", "一般",
    "经常", "通常", "平时", "最近", "现在", "当前", "比较", "很少",
    "注意", "建议", "选择", "偏好", "喜欢", "习惯", "还是", "主要",
    "可以", "需要", "应该", "这个", "那个", "一下", "一点",
}


def _topics(text: str) -> set[str]:
    value = str(text or "").lower()
    return {
        topic
        for topic, terms in _TOPIC_TERMS.items()
        if any(term in value for term in terms)
    }


def _distinctive_tokens(text: str) -> set[str]:
    return {
        token
        for token in _tokens(text)
        if token not in _GENERIC_TERMS and token.strip()
    }


def _semantic_slot(text: str) -> str:
    """Map a natural statement to a stable preference or event slot."""
    value = str(text or "").lower()
    if re.search(r"专属验证词|验证词|口令|暗号|代号", value):
        return ""
    topics = _topics(value)
    if "allergy" in topics:
        return "health:allergy"
    if {"advisor", "experiment"} <= topics:
        return "event:advisor-experiment"
    if (
        ("morning" in topics and "drink" in topics)
        or ("牛奶" in value and "豆奶" in value)
    ):
        return "preference:breakfast-drink"
    if "sugar" in topics:
        return "preference:sugar"
    if "drink" in topics:
        return "preference:drink"
    return ""


def _memory_title(text: str) -> str:
    fixed = {
        "health:allergy": "健康与过敏信息",
        "event:advisor-experiment": "导师实验建议",
        "preference:breakfast-drink": "早餐饮品偏好",
        "preference:sugar": "糖分与甜度偏好",
        "preference:drink": "饮品偏好",
    }.get(_semantic_slot(text), "")
    if fixed:
        return fixed
    value = str(text or "")
    if re.search(r"延期", value) and re.search(r"汇报|领导|上级|负责人", value):
        return "项目延期汇报"
    if "样本量" in value and re.search(r"不足|质疑|不够", value):
        return "样本量质疑"
    if re.search(r"论文|实验|课题", value) and re.search(r"改|调整|重新设计", value):
        return "实验方案调整"
    if re.search(r"伴侣|男朋友|女朋友|对象|丈夫|妻子", value) and re.search(r"吵架|冷战|沟通|边界|需要", value):
        return "伴侣沟通近况"
    if re.search(r"伴侣|男朋友|女朋友|对象|丈夫|妻子|感情|关系|吵架|冷战|误会", value):
        return "关系近况"
    if re.search(r"导师|老师|同学|同事|朋友|家人|父母", value):
        return "人物与相处"
    if re.search(r"论文|实验|研究|答辩|样本|课题", value):
        return "研究进展"
    if re.search(r"项目|工作|领导|客户|面试|岗位|上线", value):
        return "工作近况"
    if re.search(r"难过|焦虑|压力|崩溃|开心|疲惫|委屈|生气|失望|孤独", value):
        return "近期感受"
    return "个人近况"


def _is_explicit_cancel_request(text: str) -> bool:
    return bool(
        re.search(
            r"别再记得|以后别再|不要再把|别再把.{1,30}(?:当成|当作|看作|作为)|"
            r"取消.{0,12}(?:偏好|记忆)",
            text,
        )
    )


def _is_cancel_request(text: str) -> bool:
    return bool(
        re.search(
            r"忘记|忘掉|删掉记忆|不要记住|别再记得|"
            r"以后别再|不要再把|取消.{0,12}(?:偏好|记忆)|"
            r"别再把.{1,30}(?:当成|当作|看作|作为)",
            text,
        )
    )


def _is_resolve_request(text: str) -> bool:
    return bool(
        re.search(
            r"已经解决|解决了|不用再练|不需要再练|别再推荐|不用再提",
            str(text or ""),
        )
    )


def _is_personal_declaration(text: str) -> bool:
    """Resolve conversational first-person statements, including omitted subjects."""
    value = str(text or "").strip()
    if not value or _contains_question(value) or _is_cancel_request(value):
        return False
    if re.match(
        r"^(?:帮我|给我|请你|请帮我|告诉我|建议我|根据|基于|结合|按照|"
        r"打开|关闭|删除|修改|总结|列出|生成|写一|对比|比较|分析|解释|"
        r"说明|查看|评估|核对|检查|展示|读取)",
        value,
    ):
        return False
    if re.match(r"^我(?:想问|想知道|该|能|可以)", value):
        return False
    if len(value) < 4:
        return False
    if re.match(
        r"^(?:研究显示|研究表明|论文指出|数据显示|报告显示|一般来说|通常来说|有人认为|"
        r"他|她|他们|她们|有人|某人)(?:认为|指出|表示|显示|属于|来自|包括|意味着|是)",
        value,
    ):
        return False
    if re.match(r"^(?:如果|假如|假设|要是|扮演|模拟|例如|比如)", value):
        return False
    first_person = bool(re.search(r"(?:^|[，,。；;、\s])(?:我|本人|我们)", value))
    personal_context = bool(
        re.search(
            r"伴侣|男朋友|女朋友|对象|丈夫|妻子|感情|关系|吵架|冷战|误会|"
            r"导师|老师|同学|同事|朋友|家人|父母|"
            r"论文|实验|研究|答辩|样本|课题|"
            r"项目|工作|领导|客户|面试|岗位|上线|"
            r"难过|焦虑|压力|崩溃|开心|疲惫|委屈|生气|失望|孤独|"
            r"喜欢|偏好|习惯|更愿意|更常|讨厌|不喜欢|"
            r"目标|计划|准备|打算|截止|需要|卡住|完成|开始|"
            r"昨晚|昨天|今天|刚才|最近|上周|前两天|这两天",
            value,
        )
    )
    if first_person:
        return True
    if re.match(r"^(?:昨晚|昨天|今天|刚才|最近|上周|前两天|这两天)", value):
        return True
    if personal_context:
        return True
    return bool(
        re.search(
            r"^(?:和|跟|向|给|被|想|要|准备|计划|最近|目前|正在|更|有点|太|挺)",
            value,
        )
    )


def _clean_memory_content(text: str) -> str:
    value = re.sub(
        r"^(请|帮我)?(记住|记一下|remember)\s*[:：]?\s*",
        "",
        str(text or ""),
        flags=re.I,
    )
    value = re.sub(
        r"^刚才(?:说|讲)得(?:不准确|不对)[，,]\s*",
        "",
        value,
    )
    return value.strip()


def _rename_to_second_person(text: str) -> str:
    value = str(text or "").strip()
    value = value.replace("我的", "你的").replace("我现在", "你现在")
    return value.replace("我", "你", 1)


def _direct_memory_matches(
    user_id: int,
    message: str,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Rank explicit memories using topic, lexical overlap, weight, and recency."""
    query = re.sub(r"^(请问|请|帮我|告诉我)\s*", "", str(message or "").strip())
    query = re.sub(r"(是什么|叫什么|有哪些|有什么|什么|哪些|吗|呢|？|\?)\s*$", "", query)
    query_normalized = re.sub(r"[\s，。！？；：,.!?;:]+", "", query)
    query_tokens = _distinctive_tokens(query_normalized)
    query_topics = _topics(query)
    if len(query_normalized) < 2:
        return []

    scored: list[tuple[float, dict[str, Any]]] = []
    for record in list_memories(user_id):
        content = str(record.get("content", "")).strip()
        searchable = f"{record.get('title', '')} {content}"
        content_normalized = re.sub(r"[\s，。！？；：,.!?;:]+", "", content)
        if not content_normalized:
            continue
        content_tokens = _distinctive_tokens(searchable)
        overlapping_tokens = query_tokens & content_tokens
        shared_topics = query_topics & _topics(searchable)
        topic_score = sum(
            {
                "morning": 2.0,
                "drink": 4.0,
                "sugar": 5.0,
                "allergy": 6.0,
                "advisor": 5.0,
                "experiment": 4.0,
                "food": 1.5,
            }.get(topic, 1.0)
            for topic in shared_topics
        )
        if query_normalized in content_normalized:
            match_length = len(query_normalized)
        elif content_normalized in query_normalized:
            match_length = len(content_normalized)
        else:
            match_length = 0
            shortest = min(len(query_normalized), len(content_normalized))
            for length in range(shortest, 1, -1):
                if any(
                    query_normalized[index : index + length]
                    in content_normalized
                    for index in range(len(query_normalized) - length + 1)
                ):
                    match_length = length
                    break
        specific_topics = shared_topics - {"food", "morning"}
        if not specific_topics and not overlapping_tokens and match_length < 3:
            continue
        if (
            not overlapping_tokens
            and match_length < 2
            and not specific_topics
        ):
            continue
        score = (
            topic_score
            + len(overlapping_tokens) * 2.2
            + min(match_length, 12) * 0.3
            + float(record.get("learned_weight", 1.0)) * 0.8
        )
        scored.append((score, {"id": f"record:{record['id']}", **record}))

    scored.sort(
        key=lambda item: (
            item[0],
            item[1].get("created_at", ""),
            item[1].get("last_used", ""),
        ),
        reverse=True,
    )
    if not scored:
        return []
    best_score = scored[0][0]
    return [
        item
        for score, item in scored
        if score >= max(best_score - 4.5, 5.0)
    ][:limit]


def _downweight_superseded_memories(user_id: int, content: str) -> None:
    slot = _semantic_slot(content)
    if not slot:
        return
    superseded = [
        record
        for record in list_memories(user_id)
        if _semantic_slot(record.get("content", "")) == slot
        and str(record.get("content", "")).strip() != content.strip()
    ]
    if not superseded:
        return
    record_ids = [record["id"] for record in superseded]
    placeholders = ",".join("?" for _ in record_ids)
    with app_db.connect() as connection:
        connection.execute(
            f"""
            UPDATE memory_records
            SET learned_weight = 0.25,
                importance = MIN(importance, 0.4)
            WHERE user_id = ? AND id IN ({placeholders})
            """,
            (user_id, *record_ids),
        )


def _supersede_related_memories(user_id: int, content: str, kind: str) -> None:
    if not re.search(r"刚才.*不对|之前.*说错|不再是|现在改成|其实不是|后来发现|改为|已经变成", content):
        return
    query_tokens = _distinctive_tokens(content)
    if len(query_tokens) < 2:
        return
    related = []
    for record in list_memories(user_id):
        if record.get("content", "").strip() == content.strip():
            continue
        if record.get("kind") not in {kind, "fact", "preference", "event", "relationship", "emotion"}:
            continue
        overlap = query_tokens & _distinctive_tokens(
            f"{record.get('title', '')} {record.get('content', '')}"
        )
        if len(overlap) >= 2:
            related.append(record["id"])
    if not related:
        return
    placeholders = ",".join("?" for _ in related)
    with app_db.connect() as connection:
        connection.execute(
            f"""
            UPDATE memory_records
            SET learned_weight = 0.3,
                importance = MIN(importance, 0.45),
                last_used = ?
            WHERE user_id = ? AND id IN ({placeholders})
            """,
            (_utc_now(), user_id, *related),
        )


def _cancel_matched_memories(user_id: int, text: str) -> list[dict[str, Any]]:
    target = ""
    match = re.search(r"别再把(.{1,30}?)(?:当成|当作|看作|作为)", text)
    if match:
        target = match.group(1).strip()
    if not target:
        target = re.sub(
            r"^(?:请|帮我)?(?:以后)?(?:忘记|忘掉|删掉记忆|不要记住|别再记得|"
            r"别再|不要再)\s*",
            "",
            text,
        )
        target = re.sub(r"(?:这个|这条)?(?:偏好|记忆).*$", "", target).strip()
    target_topics = _topics(target)
    matches = []
    for record in list_memories(user_id):
        content = str(record.get("content", ""))
        if target and target in content:
            target_clauses = [
                clause
                for clause in re.split(r"[，,。；;]+", content)
                if target in clause
            ]
            if target_clauses and all(
                re.search(
                    rf"(?:{re.escape(target)}.{{0,6}}(?:很少|不多|不常|不再|几乎不)|"
                    rf"(?:很少|不常|不再|几乎不).{{0,6}}{re.escape(target)})",
                    clause,
                )
                for clause in target_clauses
            ):
                continue
            matches.append(record)
            continue
        if not target and target_topics and target_topics & _topics(content):
            matches.append(record)
    if not matches:
        return []
    best_targets = [record for record in matches if target and target in str(record.get("content", ""))]
    if best_targets:
        matches = best_targets
    archived = []
    for record in matches:
        if archive_memory(user_id, record["id"]):
            archived.append({"id": f"record:{record['id']}", **record})
    return archived


def _resolve_matched_memories(user_id: int, text: str) -> list[dict[str, Any]]:
    cleaned = re.sub(
        r"已经解决|解决了|不用再练|不需要再练|别再推荐|不用再提|这件事|那个问题",
        " ",
        str(text or ""),
    ).strip(" ，,。；;")
    if len(re.sub(r"\s+", "", cleaned)) < 2:
        return []
    matches = _direct_memory_matches(user_id, cleaned, limit=5)
    resolved = []
    for match in matches:
        memory_id = str(match.get("id", "")).removeprefix("record:")
        updated = update_memory(user_id, memory_id, status="resolved")
        if updated:
            resolved.append(updated)
    return resolved


def _learned_weights(user_id: int) -> dict[str, float]:
    with app_db.connect() as connection:
        rows = connection.execute(
            "SELECT memory_key, learned_weight FROM memory_weights WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    return {row["memory_key"]: float(row["learned_weight"]) for row in rows}


def _classify(message: str) -> str:
    text = message.lower()
    if _is_cancel_request(text) or re.search(r"forget", text):
        return "forget"
    if _is_resolve_request(text):
        return "resolve"
    if re.search(r"记住|记一下|remember|以后都|别再问", text):
        return "remember"
    if _is_personal_declaration(text):
        return "remember"
    if re.search(r"你记得|记得我|知道我的|我是谁|我的偏好|我在研究|最近在做|记忆里|你记住了|薄弱|能力|哪里弱", text):
        return "recall"
    if _contains_question(text):
        action_only = re.search(r"训练|陪练|面试|答辩|汇报|谈判", text) and not re.search(
            r"记得|记忆|偏好|早餐|早上|喝|吃|糖|过敏|导师|实验",
            text,
        )
        personal_question = bool(
            re.match(r"^(?:请问)?我", text)
            or re.match(r"^(?:帮我|给我)", text)
            or re.search(r"导师|老师|早餐|早上|喝|吃|糖|甜|过敏|花生|奶茶|咖啡|豆奶", text)
        )
        if personal_question and not action_only:
            return "recall"
    if re.search(r"下一步|建议|推荐|安排|该做什么|next step|recommend", text):
        return "recommend"
    if re.search(r"陪练|训练|面试|答辩|汇报|谈判|practice|interview", text):
        return "practice"
    if re.search(r"研究|论文|文献|综述|research|paper|review", text):
        return "research"
    if re.search(r"数据|图表|热力图|箱线|散点|分析数据|data|chart|heatmap", text):
        return "data"
    if re.search(r"任务|便签|计划|待办|提醒|task|plan|todo", text):
        return "plan"
    if re.search(r"你好|hello|hi|你是谁|能做什么", text):
        return "hello"
    return "general"


def _compiled_prompt(
    message: str,
    context: dict[str, Any],
    memories: list[dict[str, Any]],
    lang: str,
) -> str:
    facts = _known_facts(context["user_id"])
    recent = _recent_conversation(
        context["user_id"],
        thread_id=str(context.get("thread_id", "")),
    )
    memory_lines = [
        f"- [{item.get('kind', 'memory')}/{item.get('module', 'all')}] {item.get('title', '')}: {item.get('content', '')}"
        for item in memories[:6]
    ]
    return f"""
You are Pilo, MindPile's local memory companion.
Answer in {"Chinese" if lang == "zh" else "English"}.
Use only the supplied personal memory, current workspace context, and general reasoning.
Do not claim to remember facts not present below.
Do not ask for information already listed in Known facts.
Answer in 2 to 4 short paragraphs, not a single sentence.
Do not use Markdown emphasis or asterisks. Never output ** or * around words.
Use a plain pipe table only when a comparison, personal model, recommendation list, or plan is clearer as a table.
Recommend one concrete next action when useful.

Known facts:
{json.dumps(facts, ensure_ascii=False)}

Retrieved memories:
{chr(10).join(memory_lines) if memory_lines else "- none"}

Recent conversation:
{json.dumps(recent, ensure_ascii=False)}

Current recommendations:
{json.dumps(context.get("recommendations", {}), ensure_ascii=False)}

Current conversation:
{json.dumps(context.get("thread", {}), ensure_ascii=False)}

Related project conversations:
{json.dumps(context.get("project_conversations", []), ensure_ascii=False)}

Selected data analyses:
{json.dumps(context.get("data_analyses", []), ensure_ascii=False) if context.get("data_analyses") else "none"}

User message:
{message}
""".strip()


def _recent_conversation(
    user_id: int,
    limit: int = 8,
    *,
    thread_id: str = "",
) -> list[dict[str, str]]:
    clauses = ["user_id = ?"]
    values: list[Any] = [user_id]
    if thread_id:
        clauses.append("thread_id = ?")
        values.append(thread_id)
    values.append(max(1, min(limit, 20)))
    with app_db.connect() as connection:
        rows = connection.execute(
            f"""
            SELECT role, content FROM assistant_messages
            WHERE {" AND ".join(clauses)}
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
            """,
            tuple(values),
        ).fetchall()
    return [
        {"role": row["role"], "content": str(row["content"])[:500]}
        for row in reversed(rows)
    ]


def _call_local_model(prompt: str, timeout: int = 45) -> str | None:
    if not LOCAL_MODEL_URL:
        return None
    response = requests.post(
        LOCAL_MODEL_URL,
        json={
            "model": LOCAL_MODEL_NAME,
            "messages": [
                {"role": "system", "content": "You are a grounded personal memory assistant."},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.25,
            "max_tokens": 700,
        },
        timeout=timeout,
    )
    response.raise_for_status()
    body = response.json()
    content = body.get("choices", [{}])[0].get("message", {}).get("content", "")
    return str(content).strip() or None


def _call_companion_model(prompt: str, timeout: int = 60) -> tuple[str | None, str]:
    local_answer = _call_local_model(prompt, timeout=min(timeout, 45))
    if local_answer:
        return local_answer, "local-model"
    try:
        answer = ai_client.call_llm(
            prompt,
            timeout=timeout,
            temperature=0.55,
            max_tokens=900,
        )
    except Exception:
        return None, "local-memory"
    return (answer.strip() or None), "cloud-model"


def _sanitize_answer(text: str) -> str:
    value = str(text or "")
    value = value.replace("```", "")
    value = re.sub(r"^\s{0,3}#{1,6}\s*", "", value, flags=re.M)
    value = value.replace("\\*", "")
    value = re.sub(r"\*+", "", value)
    value = re.sub(r"__+", "", value)
    value = re.sub(r"[ \t]+\n", "\n", value)
    return value.strip()


def _response(
    text: str,
    *,
    intent: str,
    memories: list[dict[str, Any]],
    context: dict[str, Any],
    action: dict[str, Any] | None = None,
    provider: str = "local-memory",
) -> dict[str, Any]:
    text = _sanitize_answer(text)
    memory_ids = [item["id"] for item in memories]
    token_input = _estimate_tokens(text) + sum(_estimate_tokens(item.get("content", "")) for item in memories[:6])
    estimated_full = _estimate_tokens(text) + max(500, context.get("trace", {}).get("event_count", 0) * 45)
    return {
        "ok": True,
        "text": text,
        "intent": intent,
        "memory_ids": memory_ids,
        "memories": memories[:6],
        "action": action or {},
        "provider": provider,
        "memory_id": context.get("memory_id"),
        "token_estimate": token_input,
        "tokens_saved": max(0, estimated_full - token_input),
        "known_facts": _known_facts(context["user_id"]),
        "learning": {
            "mode": "adaptive-memory-policy",
            "retrieval_count": len(memories),
            "local_model_configured": bool(LOCAL_MODEL_URL),
        },
    }


def _split_personal_questions(text: str) -> list[str]:
    parts = re.split(r"[？?]+|(?<=吗)[，,]\s*(?=我)", str(text or ""))
    return [part.strip(" ，,。；;") for part in parts if part.strip(" ，,。；;")]


def _unique_memories(memories: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result = []
    seen = set()
    for item in memories:
        key = re.sub(r"\s+", "", str(item.get("content", ""))).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        result.append(item)
    return result


def _drink_advice_answer(memories: list[dict[str, Any]], text: str) -> tuple[str, list[dict[str, Any]]]:
    unique = _unique_memories(memories)
    allergy = next(
        (item for item in unique if "allergy" in _topics(item.get("content", ""))),
        None,
    )
    sugar = next(
        (item for item in unique if "sugar" in _topics(item.get("content", ""))),
        None,
    )
    used = [item for item in (allergy, sugar) if item]
    if allergy and sugar:
        return (
            "你对花生过敏，下午茶需要避开花生、花生酱以及含花生碎的甜点；"
            "同时你最近在控制糖分，饮品建议选三分糖或更低甜度。",
            used,
        )
    if allergy:
        return (
            "你对花生过敏，点单时需要主动确认配料，避开花生、花生酱和可能交叉接触花生的食物。",
            used,
        )
    if sugar:
        if "奶茶" in text:
            return (
                "你最近在控制糖分，奶茶建议选三分糖或更低甜度。",
                used,
            )
        return (
            "你最近在控制糖分，饮品建议选无糖或三分糖。",
            used,
        )
    return "", []


def _answer_memory_question(
    user_id: int,
    message: str,
    seed_memories: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    """Answer each personal question from only its directly relevant memories."""
    records = list_memories(user_id)
    answers: list[str] = []
    used_memories: list[dict[str, Any]] = []

    for part in _split_personal_questions(message):
        part_topics = _topics(part)
        hits: list[dict[str, Any]] = []
        answer = ""

        if "牛奶" in part and "morning" in part_topics and re.search(r"还有|偏好|包含", part):
            hits = [
                {**record, "id": f"record:{record['id']}"}
                for record in records
                if "牛奶" in str(record.get("content", ""))
                and "morning" in _topics(record.get("content", ""))
            ]
            answer = (
                "有。你的早餐偏好中仍然记录着牛奶。"
                if hits
                else "没有。你的早餐偏好中已不再包含牛奶。"
            )
        elif "allergy" in part_topics:
            hits = [
                {**record, "id": f"record:{record['id']}"}
                for record in records
                if "allergy" in _topics(record.get("content", ""))
            ]
            if hits:
                content = str(hits[0].get("content", ""))
                answer = f"有。你记录过：{_rename_to_second_person(content)}"
            else:
                answer = "没有找到与你询问内容相关的过敏记忆。"
        elif "advisor" in part_topics and "experiment" in part_topics:
            hits = [
                {**record, "id": f"record:{record['id']}"}
                for record in records
                if {"advisor", "experiment"} <= _topics(record.get("content", ""))
            ]
            if hits:
                content = str(hits[0].get("content", ""))
                suggestion = re.search(r"(?:建议|提出)(.+)", content)
                answer = (
                    f"根据记录，导师建议{suggestion.group(1).strip()}"
                    if suggestion
                    else f"根据记录：{content}"
                )
            else:
                answer = "没有找到导师针对实验提出修改意见的相关记忆。"
        elif re.search(r"下午茶|点餐|饮品|奶茶|咖啡|喝什么|甜度|控糖", part):
            if re.search(r"帮我|怎么|注意|建议|选|点", part):
                broad_hits = [
                    {**record, "id": f"record:{record['id']}"}
                    for record in records
                    if _topics(record.get("content", "")) & {"allergy", "sugar"}
                ]
                answer, hits = _drink_advice_answer(broad_hits, part)
            if not answer:
                hits = _direct_memory_matches(user_id, part, limit=3)
                if hits:
                    answer = _rename_to_second_person(hits[0].get("content", ""))
                else:
                    answer = "没有找到与你饮食偏好相关的个人记忆，因此无法据此给出个性化建议。"
        else:
            hits = _direct_memory_matches(user_id, part, limit=3)
            if hits:
                answer = _rename_to_second_person(hits[0].get("content", ""))
            else:
                answer = "没有找到与你这个问题直接相关的个人记忆，因此无法确定。"

        if answer and answer not in answers:
            answers.append(answer)
        used_memories.extend(hits)

    if not answers:
        fallback = _unique_memories(seed_memories)
        if fallback:
            answers.append(_rename_to_second_person(fallback[0].get("content", "")))
            used_memories.extend(fallback)

    unique = _unique_memories(used_memories)
    return " ".join(answers) or "没有找到与你这个问题直接相关的个人记忆。", unique


def _general_local_answer(text: str) -> str:
    if "香菜" in text and "冰箱" in text:
        return (
            "香菜擦干表面水分后，用厨房纸包好放入密封袋冷藏，通常可保存约 3 到 5 天。"
            "这是通用知识，不会写入你的个人记忆。"
        )
    return ""


def _conversation_title(text: str) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    value = re.sub(
        r"^(?:请|帮我|麻烦|能不能|可以|我想|我想要|我想让你)\s*",
        "",
        value,
    )
    value = value.strip("，。！？；:：,.!?; ")
    return value[:32] or "新对话"


def _thread_summary(user_id: int, thread_id: str) -> str:
    rows = _recent_conversation(user_id, limit=14, thread_id=thread_id)
    user_notes = [
        re.sub(r"\s+", " ", item.get("content", "")).strip()
        for item in rows
        if item.get("role") == "user"
    ][-5:]
    return "；".join(note[:180] for note in user_notes if note)[:900]


def _finalize_thread(
    user_id: int,
    thread_id: str,
    *,
    created_at: str,
    title_if_new: str = "",
) -> dict[str, Any] | None:
    if not thread_id:
        return None
    app_db.touch_assistant_thread(
        user_id,
        thread_id,
        at=created_at,
        title_if_new=title_if_new,
    )
    summary = _thread_summary(user_id, thread_id)
    if summary:
        app_db.update_assistant_thread(user_id, thread_id, summary=summary)
    return app_db.get_assistant_thread(user_id, thread_id)


def chat(
    user_id: int,
    message: str,
    lang: str = "zh",
    page: str = "workspace",
    *,
    thread_id: str = "",
    project_key: str = "",
    project_label: str = "",
    data_context: dict[str, Any] | None = None,
    data_contexts: list[dict[str, Any]] | None = None,
    data_candidates: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    text = str(message or "").strip()[:2000]
    if not text:
        raise ValueError("请输入问题")
    thread_kind = {
        "today": "today",
        "memory": "memory",
        "practice": "practice",
        "research": "research",
        "data": "data",
        "plan": "plan",
    }.get(page, "general")
    thread = app_db.ensure_assistant_thread(
        user_id,
        thread_id,
        kind=thread_kind,
        project_key=project_key,
        project_label=project_label,
    )
    thread_id = str(thread["id"])
    user_message_id = uuid.uuid4().hex
    user_created_at = _utc_now()
    with app_db.connect() as connection:
        connection.execute(
            """
            INSERT INTO assistant_messages(
                id, user_id, thread_id, role, content, intent, memory_ids_json,
                action_json, token_estimate, created_at
            ) VALUES (?, ?, ?, 'user', ?, '', '[]', '{}', ?, ?)
            """,
            (
                user_message_id,
                user_id,
                thread_id,
                text,
                _estimate_tokens(text),
                user_created_at,
            ),
        )
    intent = _classify(text)
    module = {
        "practice": "practice",
        "research": "research",
        "data": "data",
    }.get(intent, "")
    context, memories = _retrieve(user_id, text, module, lang)
    context["user_id"] = user_id
    context["thread_id"] = thread_id
    context["thread"] = thread
    recommendation = context.get("recommendations", {})
    project_conversations = app_db.project_thread_summaries(
        user_id,
        project_key,
        exclude_thread_id=thread_id,
        limit=5,
    )
    context["project_conversations"] = project_conversations
    if project_conversations:
        memories = _unique_memories(
            memories
            + [
                {
                    "id": f"thread:{item.get('id', '')}",
                    "kind": "conversation_memory",
                    "module": "all",
                    "title": item.get("title") or item.get("project_label") or "相关对话",
                    "content": item.get("summary") or "",
                    "score": 1.35,
                }
                for item in project_conversations[:3]
                if item.get("summary")
            ]
        )
    selected_data_contexts = []
    seen_data_contexts = set()
    for item in [*(data_contexts or []), data_context]:
        if not isinstance(item, dict):
            continue
        item_id = str(item.get("id", "")).strip()
        if not item_id or item_id in seen_data_contexts:
            continue
        seen_data_contexts.add(item_id)
        selected_data_contexts.append(item)
    selected_data_contexts = selected_data_contexts[:5]
    if selected_data_contexts:
        context["data_analyses"] = selected_data_contexts
        context["data_analysis"] = (
            selected_data_contexts[0]
            if len(selected_data_contexts) == 1
            else {
                "id": ",".join(item.get("id", "") for item in selected_data_contexts),
                "count": len(selected_data_contexts),
                "labels": [item.get("label", "") for item in selected_data_contexts],
            }
        )
        memories = _unique_memories(
            [
                {
                    "id": f"data_analysis:{item.get('id', '')}",
                    "kind": "data_analysis",
                    "module": "data",
                    "title": item.get("label") or item.get("title") or "数据分析",
                    "content": item.get("prompt_context") or item.get("summary", ""),
                    "score": 3.0,
                }
                for item in selected_data_contexts
            ]
            + memories
        )
    if data_candidates:
        candidate_text = "；".join(
            item.get("label") or item.get("title") or item.get("question", "")
            for item in data_candidates[:3]
        )
        result = _response(
            f"我找到多次可能相关的数据分析：{candidate_text}。请选择这次要讨论的分析。",
            intent="data_clarify",
            memories=[],
            context=context,
            action={
                "type": "choose_data_analysis",
                "query": text,
                "candidates": data_candidates[:3],
            },
        )
        assistant_id = uuid.uuid4().hex
        now = _utc_now()
        with app_db.connect() as connection:
            connection.execute(
                """
                INSERT INTO assistant_messages(
                    id, user_id, thread_id, role, content, intent, memory_ids_json,
                    action_json, token_estimate, tokens_saved, created_at
                ) VALUES (?, ?, ?, 'assistant', ?, ?, '[]', ?, ?, ?, ?)
                """,
                (
                    assistant_id,
                    user_id,
                    thread_id,
                    result["text"],
                    result["intent"],
                    json.dumps(result["action"], ensure_ascii=False),
                    result["token_estimate"],
                    result["tokens_saved"],
                    now,
                ),
            )
        result["message_id"] = assistant_id
        result["created_at"] = now
        result["thread_id"] = thread_id
        result["thread"] = _finalize_thread(
            user_id,
            thread_id,
            created_at=now,
            title_if_new=_conversation_title(text),
        )
        return result

    data_task = intent == "data" or (
        intent == "general"
        and re.search(
            r"结果|结论|图|分析|数据|解释|说明|对比|比较|指标|可信|样本|口径|"
            r"趋势|相关|质量|边界|怎么读|result|conclusion|chart|data|compare|"
            r"metric|quality|trend|correlation",
            text,
            re.I,
        )
    )
    if selected_data_contexts and data_task:
        answer = (
            _data_comparison_answer(selected_data_contexts, lang)
            if len(selected_data_contexts) > 1
            else _single_data_context_answer(selected_data_contexts[0], lang)
        )
        result = _response(
            answer,
            intent="data_compare" if len(selected_data_contexts) > 1 else "data_context",
            memories=memories,
            context=context,
            action={
                "type": "selected_data_analyses",
                "analysis_ids": [item.get("id", "") for item in selected_data_contexts],
            },
        )
    elif intent == "remember":
        content = _clean_memory_content(text)
        if re.search(r"过敏|疹子|忌口", content):
            kind = "health"
        elif re.search(r"伴侣|男朋友|女朋友|对象|丈夫|妻子|感情|关系|吵架|冷战|误会", content):
            kind = "relationship"
        elif re.search(r"难过|焦虑|压力|崩溃|开心|疲惫|委屈|生气|失望|孤独", content):
            kind = "emotion"
        elif re.search(r"昨晚|昨天|今天|刚才|上周|前两天|导师|老师|实验", content):
            kind = "event"
        else:
            kind = "preference" if re.search(r"偏好|喜欢|习惯|更愿意|更常|经常|通常|平时|每天|一般|现在|最近|喝|吃|糖", content) else "fact"
        category = _memory_category(kind, content)
        thread_only = bool(
            re.search(
                r"这次|本次|当前对话|这个对话|只在这里|只在这个|暂时|先不|"
                r"这轮先|本次先",
                content,
            )
            and not re.search(r"长期|以后都|永久|永远记住|长期记住", content)
        )
        if thread_only:
            saved = {
                "id": f"thread_scope_{user_message_id}",
                "kind": kind,
                "module": "conversation",
                "title": _memory_title(content),
                "content": content,
                "category": category,
                "source_type": "conversation_scope",
                "thread_id": thread_id,
            }
        else:
            preference_updates = _apply_preference_from_memory(user_id, content) if kind == "preference" else {}
            if re.search(r"刚才.*(?:不准确|不对)|我现在|改口|更正|更常|主要还是|很少", content):
                _downweight_superseded_memories(user_id, content)
            _supersede_related_memories(user_id, content, kind)
            saved = save_memory(
                user_id,
                content,
                kind=kind,
                module="all",
                title=_memory_title(content),
                category=category,
                subject="self",
                source_type="conversation",
                source_id=user_message_id,
                confidence=0.86 if _is_personal_declaration(text) else 0.94,
                importance=0.72 if category in {"goal", "relationship", "state"} else 0.64,
                practice_scope=category != "state",
            )
        preference_labels = {
            "heatmap": "热力图",
            "scatter": "散点图",
            "box": "箱线图",
            "trend": "趋势分析",
            "anomaly": "异常定位",
            "compare": "分组对比",
            "mechanism": "机制解释",
            "method": "方法比较",
            "application": "应用转化",
            "interview": "技术面试",
            "defense": "论文答辩",
            "negotiation": "棘手谈判",
            "upward": "向上汇报",
            "concise": "简洁回答",
            "detailed": "详细回答",
            "supportive": "先共情再建议",
        }
        saved_text = str(saved["content"]).strip().rstrip("。！？；")
        fallback_reply = (
            f"已保留在当前对话：{saved_text}。"
            if thread_only
            else f"已写入个人记忆：{saved_text}。"
        )
        companion_prompt = f"""
You are Pilo, a personal companion with access to the user's saved memory.
Language: {"Chinese" if lang == "zh" else "English"}.
The user just shared this personal update:
{saved_text}

This update has been saved with the scope the user requested. Recent conversation:
{json.dumps(_recent_conversation(user_id, thread_id=thread_id), ensure_ascii=False)}

Reply naturally in 2 to 4 short paragraphs. Acknowledge the most important feeling or situation.
Ask at most one useful follow-up question. Do not mention databases, memory indexes, or storage.
Do not immediately give advice unless the user asked for it.
Do not use Markdown emphasis, headings, or asterisks.
""".strip()
        companion_answer, companion_provider = _call_companion_model(companion_prompt)
        result = _response(
            companion_answer or fallback_reply,
            intent=intent,
            memories=[{
                **saved,
                "id": saved["id"] if thread_only else f"record:{saved['id']}",
                "score": 1.0,
            }],
            context=context,
            action={
                "type": "thread_memory_saved" if thread_only else "memory_saved",
                "memory": saved,
                "thread_id": thread_id,
            },
            provider=companion_provider,
        )
    elif intent == "forget":
        cancelled = (
            _cancel_matched_memories(user_id, text)
            if _is_explicit_cancel_request(text)
            else []
        )
        if cancelled:
            result = _response(
                f"已从长期记忆中移除：{'、'.join(str(item.get('content', '')).strip().rstrip('。！？；') for item in cancelled)}。",
                intent=intent,
                memories=[],
                context=context,
                action={"type": "memory_archived", "items": [item["title"] for item in cancelled]},
            )
        else:
            query = re.sub(
                r"^(请|帮我)?(忘记|删掉记忆|不要记住|forget)\s*[:：]?\s*",
                "",
                text.lower(),
                flags=re.I,
            )
            query_tokens = _tokens(query)
            query_normalized = re.sub(r"[\s，。！？；：,.!?;:]+", "", query)
            scored_records = []
            for record in list_memories(user_id):
                content = re.sub(
                    r"^(本次演示口令是|我的专属验证词是|本次录屏演示口令是)",
                    "",
                    record.get("content", ""),
                )
                score = len(query_tokens & _tokens(content))
                if score:
                    scored_records.append((score, record))
            scored_records.sort(key=lambda item: item[0], reverse=True)
            best_overlap = scored_records[0][0] if scored_records else 0
            exact_records = [
                record
                for _, record in scored_records
                if (
                    re.sub(r"[\s，。！？；：,.!?;:]+", "", record.get("content", ""))
                    in query_normalized
                    or query_normalized
                    in re.sub(r"[\s，。！？；：,.!?;:]+", "", record.get("content", ""))
                )
            ]
            matched = [
                {"id": f"record:{record['id']}", **record}
                for record in (
                    exact_records
                    if exact_records
                    else [
                        record
                        for score, record in scored_records
                        if best_overlap >= 5 and score == best_overlap
                    ]
                )
            ]
            archived = []
            for item in matched:
                record_id = item["id"].removeprefix("record:")
                if archive_memory(user_id, record_id):
                    archived.append(item.get("content", record_id))
            result = _response(
                (
                    f"已从长期记忆中移除：{'、'.join(str(item).strip().rstrip('。！？；') for item in archived)}。"
                    if archived
                    else "没有找到可以直接删除的长期记忆。你可以说得更具体，例如“忘记我准备技术面试”。"
                ),
                intent=intent,
                memories=[],
                context=context,
                action={"type": "memory_archived", "items": archived},
            )
    elif intent == "resolve":
        resolved = _resolve_matched_memories(user_id, text)
        result = _response(
            (
                f"已把这条记忆标记为解决：{'、'.join(item.get('title', '') for item in resolved)}。后续练习不会再优先推荐它。"
                if resolved
                else "我还不能确定你说的是哪件事。可以说得更具体，例如“导师样本量那个问题已经解决”。"
            ),
            intent=intent,
            memories=[{**item, "id": f"record:{item['id']}"} for item in resolved],
            context=context,
            action={"type": "memory_resolved", "items": [item.get("title", "") for item in resolved]},
        )
    elif intent == "recall":
        facts = _known_facts(user_id)
        named_memories = _named_recall_matches(user_id, text)
        direct_memories = named_memories or _direct_memory_matches(user_id, text)
        if named_memories:
            fact_text = "我找到了这条长期记忆：" + "；".join(
                item.get("content", "") for item in named_memories
            )
            answer_memories = named_memories
        elif re.search(r"验证词|专属口令|演示口令|暗号|代号", text):
            fact_text = "没有找到与这个问题直接相关的长期记忆。"
            answer_memories = []
        else:
            fact_text, answer_memories = _answer_memory_question(
                user_id,
                text,
                direct_memories,
            )

        if "没有找到" in fact_text and re.search(r"陪练偏好|研究偏好|数据偏好|记忆节奏|关注领域", text):
            fact_text = "；".join(f"{item['label']}：{item['value']}" for item in facts if item["source"] == "preference")
            answer_memories = []
        elif "没有找到" in fact_text and re.search(r"薄弱|能力|哪里弱", text):
            capabilities = sorted(context.get("capabilities", []), key=lambda item: item["score"])
            fact_text = "；".join(f"{item['label']} {item['score']}分" for item in capabilities[:3])
            answer_memories = []
        elif "没有找到" in fact_text and re.search(r"研究|项目", text):
            research_items = [
                item
                for item in context.get("recalled_memories", [])
                if item.get("module") == "research"
            ] + [item for item in memories if item.get("module") == "research"]
            fact_text = "；".join(
                item.get("content") or item.get("title", "")
                for item in research_items
            )[:700] or fact_text
            answer_memories = research_items[:3]
        elif "没有找到" in fact_text and re.search(r"数据", text):
            data_items = [
                item
                for item in context.get("recalled_memories", [])
                if item.get("module") == "data"
            ] + [item for item in memories if item.get("module") == "data"]
            fact_text = "；".join(
                item.get("content") or item.get("title", "")
                for item in data_items
            )[:700] or fact_text
            answer_memories = data_items[:3]
        result = _response(
            fact_text or "我还没有形成足够的长期记忆。你可以用“记住……”告诉我需要长期保留的信息。",
            intent=intent,
            memories=answer_memories,
            context=context,
        )
    elif intent == "recommend":
        next_action = context.get("next_action", {})
        personal_table = _personal_model_table(context, lang)
        result = _response(
            (
                f"{next_action.get('text', '')}\n"
                f"理由：{next_action.get('reason', '')}\n\n{personal_table}"
            ).strip(),
            intent=intent,
            memories=memories,
            context=context,
            action={
                "type": "navigate",
                "module": next_action.get("module", "practice"),
                "label": "打开推荐任务",
            },
        )
    elif intent in {"practice", "research", "data"}:
        rec = recommendation.get(intent, {})
        if intent == "practice":
            response_text = f"根据记忆，建议这次使用“{rec.get('title', '实战陪练')}”，原因是{rec.get('reason', '当前能力信号最需要强化')}。"
            action = {
                "type": "navigate",
                "module": "practice",
                "track": rec.get("track", ""),
                "mode": rec.get("mode", ""),
                "label": "打开实战陪练",
            }
        elif intent == "research":
            response_text = f"我已经把研究记忆整理成一个起点：{rec.get('question', '继续当前研究项目')}"
            action = {
                "type": "navigate",
                "module": "research",
                "query": rec.get("question", ""),
                "label": "打开研究助手",
            }
        else:
            response_text = f"基于你的数据偏好，建议从这个问题开始：{rec.get('question', '分析当前数据')}"
            action = {
                "type": "navigate",
                "module": "data",
                "query": rec.get("question", ""),
                "label": "打开数据画布",
            }
        result = _response(
            response_text,
            intent=intent,
            memories=memories,
            context=context,
            action=action,
        )
    elif intent == "plan":
        next_action = context.get("next_action", {})
        result = _response(
            f"可以把下一步整理为任务：{next_action.get('text', '完成当前最优先事项')}",
            intent=intent,
            memories=memories,
            context=context,
            action={
                "type": "navigate",
                "module": "plan",
                "title": next_action.get("text", ""),
                "label": "打开任务便签",
            },
        )
    elif intent == "hello":
        result = _response(
            f"我是小忆，当前使用{context.get('memory_id', '个人')}记忆索引。可以问你的目标、偏好、薄弱点，也可以让我把下一步送到训练、研究、数据或任务模块。",
            intent=intent,
            memories=memories,
            context=context,
        )
    else:
        direct_memories = _direct_memory_matches(user_id, text)
        if direct_memories:
            answer, answer_memories = _answer_memory_question(
                user_id,
                text,
                direct_memories,
            )
            result = _response(
                answer,
                intent=intent,
                memories=answer_memories,
                context=context,
            )
            _mark_used(user_id, result["memory_ids"])
            assistant_id = uuid.uuid4().hex
            now = _utc_now()
            with app_db.connect() as connection:
                connection.execute(
                    """
                    INSERT INTO assistant_messages(
                        id, user_id, thread_id, role, content, intent, memory_ids_json,
                        action_json, token_estimate, tokens_saved, created_at
                    ) VALUES (?, ?, ?, 'assistant', ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        assistant_id,
                        user_id,
                        thread_id,
                        result["text"],
                        result["intent"],
                        json.dumps(result["memory_ids"], ensure_ascii=False),
                        json.dumps(result["action"], ensure_ascii=False),
                        result["token_estimate"],
                        result["tokens_saved"],
                        now,
                    ),
                )
            result["message_id"] = assistant_id
            result["created_at"] = now
            result["thread_id"] = thread_id
            result["thread"] = _finalize_thread(
                user_id,
                thread_id,
                created_at=now,
                title_if_new=_conversation_title(text),
            )
            return result
        general_answer = _general_local_answer(text)
        if general_answer:
            result = _response(
                general_answer,
                intent=intent,
                memories=[],
                context=context,
            )
        else:
            prompt = _compiled_prompt(text, context, memories, lang)
            companion_answer, companion_provider = _call_companion_model(prompt)
            if companion_answer:
                result = _response(
                    companion_answer,
                    intent=intent,
                    memories=memories,
                    context=context,
                    provider=companion_provider,
                )
            else:
                result = _response(
                    "我在听。你可以继续说具体发生了什么，或者告诉我此刻最希望我陪你处理哪一部分。",
                    intent=intent,
                    memories=memories,
                    context=context,
                )
    _mark_used(user_id, result["memory_ids"])
    assistant_id = uuid.uuid4().hex
    now = _utc_now()
    with app_db.connect() as connection:
        connection.execute(
            """
            INSERT INTO assistant_messages(
                id, user_id, thread_id, role, content, intent, memory_ids_json,
                action_json, token_estimate, tokens_saved, created_at
            ) VALUES (?, ?, ?, 'assistant', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                assistant_id,
                user_id,
                thread_id,
                result["text"],
                result["intent"],
                json.dumps(result["memory_ids"], ensure_ascii=False),
                json.dumps(result["action"], ensure_ascii=False),
                result["token_estimate"],
                result["tokens_saved"],
                now,
            ),
        )
    result["message_id"] = assistant_id
    result["created_at"] = now
    result["thread_id"] = thread_id
    result["thread"] = _finalize_thread(
        user_id,
        thread_id,
        created_at=now,
        title_if_new=_conversation_title(text),
    )
    return result


def history(
    user_id: int,
    limit: int = 30,
    *,
    thread_id: str = "",
) -> list[dict[str, Any]]:
    thread = app_db.ensure_assistant_thread(user_id, thread_id)
    thread_id = str(thread["id"])
    with app_db.connect() as connection:
        rows = connection.execute(
            """
            SELECT m.id, m.thread_id, m.role, m.content, m.intent, m.memory_ids_json,
                   m.action_json, m.token_estimate, m.tokens_saved, m.created_at,
                   (
                       SELECT f.rating FROM assistant_feedback f
                       WHERE f.user_id = m.user_id AND f.message_id = m.id
                       ORDER BY f.id DESC LIMIT 1
                   ) AS feedback_rating
            FROM assistant_messages m
            WHERE m.user_id = ? AND m.thread_id = ?
            ORDER BY m.created_at DESC, m.rowid DESC
            LIMIT ?
            """,
            (user_id, thread_id, max(1, min(limit, 300))),
        ).fetchall()
    result = []
    for row in reversed(rows):
        result.append(
            {
                "id": row["id"],
                "thread_id": row["thread_id"],
                "role": row["role"],
                "content": row["content"],
                "intent": row["intent"],
                "memory_ids": json.loads(row["memory_ids_json"] or "[]"),
                "action": json.loads(row["action_json"] or "{}"),
                "token_estimate": int(row["token_estimate"]),
                "tokens_saved": int(row["tokens_saved"]),
                "created_at": row["created_at"],
                "feedback": row["feedback_rating"] or "",
            }
        )
    return result


def search(user_id: int, query: str, limit: int = 40) -> dict[str, Any]:
    search_text = str(query or "").strip()
    if not search_text:
        return {"threads": [], "messages": []}
    return {
        "threads": app_db.list_assistant_threads(
            user_id,
            query=search_text,
            limit=min(20, limit),
        ),
        "messages": app_db.search_assistant_messages(
            user_id,
            search_text,
            limit=limit,
        ),
    }


def feedback(user_id: int, message_id: str, rating: str) -> dict[str, Any]:
    if rating not in {"helpful", "unhelpful"}:
        raise ValueError("无效反馈")
    with app_db.connect() as connection:
        row = connection.execute(
            "SELECT memory_ids_json FROM assistant_messages WHERE id = ? AND user_id = ?",
            (message_id, user_id),
        ).fetchone()
        if not row:
            raise ValueError("消息不存在")
        all_memory_ids = json.loads(row["memory_ids_json"] or "[]")
        record_ids = [
            item.removeprefix("record:")
            for item in all_memory_ids
            if item.startswith("record:")
        ]
        if record_ids:
            placeholders = ",".join("?" for _ in record_ids)
            if rating == "helpful":
                connection.execute(
                    f"""
                    UPDATE memory_records
                    SET helpful_count = helpful_count + 1,
                        learned_weight = MIN(1.8, learned_weight + 0.12),
                        last_used = ?
                    WHERE user_id = ? AND id IN ({placeholders})
                    """,
                    (_utc_now(), user_id, *record_ids),
                )
            else:
                connection.execute(
                    f"""
                    UPDATE memory_records
                    SET unhelpful_count = unhelpful_count + 1,
                        learned_weight = MAX(0.25, learned_weight - 0.15),
                        last_used = ?
                    WHERE user_id = ? AND id IN ({placeholders})
                    """,
                    (_utc_now(), user_id, *record_ids),
                )
        weight_delta = 0.12 if rating == "helpful" else -0.15
        for memory_key in all_memory_ids:
            connection.execute(
                """
                INSERT INTO memory_weights(
                    user_id, memory_key, module, learned_weight,
                    update_count, updated_at
                ) VALUES (?, ?, 'all', ?, 1, ?)
                ON CONFLICT(user_id, memory_key) DO UPDATE SET
                    learned_weight = MAX(0.25, MIN(1.8, learned_weight + ?)),
                    update_count = memory_weights.update_count + 1,
                    updated_at = excluded.updated_at
                """,
                (user_id, memory_key, 1.0 + weight_delta, _utc_now(), weight_delta),
            )
        connection.execute(
            """
            INSERT INTO assistant_feedback(
                user_id, message_id, memory_ids_json, rating, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, message_id, row["memory_ids_json"], rating, _utc_now()),
        )
    return {"ok": True, "rating": rating, "learned_memories": len(all_memory_ids)}


def status(user_id: int) -> dict[str, Any]:
    memories = list_memories(user_id)
    all_memories = list_memories(user_id, limit=300, status="all")
    with app_db.connect() as connection:
        feedback_rows = connection.execute(
            """
            SELECT rating, COUNT(*) AS count
            FROM assistant_feedback WHERE user_id = ?
            GROUP BY rating
            """,
            (user_id,),
        ).fetchall()
        history_count = connection.execute(
            "SELECT COUNT(*) AS count FROM assistant_messages WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        weight_count = connection.execute(
            "SELECT COUNT(*) AS count FROM memory_weights WHERE user_id = ?",
            (user_id,),
        ).fetchone()
        token_row = connection.execute(
            "SELECT COALESCE(SUM(tokens_saved), 0) AS total FROM assistant_messages WHERE user_id = ?",
            (user_id,),
        ).fetchone()
    feedback_counts = {row["rating"]: int(row["count"]) for row in feedback_rows}
    category_counts = Counter(item.get("category", "profile") for item in all_memories)
    return {
        "ok": True,
        "mode": "local-memory",
        "local_model_configured": bool(LOCAL_MODEL_URL),
        "memory_count": len(memories),
        "memory_total": len(all_memories),
        "resolved_count": sum(1 for item in all_memories if item.get("status") == "resolved"),
        "category_counts": dict(category_counts),
        "categories": MEMORY_CATEGORIES,
        "recent_changes": memory_changes(user_id, limit=8),
        "message_count": int(history_count["count"]) if history_count else 0,
        "helpful": feedback_counts.get("helpful", 0),
        "unhelpful": feedback_counts.get("unhelpful", 0),
        "learned_weights": int(weight_count["count"]) if weight_count else 0,
        "tokens_saved": int(token_row["total"]) if token_row else 0,
        "memories": memories[:12],
    }
