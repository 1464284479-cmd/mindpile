# -*- coding: utf-8 -*-
"""Memory-grounded practice scenarios and per-track evaluation policies."""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timezone
from math import exp
from typing import Any

import memory_assistant
import memory_system


TRACK_ORDER = ("interview", "defense", "workplace", "relationship")

TRACK_META = {
    "interview": {
        "zh": "技术面试",
        "en": "Technical interview",
        "description_zh": "项目判断、技术取舍与压力追问",
        "description_en": "Project judgement, trade-offs, and pressure",
        "icon": "code",
        "modes_zh": ("项目追问", "系统设计", "故障排查"),
        "modes_en": ("Project", "System design", "Debugging"),
    },
    "defense": {
        "zh": "学术答辩",
        "en": "Academic defence",
        "description_zh": "论文证据、研究边界与评委追问",
        "description_en": "Evidence, boundaries, and committee questions",
        "icon": "book",
        "modes_zh": ("创新性", "方法", "贡献"),
        "modes_en": ("Contribution", "Method", "Impact"),
    },
    "workplace": {
        "zh": "职场沟通",
        "en": "Workplace communication",
        "description_zh": "汇报、争取、谈判与危机回应",
        "description_en": "Updates, requests, negotiation, and crisis",
        "icon": "handshake",
        "modes_zh": ("汇报", "争取", "谈判", "危机"),
        "modes_en": ("Update", "Request", "Negotiate", "Crisis"),
    },
    "relationship": {
        "zh": "关系沟通",
        "en": "Relationship communication",
        "description_zh": "表达需要、倾听、边界与修复",
        "description_en": "Needs, listening, boundaries, and repair",
        "icon": "chat",
        "modes_zh": ("表达", "倾听", "边界", "修复"),
        "modes_en": ("Express", "Listen", "Boundary", "Repair"),
    },
}

LEGACY_TRACKS = {
    "upward": "workplace",
    "negotiation": "workplace",
    "crisis": "workplace",
    "daily": "relationship",
}

TRACK_KEYWORDS = {
    "interview": (
        "项目", "开发", "系统", "架构", "故障", "代码", "技术", "产品",
        "上线", "性能", "数据", "算法", "工程", "面试", "岗位", "工作",
    ),
    "defense": (
        "论文", "答辩", "研究", "实验", "样本", "方法", "导师", "评委",
        "创新", "综述", "假设", "证据", "量表", "统计", "结论", "课题",
    ),
    "workplace": (
        "领导", "上级", "同事", "客户", "项目", "汇报", "延期", "预算",
        "资源", "谈判", "合同", "合作", "危机", "事故", "责任", "决策",
        "排期", "晋升", "绩效", "团队",
    ),
    "relationship": (
        "伴侣", "男朋友", "女朋友", "对象", "丈夫", "妻子", "家人", "父母",
        "朋友", "朋友", "关系", "感情", "吵架", "冷战", "失望", "边界",
        "拒绝", "需要", "沟通", "道歉", "误会", "陪伴", "孤独", "难过",
    ),
}

TRACK_WEIGHTS = {
    "interview": {
        "项目": 1.4, "技术": 2.0, "系统": 2.0, "架构": 2.6, "故障": 2.4,
        "上线": 1.8, "代码": 2.0, "算法": 2.0, "面试": 3.0, "岗位": 2.2,
    },
    "defense": {
        "论文": 4.0, "答辩": 4.0, "导师": 3.0, "评委": 3.6, "研究": 1.8,
        "样本": 3.0, "方法": 1.4, "创新": 2.8, "课题": 3.0, "综述": 3.2,
    },
    "workplace": {
        "领导": 3.4, "上级": 3.4, "同事": 2.6, "客户": 2.8, "汇报": 3.8,
        "延期": 3.2, "预算": 3.2, "谈判": 3.8, "合同": 3.2, "事故": 3.2,
        "危机": 3.0, "团队": 2.2, "项目": 1.0, "排期": 3.2,
        "负责人": 2.8, "任务": 1.2,
    },
    "relationship": {
        "伴侣": 4.0, "男朋友": 4.0, "女朋友": 4.0, "对象": 3.4, "丈夫": 4.0,
        "妻子": 4.0, "感情": 3.6, "关系": 3.2, "吵架": 4.0, "冷战": 4.0,
        "朋友": 2.8, "家人": 2.8, "失望": 3.0, "边界": 3.0, "误会": 3.4,
    },
}

