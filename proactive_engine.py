# -*- coding: utf-8 -*-
"""Local, explainable proactive insight policy for MindPile."""

from __future__ import annotations

import hashlib
import math
from collections import Counter
from datetime import date, datetime, timezone
from typing import Any

import app_db
import memory_system


PRACTICE_TRACK_BY_CAPABILITY = {
    "structure": "upward",
    "pressure": "interview",
    "accuracy": "defense",
    "adaptability": "crisis",
    "data": "interview",
    "execution": "upward",
}


def _lang(value: str | None) -> str:
    return "en" if str(value or "").lower().startswith("en") else "zh"


def _parse_time(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value or "").replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed
    except (TypeError, ValueError):
        return None


def _parse_date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value or "")[:10])
    except (TypeError, ValueError):
        return None


def _safe_number(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    return number if math.isfinite(number) else default


def _stable_insight_key(user_id: int, category: str, subject: str) -> str:
    raw = f"{user_id}|{category}|{subject}".encode("utf-8")
    return "proactive_" + hashlib.sha1(raw).hexdigest()[:18]


def _event_payload(event: dict[str, Any]) -> dict[str, Any]:
    value = event.get("payload")
    return value if isinstance(value, dict) else {}


def _practice_blindspots(events: list[dict[str, Any]]) -> tuple[str, int, str]:
    counter: Counter[str] = Counter()
    track_counter: Counter[str] = Counter()
    for event in events:
        if event.get("module") != "practice":
            continue
        payload = _event_payload(event)
        if payload.get("track"):
            track_counter[str(payload["track"])] += 1
        for item in payload.get("blindspots", []) or []:
            text = str(item or "").strip()
            if text:
                counter[text] += 1
    if not counter:
        return "", 0, track_counter.most_common(1)[0][0] if track_counter else ""
    subject, count = counter.most_common(1)[0]
    return subject, count, track_counter.most_common(1)[0][0] if track_counter else ""


def _feedback_policy(user_id: int) -> tuple[set[str], dict[str, float]]:
    records = app_db.list_proactive_feedback(user_id, 120)
    now = datetime.now(timezone.utc)
    suppressed: set[str] = set()
    category_score: Counter[str] = Counter()
    for item in records:
        created = _parse_time(item.get("created_at"))
        age_hours = (
            (now - created).total_seconds() / 3600 if created else 999
        )
        action = str(item.get("action", ""))
        if action == "dismissed" and age_hours < 24:
            suppressed.add(str(item.get("insight_key", "")))
        if action == "accepted" and age_hours < 6:
            suppressed.add(str(item.get("insight_key", "")))
        if action == "accepted":
            category_score[str(item.get("category", "general"))] += 1
        elif action == "dismissed":
            category_score[str(item.get("category", "general"))] -= 0.6
    return suppressed, {
        key: max(-1.5, min(1.5, value * 0.16))
        for key, value in category_score.items()
    }


def _make_insight(
    user_id: int,
    *,
    category: str,
    subject: str,
    title: str,
    body: str,
    reason: str,
    module: str,
    action_label: str,
    action: dict[str, Any],
    severity: int,
    evidence: list[str],
) -> dict[str, Any]:
    key = _stable_insight_key(user_id, category, subject)
    return {
        "id": key,
        "category": category,
        "title": title,
        "body": body,
        "reason": reason,
        "module": module,
        "action_label": action_label,
        "action": {"module": module, **action},
        "severity": max(1, min(5, int(severity))),
        "evidence": [str(item)[:120] for item in evidence if str(item).strip()][:4],
    }


def build_proactive_insights(
    user: dict[str, Any],
    lang: str = "zh",
    *,
    plans: list[dict[str, Any]] | None = None,
    research: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    lang = _lang(lang)
    user_id = int(user["id"])
    preferences = user.get("preferences") if isinstance(user.get("preferences"), dict) else {}
    policy = str(preferences.get("proactivity", "balanced"))
    max_items = 1 if policy == "quiet" else 4 if policy == "active" else 3
    events = app_db.list_events(user_id, 240)
    context = memory_system.memory_context(user_id, lang)
    capabilities = {
        str(item.get("key")): float(item.get("score", 0))
        for item in context.get("capabilities", [])
    }
    weakest_key, weakest_score = min(
        capabilities.items(),
        key=lambda item: item[1],
    ) if capabilities else ("structure", 55.0)
    weakest_label = next(
        (
            str(item.get("label"))
            for item in context.get("capabilities", [])
            if item.get("key") == weakest_key
        ),
        weakest_key,
    )
    candidates: list[dict[str, Any]] = []
    today = date.today()

    active_plans = [
        item
        for item in (plans or [])
        if isinstance(item, dict)
        and not item.get("archived")
        and _safe_number(item.get("done", 0)) < max(1.0, _safe_number(item.get("total", 1), 1.0))
    ]
    dated_plans = [
        (plan_date, plan)
        for plan in active_plans
        if (plan_date := _parse_date(plan.get("due")))
    ]
    if dated_plans:
        next_date, next_plan = min(dated_plans, key=lambda item: item[0])
        days_left = (next_date - today).days
        if days_left <= 3:
            title = (
                f"任务今天到期：{next_plan.get('title', '')}"
                if days_left == 0 and lang == "zh"
                else f"任务已过期：{next_plan.get('title', '')}"
                if days_left < 0 and lang == "zh"
                else f"截止临近：{next_plan.get('title', '')}"
                if lang == "zh"
                else (
                    f"Due today: {next_plan.get('title', '')}"
                    if days_left == 0
                    else f"Overdue: {next_plan.get('title', '')}"
                    if days_left < 0
                    else f"Deadline approaching: {next_plan.get('title', '')}"
                )
            )
            done_count = int(_safe_number(next_plan.get("done")))
            total_count = max(1, int(_safe_number(next_plan.get("total"), 1.0)))
            body = (
                f"目前完成 {done_count}/{total_count} 步。Pilo 建议先完成下一项可验证动作。"
                if lang == "zh"
                else f"{done_count}/{total_count} steps are complete. Finish the next verifiable action first."
            )
            candidates.append(
                _make_insight(
                    user_id,
                    category="deadline",
                    subject=str(next_plan.get("id") or next_plan.get("title") or ""),
                    title=title,
                    body=body,
                    reason=(
                        f"截止日期 {next_date.isoformat()}，剩余 {days_left} 天"
                        if lang == "zh"
                        else f"Due {next_date.isoformat()}, {days_left} days remaining"
                    ),
                    module="plan",
                    action_label="继续这项任务" if lang == "zh" else "Continue this task",
                    action={
                        "title": str(next_plan.get("title", "")),
                        "plan_id": str(next_plan.get("id", "")),
                    },
                    severity=5 if days_left <= 1 else 4,
                    evidence=[
                        str(next_plan.get("due", "")),
                        f"{done_count}/{total_count}",
                    ],
                )
            )

    data = data if isinstance(data, dict) else {}
    quality = _safe_number(data.get("quality_score"))
    issue_count = int(_safe_number(data.get("issue_count")))
    if data.get("has_dataset") and (quality < 75 or issue_count > 0):
        candidates.append(
            _make_insight(
                user_id,
                category="data_quality",
                subject=str(data.get("dataset_id") or data.get("filename") or "dataset"),
                title="数据里还有需要核验的问题" if lang == "zh" else "The dataset still needs verification",
                body=(
                    f"当前质量分 {round(quality)}，发现 {issue_count} 个待处理问题。先处理影响结论的异常或缺失值。"
                    if lang == "zh"
                    else f"Quality is {round(quality)} with {issue_count} open issues. Resolve missing or outlier values that can change the conclusion."
                ),
                reason="数据质量检查结果" if lang == "zh" else "Data-quality checks",
                module="data",
                action_label="打开数据核验" if lang == "zh" else "Open data checks",
                action={"query": str(data.get("question", ""))},
                severity=4 if quality < 60 or issue_count > 12 else 3,
                evidence=[
                    f"{'质量分' if lang == 'zh' else 'Quality'} {round(quality)}",
                    f"{'问题' if lang == 'zh' else 'Issues'} {issue_count}",
                ],
            )
        )

    research = research if isinstance(research, dict) else {}
    source_count = int(_safe_number(research.get("source_count")))
    gap_count = int(_safe_number(research.get("gap_count")))
    if research.get("has_project") and source_count and not research.get("has_review"):
        candidates.append(
            _make_insight(
                user_id,
                category="research_next",
                subject=str(research.get("project_id") or research.get("question") or "research"),
                title="文献已经足够开始综合" if lang == "zh" else "Enough sources for a synthesis",
                body=(
                    f"项目内有 {source_count} 条来源，但还没有形成证据矩阵和综述。先让 Pilo 检查方法冲突与研究缺口。"
                    if lang == "zh"
                    else f"The project has {source_count} sources but no synthesized review. Ask Pilo to compare methods and identify gaps."
                ),
                reason="项目进度检测" if lang == "zh" else "Project-progress check",
                module="research",
                action_label="继续生成综述" if lang == "zh" else "Continue the review",
                action={"query": str(research.get("question", ""))},
                severity=3,
                evidence=[
                    f"{source_count} 篇来源" if lang == "zh" else f"{source_count} sources"
                ],
            )
        )
    elif research.get("has_review") and gap_count:
        candidates.append(
            _make_insight(
                user_id,
                category="research_next",
                subject=str(research.get("first_gap") or research.get("project_id") or "gap"),
                title="综述里还有可验证的研究缺口" if lang == "zh" else "The review contains a testable gap",
                body=(
                    f"已识别 {gap_count} 个缺口。可以把其中一个转成数据验证或答辩问题。"
                    if lang == "zh"
                    else f"{gap_count} gaps were identified. Turn one into a data check or defence question."
                ),
                reason="研究结果已生成，但尚未转化" if lang == "zh" else "A review exists but has not been converted into action",
                module="research",
                action_label="查看研究缺口" if lang == "zh" else "Review the research gap",
                action={"query": str(research.get("first_gap", ""))},
                severity=2,
                evidence=[
                    f"{gap_count} 个缺口" if lang == "zh" else f"{gap_count} gaps"
                ],
            )
        )

    blindspot, blindspot_count, practice_track = _practice_blindspots(events)
    if blindspot and blindspot_count >= 2:
        candidates.append(
            _make_insight(
                user_id,
                category="knowledge_gap",
                subject=blindspot,
                title=f"重复盲点：{blindspot}",
                body=(
                    f"这个知识点已经在本轮历史中出现 {blindspot_count} 次。用一次短训练检验是否真正补齐。"
                    if lang == "zh"
                    else f"This gap has appeared {blindspot_count} times. Run a short practice round to test whether it is resolved."
                ),
                reason="跨训练事件检索" if lang == "zh" else "Retrieved across practice events",
                module="practice",
                action_label="针对盲点复练" if lang == "zh" else "Practise this gap",
                action={
                    "track": practice_track or PRACTICE_TRACK_BY_CAPABILITY.get(weakest_key, "interview"),
                    "mode": "focus",
                    "focus": blindspot,
                },
                severity=4,
                evidence=[f"{blindspot_count} 次出现" if lang == "zh" else f"Seen {blindspot_count} times"],
            )
        )

    if events and weakest_score < 60:
        candidates.append(
            _make_insight(
                user_id,
                category="capability_gap",
                subject=weakest_key,
                title=f"{weakest_label}仍是当前短板" if lang == "zh" else f"{weakest_label} is still the weakest signal",
                body=(
                    "这是基于近期训练和任务事件的加权结果。完成一次针对性训练，比继续浏览旧结果更有信息量。"
                    if lang == "zh"
                    else "This weighted signal comes from recent events. A targeted round will produce more evidence than reviewing old results."
                ),
                reason="个人记忆能力索引" if lang == "zh" else "Personal capability memory",
                module="practice",
                action_label="开始针对性训练" if lang == "zh" else "Start targeted practice",
                action={
                    "track": PRACTICE_TRACK_BY_CAPABILITY.get(weakest_key, "interview"),
                    "mode": "stress" if weakest_key == "pressure" else "focus",
                },
                severity=3,
                evidence=[
                    f"{'能力分' if lang == 'zh' else 'Score'} {round(weakest_score)}",
                ],
            )
        )

    practice_events = [
        event for event in events if event.get("module") == "practice"
    ]
    last_practice = _parse_time(
        practice_events[0].get("createdAt") if practice_events else ""
    )
    stale_days = (
        (datetime.now(timezone.utc) - last_practice).days if last_practice else None
    )
    if stale_days is None or stale_days >= 14:
        candidates.append(
            _make_insight(
                user_id,
                category="follow_up",
                subject="practice-stale",
                title="练习记录需要更新" if stale_days is None else f"已经 {stale_days} 天没有练习记录",
                body=(
                    "Pilo 正在用旧数据判断你的能力。完成一次短练习可以校准推荐。"
                    if lang == "zh"
                    else "Pilo is relying on older evidence. One short round will recalibrate the recommendation."
                ),
                reason="记忆复测周期" if lang == "zh" else "Memory retest interval",
                module="practice",
                action_label="完成一次校准练习" if lang == "zh" else "Run a calibration round",
                action={"track": "interview", "mode": "focus"},
                severity=2,
                evidence=[
                    (
                        f"已 {stale_days} 天"
                        if stale_days is not None
                        else "尚无练习记录"
                    )
                    if lang == "zh"
                    else (
                        f"{stale_days} days"
                        if stale_days is not None
                        else "No practice"
                    )
                ],
            )
        )

    if not user.get("profession") or not user.get("focus_goal"):
        candidates.append(
            _make_insight(
                user_id,
                category="profile_gap",
                subject="profile-baseline",
                title="补充资料会让建议更准确" if lang == "zh" else "Complete the profile for better recommendations",
                body=(
                    "目前还没有足够稳定的职业与目标信息，Pilo 只能使用通用推荐。"
                    if lang == "zh"
                    else "Stable profession and goal information is missing, so Pilo can only use generic recommendations."
                ),
                reason="个人资料完整性检查" if lang == "zh" else "Profile-completeness check",
                module="profile",
                action_label="完善记忆与偏好" if lang == "zh" else "Complete memory and preferences",
                action={},
                severity=2,
                evidence=["个人资料" if lang == "zh" else "profile"],
            )
        )

    if not candidates:
        next_action = context.get("next_action", {})
        module = str(next_action.get("module") or "practice")
        candidates.append(
            _make_insight(
                user_id,
                category="next_action",
                subject=f"fallback-{module}",
                title="Pilo 已整理出下一步" if lang == "zh" else "Pilo found the next step",
                body=str(
                    next_action.get("text")
                    or ("完成一次真实任务，建立第一条可用记忆。" if lang == "zh" else "Complete one real task to create the first useful memory.")
                ),
                reason=str(
                    next_action.get("reason")
                    or ("个人记忆推荐" if lang == "zh" else "Personal memory recommendation")
                ),
                module=module,
                action_label="开始这一步" if lang == "zh" else "Start this step",
                action={},
                severity=2,
                evidence=["个人记忆" if lang == "zh" else "memory-context"],
            )
        )

    suppressed, category_boost = _feedback_policy(user_id)
    candidates = [
        item for item in candidates if item["id"] not in suppressed
    ]
    for item in candidates:
        item["priority"] = round(
            float(item["severity"]) + category_boost.get(item["category"], 0.0),
            2,
        )
    candidates.sort(key=lambda item: item["priority"], reverse=True)
    if policy == "quiet":
        candidates = [item for item in candidates if item["severity"] >= 4]
    insights = candidates[:max_items]
    return {
        "ok": True,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "policy": policy,
        "insights": insights,
        "trace": {
            "event_count": len(events),
            "candidate_count": len(candidates),
            "weakest_capability": weakest_key,
            "source": "local-memory-policy",
        },
    }