TRACK_REQUIRED_TERMS = {
    "interview": ("技术", "系统", "架构", "故障", "代码", "算法", "面试", "岗位", "开发"),
    "defense": ("论文", "答辩", "导师", "评委", "研究", "样本", "课题", "综述"),
    "workplace": (
        "领导", "上级", "同事", "客户", "汇报", "延期", "预算", "谈判",
        "合同", "合作", "危机", "事故", "责任", "决策", "排期", "晋升", "绩效",
    ),
    "relationship": (
        "伴侣", "男朋友", "女朋友", "对象", "丈夫", "妻子", "感情", "关系",
        "吵架", "冷战", "朋友", "家人", "边界", "误会", "道歉",
    ),
}

DEFAULT_RECOMMENDATIONS = {
    "interview": {
        "title_zh": "用一段真实项目做压力追问",
        "title_en": "Pressure-test one real project",
        "summary_zh": "先从最近项目开始",
        "summary_en": "Start with your latest project",
    },
    "defense": {
        "title_zh": "回应研究边界与证据质疑",
        "title_en": "Defend the study boundary",
        "summary_zh": "练习评委最可能追问的部分",
        "summary_en": "Rehearse the committee's hardest question",
    },
    "workplace": {
        "title_zh": "准备一次关键工作对话",
        "title_en": "Rehearse one important work conversation",
        "summary_zh": "说明进展、风险或真实诉求",
        "summary_en": "Explain progress, risk, or a real request",
    },
    "relationship": {
        "title_zh": "把最近的真实感受说清楚",
        "title_en": "Put a recent feeling into words",
        "summary_zh": "练习表达需要与边界",
        "summary_en": "Practice a need and a boundary",
    },
}


def normalize_track(value: str) -> str:
    track = str(value or "").strip()
    track = LEGACY_TRACKS.get(track, track)
    return track if track in TRACK_ORDER else "interview"


def track_meta(track: str, lang: str = "zh") -> dict[str, Any]:
    safe = normalize_track(track)
    item = TRACK_META[safe]
    return {
        "id": safe,
        "zh": item["zh"],
        "en": item["en"],
        "description": item[f"description_{lang}"],
        "icon": item["icon"],
        "modes": list(item[f"modes_{lang}"]),
    }


def track_catalog(lang: str = "zh") -> dict[str, dict[str, Any]]:
    return {
        track: track_meta(track, lang)
        for track in TRACK_ORDER
    }


def _clean_text(value: Any, limit: int = 84) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    if len(text) <= limit:
        return text
    return text[: max(1, limit - 1)].rstrip("，。；：,. ;:") + "…"


def _user_memories(user_id: int, lang: str = "zh") -> list[dict[str, Any]]:
    records = memory_assistant.list_memories(user_id, limit=120)
    context = memory_system.memory_context(user_id, lang, query="", module="practice")
    seen: set[str] = set()
    memories: list[dict[str, Any]] = []
    for item in records:
        if not item.get("practice_scope", True):
            continue
        content = _clean_text(item.get("content"), 180)
        key = content.lower()
        if not content or key in seen:
            continue
        seen.add(key)
        memories.append(
            {
                "id": f"record:{item.get('id', '')}",
                "title": _clean_text(item.get("title") or "个人记忆", 40),
                "content": content,
                "module": item.get("module") or "all",
                "kind": item.get("kind") or "fact",
                "category": item.get("category") or "profile",
                "category_label": item.get("category_label") or "关于我",
                "importance": float(item.get("importance") or 0.6),
                "confidence": float(item.get("confidence") or 0.8),
                "created_at": item.get("created_at") or "",
                "last_used": item.get("last_used") or "",
                "practice_scope": True,
            }
        )
    for item in context.get("recalled_memories", []):
        if item.get("module") == "practice":
            continue
        content = _clean_text(item.get("summary") or item.get("title"), 180)
        if re.match(r"^(评委追问|面试官|对方|请说明|你会|请介绍)", content):
            continue
        key = content.lower()
        if not content or key in seen:
            continue
        seen.add(key)
        memories.append(
            {
                "id": f"episode:{item.get('id', '')}",
                "title": _clean_text(item.get("title") or "近期经历", 40),
                "content": content,
                "module": item.get("module") or "practice",
                "kind": "episode",
                "category": "event",
                "category_label": "经历与状态",
                "importance": float(item.get("strength") or 0.55),
                "confidence": 0.7,
                "created_at": item.get("created_at") or "",
                "last_used": item.get("created_at") or "",
                "practice_scope": True,
            }
        )
    return memories


def _age_days(value: str) -> float:
    try:
        then = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if then.tzinfo is None:
            then = then.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return 90.0
    return max(0.0, (datetime.now(timezone.utc) - then).total_seconds() / 86400)


def _recency_factor(category: str, created_at: str) -> float:
    half_life_days = {
        "state": 4,
        "event": 30,
        "goal": 75,
        "relationship": 60,
        "growth": 120,
        "preference": 240,
        "profile": 365,
    }.get(category, 90)
    return exp(-_age_days(created_at) / max(1, half_life_days))


def _memory_score(
    track: str,
    memory: dict[str, Any],
    recurrence: int = 0,
) -> tuple[float, str]:
    text = f"{memory.get('title', '')} {memory.get('content', '')}".lower()
    if re.search(r"已写入|请介绍|你会排查|训练效果很好|已经解决|已经和好|已完成|不用再练", text):
        return 0.0, ""
    matched = sum(
        weight
        for keyword, weight in TRACK_WEIGHTS[track].items()
        if keyword in text
    )
    if not any(keyword in text for keyword in TRACK_REQUIRED_TERMS[track]):
        return 0.0, ""
    if matched <= 0:
        return 0.0, ""
    category = memory.get("category") or "profile"
    category_bonus = {
        "goal": 1.8,
        "event": 1.3,
        "relationship": 1.6,
        "growth": 2.0,
        "preference": 0.4,
        "state": 0.6,
        "profile": 0.3,
    }.get(category, 0.5)
    unresolved = 2.6 if re.search(r"还没|尚未|需要|卡住|担心|失败|受阻|没解决|没有解决|准备|计划|明天|下周", text) else 0.0
    resolved_penalty = 8.0 if re.search(r"解决了|已完成|和好了|不再需要|已经结束", text) else 0.0
    recency = _recency_factor(category, memory.get("created_at", "")) * 3.0
    importance = float(memory.get("importance") or 0.5) * 2.0
    confidence = float(memory.get("confidence") or 0.7)
    repetition = min(2.0, recurrence * 0.5)
    score = matched + category_bonus + unresolved + recency + importance + confidence + repetition - resolved_penalty
    reasons = []
    if unresolved:
        reasons.append("问题仍未解决")
    if category in {"goal", "growth"}:
        reasons.append("与当前目标或能力缺口有关")
    if recurrence > 0:
        reasons.append("相似内容近期反复出现")
    if _age_days(memory.get("created_at", "")) <= 14:
        reasons.append("来自近期对话")
    if not reasons:
        reasons.append("与当前练习场景相关")
    return score, "，".join(reasons[:3])


def _rank_memories(track: str, memories: list[dict[str, Any]]) -> list[dict[str, Any]]:
    category_counts = Counter(memory.get("category", "profile") for memory in memories)
    ranked = []
    for memory in memories:
        recurrence = max(0, category_counts[memory.get("category", "profile")] - 1)
        score, reason = _memory_score(track, memory, recurrence)
        if score < 4.5:
            continue
        ranked.append(
            (
                {
                    **memory,
                    "training_score": round(score, 2),
                    "training_reason": reason,
                    "age_days": round(_age_days(memory.get("created_at", "")), 1),
                },
                score,
            )
        )
    ranked.sort(key=lambda item: item[1], reverse=True)
    return [memory for memory, _score in ranked]


def _short_title(memory: dict[str, Any]) -> str:
    content = re.sub(r"^(我|本人|最近|今天|昨天|刚才)\s*", "", memory.get("content", ""))
    content = re.split(r"[，。；！？,.;!?]", content, maxsplit=1)[0].strip()
    return _clean_text(content or memory.get("title") or "这段经历", 24)


def _recommendation_for(track: str, memory: dict[str, Any], lang: str) -> dict[str, Any]:
    short = _short_title(memory)
    if lang == "en":
        titles = {
            "interview": "Pressure-test one real project",
            "defense": "Defend the evidence and study boundary",
            "workplace": "Prepare one important work conversation",
            "relationship": "Put a real feeling and boundary into words",
        }
        summary = "Grounded in your recent memory"
    else:
        titles = {
            "interview": "用一段真实项目做压力追问",
            "defense": "回应研究证据与结论边界",
            "workplace": "准备一次关键工作对话",
            "relationship": "把真实感受和边界说清楚",
        }
        summary = "来自你最近的记忆"
    meta = TRACK_META[track]
    title = _clean_text(memory.get("title") or "", 32)
    excerpt = title if title and title not in {"个人近况", "近期感受", "关系近况"} else _clean_text(memory["content"], 42)
    return {
        "id": f"{track}:{memory['id']}",
        "track": track,
        "track_name": meta["zh"] if lang == "zh" else meta["en"],
        "mode": "focus",
        "title": titles[track],
        "summary": summary,
        "memory_id": memory["id"],
        "memory_title": memory["title"],
        "memory_excerpt": excerpt,
        "category": memory.get("category") or "profile",
        "category_label": memory.get("category_label") or "",
        "reason": memory.get("training_reason") or summary,
        "score": memory.get("training_score", 0),
        "age_days": memory.get("age_days", 0),
        "prompt": _clean_text(memory["content"], 220),
        "personalized": True,
    }


def recommendations(user_id: int | None, lang: str = "zh") -> list[dict[str, Any]]:
    lang = "en" if str(lang).lower().startswith("en") else "zh"
    if not user_id:
        return [
            {
                "id": f"default:{track}",
                "track": track,
                "track_name": TRACK_META[track]["zh" if lang == "zh" else "en"],
                "mode": "focus",
                "title": DEFAULT_RECOMMENDATIONS[track][f"title_{lang}"],
                "summary": DEFAULT_RECOMMENDATIONS[track][f"summary_{lang}"],
                "memory_id": "",
                "memory_title": "",
                "memory_excerpt": "",
                "category": "",
                "category_label": "",
                "reason": DEFAULT_RECOMMENDATIONS[track][f"summary_{lang}"],
                "score": 0,
                "age_days": None,
                "prompt": "",
                "personalized": False,
            }
            for track in ("defense", "workplace", "relationship")
        ]

    memories = _user_memories(user_id, lang)
    items: list[dict[str, Any]] = []
    used_memory_ids: set[str] = set()
    for track in ("defense", "workplace", "relationship", "interview"):
        ranked = [
            memory
            for memory in _rank_memories(track, memories)
            if memory["id"] not in used_memory_ids
        ]
        if ranked:
            item = _recommendation_for(track, ranked[0], lang)
            items.append(item)
            used_memory_ids.add(ranked[0]["id"])
    for track in ("defense", "workplace", "relationship"):
        if len(items) >= 4:
            break
        if any(item["track"] == track for item in items):
            continue
        items.append(
            {
                "id": f"default:{track}",
                "track": track,
                "track_name": TRACK_META[track]["zh" if lang == "zh" else "en"],
                "mode": "focus",
                "title": DEFAULT_RECOMMENDATIONS[track][f"title_{lang}"],
                "summary": DEFAULT_RECOMMENDATIONS[track][f"summary_{lang}"],
                "memory_id": "",
                "memory_title": "",
                "memory_excerpt": "",
                "category": "",
                "category_label": "",
                "reason": DEFAULT_RECOMMENDATIONS[track][f"summary_{lang}"],
                "score": 0,
                "age_days": None,
                "prompt": "",
                "personalized": False,
            }
        )
    return items[:4]


def select_memories(
    user_id: int | None,
    track: str,
    lang: str = "zh",
    requested_ids: list[str] | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    if not user_id:
        return []
    memories = _user_memories(user_id, lang)
    requested = {str(item) for item in (requested_ids or []) if str(item).strip()}
    selected = [memory for memory in memories if memory["id"] in requested]
    if not selected:
        selected = _rank_memories(normalize_track(track), memories)
    category_counts = Counter(memory.get("category", "profile") for memory in memories)
    enriched = []
    for memory in selected:
        if memory.get("training_score") is not None:
            enriched.append(memory)
            continue
        recurrence = max(0, category_counts[memory.get("category", "profile")] - 1)
        score, reason = _memory_score(normalize_track(track), memory, recurrence)
        enriched.append(
            {
                **memory,
                "training_score": round(score, 2),
                "training_reason": reason,
                "age_days": round(_age_days(memory.get("created_at", "")), 1),
            }
        )
    selected = enriched
    unique: list[dict[str, Any]] = []
    seen: set[str] = set()
    for memory in selected:
        if memory["id"] in seen:
            continue
        seen.add(memory["id"])
        unique.append(memory)
        if len(unique) >= limit:
            break
    return unique


def build_memory_scenario(
    user_id: int | None,
    track: str,
    mode: str,
    lang: str = "zh",
    seed: str = "",
    memory_ids: list[str] | None = None,
) -> dict[str, Any] | None:
    safe_track = normalize_track(track)
    if safe_track == "interview":
        return None
    selected = select_memories(user_id, safe_track, lang, memory_ids)
    if not selected:
        return None
    primary = selected[0]
    evidence = _clean_text(primary.get("content"), 96)
    if lang == "en":
        goal = {
            "defense": "Defend the evidence and state the study boundary.",
            "workplace": "Explain the facts and ask for one clear decision.",
            "relationship": "Express the feeling, need, and boundary without blame.",
        }[safe_track]
    else:
        goal = {
            "defense": "说明证据、结论边界和下一步验证",
            "workplace": "说明事实、影响并提出明确请求",
            "relationship": "表达感受、需要和边界，不替对方解释动机",
        }[safe_track]
    counterpart = practice_counterpart(safe_track, evidence, lang)
    if safe_track == "defense":
        constraints = "使用真实研究材料，不声称未经验证的结果。"
    elif safe_track == "workplace":
        constraints = "只使用已确认的事实，需要给对方可回应的选择。"
    else:
        constraints = "只使用用户确认过的真实关系，不模拟现实中的人。"
    if lang == "en":
        if safe_track == "defense":
            question = (
                f"A reviewer challenges the claim you recorded around “{evidence}”. "
                "State what the evidence supports, what it cannot support, and how you would revise the study."
            )
            context = "Answer as the researcher. Separate observed evidence from inference."
            hint = "Start with the strongest evidence, then define the limit."
            probe = "If the committee says your conclusion is overstated, what sentence would you revise first?"
        elif safe_track == "workplace":
            question = (
                f"You need a difficult work conversation about “{evidence}”. "
                "Open the conversation, name the issue, and ask for one clear decision."
            )
            context = "Use what actually happened. Do not invent facts or promises."
            hint = "Open with the outcome, then explain impact and the request."
            probe = "If the other person rejects your request, what alternative would you offer?"
        else:
            question = (
                f"You recently mentioned “{evidence}”. "
                "Say what you need without blaming the other person, then leave room for their response."
            )
            context = "This is a relationship rehearsal. Speak from your own experience and boundary."
            hint = "Use fact, feeling, need, and a concrete next step."
            probe = "If they become defensive, how will you stay clear without escalating?"
    else:
        if safe_track == "defense":
            question = (
                f"评委追问：你记录了“{evidence}”。"
                "请说明现有证据支持什么、不能支持什么，以及你会怎样修订研究表述。"
            )
            context = "以真实论文和研究记录作答，区分观察结果与推断。"
            hint = "先说最有力的证据，再划清研究边界。"
            probe = "如果评委认为你过度概括，你会先修改哪一句结论？"
        elif safe_track == "workplace":
            question = (
                f"你需要围绕这段经历完成一次关键工作沟通：“{evidence}”。"
                "请说明事实、影响和你的明确请求，并给对方一个可回应的选择。"
            )
            context = "从真实发生的情况出发，不替对方编造态度。"
            hint = "先给结论，再说影响、风险和需要对方做的决定。"
            probe = "如果对方拒绝，你会提出什么替代方案或下一步？"
        else:
            question = (
                f"你最近提到：“{evidence}”。"
                "请把事实、感受和需要说清楚，同时给对方留下回应的空间。"
            )
            context = "这是一次关系对话预演，只使用你确认过的经历。"
            hint = "按“我观察到什么—我感受到什么—我需要什么—下一步”表达。"
            probe = "如果对方开始防御，你会怎样降低冲突而不放弃自己的边界？"
    return {
        "track": safe_track,
        "index": 0,
        "total": 3,
        "question": seed.strip() if seed.strip() else question,
        "hint": hint,
        "probe": probe,
        "keywords": list(TRACK_KEYWORDS[safe_track][:7]),
        "theory": "memory-grounded rehearsal",
        "track_name": TRACK_META[safe_track]["zh" if lang == "zh" else "en"],
        "reference": evidence,
        "mindmap": [],
        "context": context,
        "persona": counterpart,
        "counterpart": counterpart,
        "goal": goal,
        "constraints": constraints,
        "training_reason": primary.get("training_reason", ""),
        "training_score": primary.get("training_score", 0),
        "success_criteria": TRACK_META[safe_track][f"modes_{lang}"],
        "memory_refs": [
            {
                "id": memory["id"],
                "title": memory["title"],
                "content": memory["content"],
                "kind": memory["kind"],
                "category": memory.get("category", ""),
            }
            for memory in selected
        ],
    }


def practice_counterpart(track: str, text: str, lang: str = "zh") -> str:
    safe_track = normalize_track(track)
    if safe_track == "relationship":
        candidates = (
            ("伴侣", "伴侣"),
            ("男朋友", "伴侣"),
            ("女朋友", "伴侣"),
            ("对象", "伴侣"),
            ("朋友", "朋友"),
            ("家人", "家人"),
            ("父母", "家人"),
            ("导师", "导师"),
            ("同事", "同事"),
        )
        for token, label in candidates:
            if token in text:
                return label if lang == "zh" else "partner" if label == "伴侣" else label
        return "对方" if lang == "zh" else "the other person"
    if safe_track == "workplace":
        for token in ("领导", "上级", "客户", "同事", "合作方"):
            if token in text:
                return token if lang == "zh" else "counterpart"
        return "负责人" if lang == "zh" else "decision maker"
    if safe_track == "defense":
        return "导师" if "导师" in text else ("评委" if lang == "zh" else "committee")
    return "面试官" if lang == "zh" else "interviewer"


def public_memory_refs(refs: list[dict[str, Any]]) -> list[dict[str, str]]:
    return [
        {
            "id": str(item.get("id", "")),
            "title": _clean_text(item.get("title") or "个人记忆", 42),
            "content": _clean_text(item.get("content") or "", 110),
        }
        for item in refs[:3]
    ]
