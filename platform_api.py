# -*- coding: utf-8 -*-
"""API router for the five-module cognitive training platform."""

from __future__ import annotations

import json
import os
import random
import re
import time
import uuid
from datetime import datetime
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import quote_plus

from fastapi import APIRouter, Body, Request, Response

from ai_client import call_llm as call_provider
import app_db
import data_memory
import memory_system
import memory_assistant
import practice_memory
import proactive_engine
from bank_data import BANK
from career_data import INDUSTRY_JOBS, get_family_questions
from cognitive_data import (
    ARENA_TRACKS,
    ATTENTION_SCENARIOS,
    DAILY_PROMPTS,
    MODULES,
    NEURAL_CHALLENGES,
    arena_track_summaries,
    attention_public,
    get_arena_scene,
    neural_challenge,
    neural_public,
)
from arena_report import build_arena_report_pdf
from platform_report import build_cognitive_report_pdf


router = APIRouter(prefix="/api")
SESSION_COOKIE = "cognitive_studio_session"
MAX_FOLLOW = 2
MAX_ARENA_FOLLOW = 5
platform_sessions: dict[str, dict[str, Any]] = {}
auth_captchas: dict[str, dict[str, Any]] = {}

INDUSTRY_ALIASES = {
    "证券与基金": "证券",
    "财会与审计": "财会",
    "教育与培训": "教育",
    "医疗与健康": "医疗",
}

def _lang(value: str) -> str:
    return "en" if str(value).lower().startswith("en") else "zh"


def _extract_json(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            return value
    raise ValueError("No JSON object found")


def _call_llm(prompt: str, timeout: int = 18) -> str:
    return call_provider(prompt, timeout=timeout, temperature=0.32)


def _local_plan_suggestion(
    title: str,
    output: str,
    days: int,
    lang: str,
) -> dict[str, Any]:
    text = f"{title} {output}".lower()
    if re.search(r"面试|interview|求职", text):
        phases = ["梳理岗位与考察点", "准备可验证的案例", "完成模拟追问", "修正薄弱回答", "最终演练", "归档回答模板"]
        focus = "先补齐证据型案例，而不是继续收集题目"
        risk = "只背答案，缺少追问下的取舍说明"
    elif re.search(r"论文|答辩|thesis", text):
        phases = ["建立论文索引", "核对引用与证据", "模拟评委提问", "修订薄弱论证", "完成完整答辩", "归档答辩材料"]
        focus = "先把关键论点映射到论文页码"
        risk = "引用分散，答辩时无法快速定位证据"
    elif re.search(r"汇报|演示|presentation|report", text):
        phases = ["确认听众与决策", "整理核心数据", "搭建一页结构", "彩排并修订", "完成正式汇报", "归档复盘"]
        focus = "先明确听众需要做出的决定"
        risk = "信息过多，真正需要拍板的事项不清楚"
    elif re.search(r"谈判|negotiation|合作", text):
        phases = ["确认核心利益", "列出底线与备选", "准备交换条件", "模拟对方回应", "形成协议", "复盘边界"]
        focus = "先区分立场和真实利益"
        risk = "过早让价，没有准备交换条件"
    elif re.search(r"学习|考试|课程|study|exam", text):
        phases = ["建立知识清单", "完成诊断练习", "攻克薄弱单元", "做一次完整模拟", "整理错题", "输出复习摘要"]
        focus = "先用一次诊断找出真正的薄弱点"
        risk = "重复阅读熟悉内容，没有主动回忆"
    else:
        phases = ["明确完成标准", "整理现有材料", "完成核心初稿", "验证并修订", "交付最终成果", "归档可复用部分"]
        focus = "先把模糊任务改写成可验收结果"
        risk = "范围持续扩张，核心产出被延后"

    phase_count = 3 if days <= 3 else 4 if days <= 10 else 5 if days <= 21 else 6
    if len(phases) > phase_count:
        phases = phases[: phase_count - 1] + [phases[-1]]
    if lang == "en":
        english_phases = [
            "Clarify the outcome",
            "Collect the evidence",
            "Build the first version",
            "Verify and revise",
            "Deliver the outcome",
            "Capture what is reusable",
        ]
        phases = english_phases[:phase_count]
        focus = "Turn the task into a verifiable result first"
        risk = "Scope growth delaying the core deliverable"
    return {"focus": focus, "risk": risk, "next_step": phases[0], "phases": phases}


def _token_from_request(request: Request) -> str:
    cookie = request.cookies.get(SESSION_COOKIE, "")
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return cookie


def current_user(request: Request) -> dict[str, Any] | None:
    return app_db.resolve_session(_token_from_request(request))


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=app_db.SESSION_DAYS * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=False,
        path="/",
    )


def _public_user(user: dict[str, Any] | None) -> dict[str, Any] | None:
    if not user:
        return None
    return {
        "id": user["id"],
        "username": user["username"],
        "display_name": user.get("display_name", ""),
        "profession": user.get("profession", ""),
        "industry": user.get("industry", ""),
        "career_stage": user.get("career_stage", ""),
        "focus_goal": user.get("focus_goal", ""),
        "avatar_data": user.get("avatar_data", ""),
        "preferences": user.get("preferences", {}),
        "personal_id": f"MP-{int(user['id']):04d}",
        "createdAt": user.get("created_at", ""),
    }


def _issue_captcha() -> dict[str, Any]:
    challenge_id = uuid.uuid4().hex
    left = random.randint(3, 9)
    right = random.randint(2, 8)
    auth_captchas[challenge_id] = {
        "answer": str(left + right),
        "expires_at": time.time() + 300,
    }
    now = time.time()
    for key in [key for key, value in auth_captchas.items() if value["expires_at"] < now]:
        auth_captchas.pop(key, None)
    return {
        "id": challenge_id,
        "question": f"{left} + {right} = ?",
        "expires_in": 300,
    }


def _verify_captcha(challenge_id: str, answer: str) -> bool:
    challenge = auth_captchas.pop(challenge_id, None)
    if not challenge or challenge["expires_at"] < time.time():
        return False
    return str(answer).strip() == challenge["answer"]


def _event_created_at() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _stable_id(*parts: str) -> str:
    import hashlib

    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]


def _find_family(industry: str, job: str) -> str:
    direct = INDUSTRY_JOBS.get(industry, {}).get(job)
    if direct:
        return direct
    for source, jobs in INDUSTRY_JOBS.items():
        if INDUSTRY_ALIASES.get(source, source) == industry and job in jobs:
            return jobs[job]
    return "operations"


def _tech_question_pool(industry: str, job: str) -> list[dict[str, Any]]:
    """Reuse the original curated and role-family interview bank."""
    if not industry or not job:
        return []
    questions: list[dict[str, Any]] = []
    for raw in BANK.get(industry, {}).get(job, []):
        keywords = [str(item) for item in raw.get("keywords", []) if str(item).strip()]
        mind = raw.get("mind") or {}
        question = str(raw.get("q") or raw.get("question") or "").strip()
        if not question:
            continue
        questions.append(
            {
                "id": _stable_id(industry, job, question),
                "question": question,
                "reference": str(raw.get("ans") or raw.get("ref_answer") or ""),
                "keywords": keywords,
                "hint": "先给结论，再说明依据、取舍和验证方式。",
                "probe": (
                    f"你刚才提到“{keywords[0] if keywords else '这个判断'}”，"
                    "能用一个真实案例说明你本人做了什么、结果如何吗？"
                ),
                "mindmap": [
                    {
                        "name": branch.get("label") or branch.get("name") or "要点",
                        "children": branch.get("sub") or branch.get("children") or [],
                    }
                    for branch in mind.get("branches", [])
                ],
            }
        )
    family = _find_family(industry, job)
    for index, raw in enumerate(get_family_questions(family), 1):
        question = str(raw["q"]).replace("{岗位}", job).replace("{行业}", industry)
        keywords = [str(item) for item in raw.get("keywords", [])]
        questions.append(
            {
                "id": _stable_id(industry, job, str(index), question),
                "question": question,
                "reference": str(raw.get("ans", "")),
                "keywords": keywords,
                "hint": f"围绕{job}的核心任务，采用“情境-行动-结果-复盘”回答。",
                "probe": "如果时间减半且协作方不配合，你会保留什么、放弃什么？",
                "mindmap": [
                    {
                        "name": branch.get("label") or branch.get("name") or "要点",
                        "children": branch.get("sub") or branch.get("children") or [],
                    }
                    for branch in (raw.get("mind") or {}).get("branches", [])
                ],
            }
        )
    unique = {item["id"]: item for item in questions}
    return list(unique.values())


LOCAL_MEMORY_ENTITIES = [
    {
        "name_zh": "千与千寻",
        "name_en": "Spirited Away",
        "kind": "film",
        "attrs_zh": ["动画", "日本", "女孩", "汤屋", "神灵", "父母", "变成猪", "隧道", "宫崎骏"],
        "attrs_en": ["animated", "Japanese", "girl", "bathhouse", "spirits", "parents", "pigs", "tunnel", "Miyazaki"],
        "why_zh": "“女孩进入神灵世界、父母变成猪”是很强的情节索引。",
        "why_en": "A girl entering a spirit world while her parents turn into pigs is a strong plot cue.",
    },
    {
        "name_zh": "盗梦空间",
        "name_en": "Inception",
        "kind": "film",
        "attrs_zh": ["梦境", "陀螺", "多层", "团队", "潜意识", "旋转走廊", "诺兰"],
        "attrs_en": ["dream", "spinning top", "layers", "team", "subconscious", "rotating hallway", "Nolan"],
        "why_zh": "多层梦境与陀螺结局是典型情景记忆锚点。",
        "why_en": "Layered dreams and the spinning-top ending are strong episodic anchors.",
    },
    {
        "name_zh": "海阔天空",
        "name_en": "Under a Vast Sky",
        "kind": "music",
        "attrs_zh": ["粤语", "Beyond", "黄家驹", "理想", "原谅我", "摇滚", "自由"],
        "attrs_en": ["Cantonese", "Beyond", "Wong Ka Kui", "dream", "rock", "freedom"],
        "why_zh": "“原谅我这一生不羁放纵爱自由”常作为歌词线索浮现。",
        "why_en": "The freedom lyric often surfaces even when the title cannot be retrieved.",
    },
    {
        "name_zh": "三体",
        "name_en": "The Three-Body Problem",
        "kind": "book",
        "attrs_zh": ["科幻", "刘慈欣", "外星", "三颗太阳", "叶文洁", "黑暗森林", "面壁者"],
        "attrs_en": ["science fiction", "Liu Cixin", "aliens", "three suns", "Ye Wenjie", "dark forest", "wallfacer"],
        "why_zh": "三颗太阳、叶文洁或黑暗森林能快速激活书名。",
        "why_en": "Three suns, Ye Wenjie, or the dark forest quickly activate the title.",
    },
    {
        "name_zh": "Figma",
        "name_en": "Figma",
        "kind": "software",
        "attrs_zh": ["设计", "协作", "网页", "原型", "浏览器", "组件", "白板"],
        "attrs_en": ["design", "collaboration", "browser", "prototype", "components", "whiteboard"],
        "why_zh": "浏览器里的多人设计协作是产品的核心识别点。",
        "why_en": "Multiplayer design collaboration in a browser is the core identifier.",
    },
    {
        "name_zh": "Notion",
        "name_en": "Notion",
        "kind": "software",
        "attrs_zh": ["笔记", "数据库", "块", "模板", "知识库", "页面", "协作"],
        "attrs_en": ["notes", "database", "blocks", "template", "knowledge base", "pages", "collaboration"],
        "why_zh": "块状页面与数据库组合是 Notion 的高辨识度结构。",
        "why_en": "Block-based pages plus databases are Notion's most identifiable structure.",
    },
    {
        "name_zh": "哈利·波特",
        "name_en": "Harry Potter",
        "kind": "book",
        "attrs_zh": ["魔法", "学校", "城堡", "分院帽", "疤", "扫帚", "伏地魔"],
        "attrs_en": ["magic", "school", "castle", "sorting hat", "scar", "broom", "Voldemort"],
        "why_zh": "魔法学校、分院帽和闪电疤痕共同指向同一系列。",
        "why_en": "A magic school, sorting hat, and lightning scar point to the same series.",
    },
    {
        "name_zh": "瑞克和莫蒂",
        "name_en": "Rick and Morty",
        "kind": "show",
        "attrs_zh": ["动画", "科幻", "爷孙", "传送门", "外星", "疯狂科学家", "平行宇宙"],
        "attrs_en": ["animation", "science fiction", "grandfather", "portal", "aliens", "mad scientist", "multiverse"],
        "why_zh": "绿色传送门、爷孙搭档与科幻恶搞是关键索引。",
        "why_en": "A green portal, grandfather-grandson pairing, and sci-fi satire are key cues.",
    },
]


def _socratic_followup(text: str, lang: str) -> str:
    if lang == "en":
        if len(text) < 42:
            return "Which detail is clearest: the place, one character, a phrase, a colour, or how it made you feel?"
        return "Was it something you watched, listened to, read, used, or experienced in real life?"
    if len(text) < 42:
        return "现在最清晰的是哪一类细节：地点、人物、一句台词、颜色，还是它带给你的感觉？"
    return "它更可能是你看过的、听过的、读过的、用过的，还是亲身经历的事情？"


def _memory_links(name: str, kind: str, lang: str) -> list[dict[str, str]]:
    query = quote_plus(name)
    if kind == "music":
        return [
            {"label": "NetEase Music" if lang == "en" else "网易云音乐", "url": f"https://music.163.com/#/search/m/?s={query}"},
            {"label": "QQ Music" if lang == "en" else "QQ 音乐", "url": f"https://y.qq.com/n/ryqq/search?w={query}"},
        ]
    if kind in {"film", "show"}:
        return [
            {"label": "Douban", "url": f"https://movie.douban.com/subject_search?search_text={query}"},
            {"label": "Web search", "url": f"https://www.google.com/search?q={query}"},
        ]
    if kind in {"book"}:
        return [
            {"label": "Douban Books", "url": f"https://search.douban.com/book/subject_search?search_text={query}"},
            {"label": "Web search", "url": f"https://www.google.com/search?q={query}"},
        ]
    return [
        {"label": "Official site", "url": f"https://www.google.com/search?q={query}+official"},
        {"label": "Web search", "url": f"https://www.google.com/search?q={query}"},
    ]


def _local_memory_analysis(text: str, lang: str) -> dict[str, Any]:
    normalized = text.lower()
    attrs_key = f"attrs_{lang}"
    name_key = f"name_{lang}"
    why_key = f"why_{lang}"
    ranked = []
    for entity in LOCAL_MEMORY_ENTITIES:
        matched = [attr for attr in entity[attrs_key] if attr.lower() in normalized]
        if matched:
            ranked.append((len(matched), entity, matched))
    ranked.sort(key=lambda item: item[0], reverse=True)
    if ranked:
        strong_ranked = [item for item in ranked if item[0] >= 2]
        candidates = []
        for score, entity, matched in (strong_ranked or ranked[:1])[:3]:
            candidates.append(
                {
                    "name": entity[name_key],
                    "kind": entity["kind"],
                    "why": entity[why_key],
                    "confidence": min(94, 58 + score * 9),
                    "matched_clues": matched,
                    "links": _memory_links(entity[name_key], entity["kind"], lang),
                }
            )
        clue_pool = []
        for _, _, matched in ranked[:2]:
            clue_pool.extend(matched)
        top_confidence = candidates[0]["confidence"] if candidates else 0
        return {
            "sufficient": top_confidence >= 67,
            "follow_up": None if top_confidence >= 67 else _socratic_followup(text, lang),
            "clues": list(dict.fromkeys(clue_pool))[:6],
            "candidates": candidates if top_confidence >= 58 else [],
            "source": "local",
        }
    return {
        "sufficient": False,
        "follow_up": _socratic_followup(text, lang),
        "clues": [part.strip() for part in re.split(r"[，,。；;！？!?\\n]", text) if len(part.strip()) >= 2][:5],
        "candidates": [],
        "source": "local",
    }


@router.post("/plan/analyze")
def analyze_plan(payload: dict[str, Any] = Body(...)):
    title = str(payload.get("title", "")).strip()
    output = str(payload.get("output", "")).strip()
    lang = _lang(str(payload.get("lang", "zh")))
    try:
        days = max(1, min(365, int(payload.get("days", 7) or 7)))
    except (TypeError, ValueError):
        days = 7
    fallback = _local_plan_suggestion(title, output, days, lang)
    try:
        prompt = f"""
You are a practical task-planning assistant. Return strict JSON only.
Language: {"Chinese" if lang == "zh" else "English"}.
Task: {title}
Expected outcome: {output or "not supplied"}
Days until deadline: {days}
Rules:
- Produce 3 to 6 executable phases, adjusted to the task and available time.
- Each phase is a short verb-led task title, not an explanation.
- Avoid generic duplicated phases.
- Keep the next step concrete and verify the final result.
Return:
{{"focus":"one short sentence","risk":"one short sentence","next_step":"short action","phases":["phase 1","phase 2","phase 3"]}}
""".strip()
        data = _extract_json(_call_llm(prompt, timeout=10))
        phases = [str(item).strip() for item in data.get("phases", []) if str(item).strip()]
        if 3 <= len(phases) <= 7:
            return {
                "ok": True,
                "source": "ai",
                "focus": str(data.get("focus") or fallback["focus"]).strip(),
                "risk": str(data.get("risk") or fallback["risk"]).strip(),
                "next_step": str(data.get("next_step") or phases[0]).strip(),
                "phases": phases,
            }
    except Exception:
        pass
    return {"ok": True, "source": "local", **fallback}


@router.get("/platform")
def platform_meta():
    zh_tracks = practice_memory.track_catalog("zh")
    en_tracks = practice_memory.track_catalog("en")
    return {
        "modules": MODULES,
        "arena_tracks": {
            key: {
                "zh": zh_tracks[key]["zh"],
                "en": en_tracks[key]["en"],
                "description_zh": zh_tracks[key]["description"],
                "description_en": en_tracks[key]["description"],
                "icon": zh_tracks[key]["icon"],
                "modes_zh": zh_tracks[key]["modes"],
                "modes_en": en_tracks[key]["modes"],
            }
            for key in practice_memory.TRACK_ORDER
        },
        "daily_prompts": DAILY_PROMPTS,
    }


@router.get("/system-status")
def platform_health():
    return {
        "ok": True,
        "modules": len(MODULES),
        "arena_tracks": len(practice_memory.TRACK_ORDER),
        "neural_challenges": len(NEURAL_CHALLENGES),
        "attention_scenarios": len(ATTENTION_SCENARIOS),
        "llm_enabled": os.getenv("DISABLE_LLM") != "1",
    }


@router.post("/auth/register")
def register(response: Response, payload: dict[str, Any] = Body(...)):
    if not _verify_captcha(
        str(payload.get("captcha_id", "")),
        str(payload.get("captcha_answer", "")),
    ):
        return {"code": -1, "error": "验证码错误或已过期"}
    password = str(payload.get("password", ""))
    if password != str(payload.get("password_confirm", password)):
        return {"code": -1, "error": "两次输入的密码不一致"}
    try:
        user_id, token = app_db.register_user(
            str(payload.get("username", "")),
            password,
            {
                "display_name": payload.get("display_name", ""),
                "profession": payload.get("profession", ""),
                "industry": payload.get("industry", ""),
                "career_stage": payload.get("career_stage", ""),
                "focus_goal": payload.get("focus_goal", ""),
                "preferences": payload.get("preferences", {}),
            },
        )
    except ValueError as exc:
        return {"code": -1, "error": str(exc)}
    _set_session_cookie(response, token)
    memory_system.rebuild_user_memory(user_id)
    user = app_db.resolve_session(token)
    return {"ok": True, "user": _public_user(user), "userId": user_id}


@router.get("/auth/captcha")
def captcha():
    return {"ok": True, "captcha": _issue_captcha()}


@router.post("/auth/login")
def login(response: Response, payload: dict[str, Any] = Body(...)):
    result = app_db.authenticate(
        str(payload.get("username", "")),
        str(payload.get("password", "")),
    )
    if not result:
        return {"code": -1, "error": "用户名或密码错误"}
    _user_id, token = result
    _set_session_cookie(response, token)
    memory_system.rebuild_user_memory(_user_id)
    return {"ok": True, "user": _public_user(app_db.resolve_session(token))}


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    app_db.revoke_session(_token_from_request(request))
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request):
    return {"user": _public_user(current_user(request))}


@router.put("/auth/profile")
def update_auth_profile(request: Request, payload: dict[str, Any] = Body(...)):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    try:
        updated = app_db.update_profile(user["id"], payload)
    except ValueError as exc:
        return {"code": -1, "error": str(exc)}
    memory_system.rebuild_user_memory(user["id"])
    return {"ok": True, "user": _public_user(updated)}


@router.post("/auth/merge-guest")
def merge_guest(request: Request, payload: dict[str, Any] = Body(...)):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    events = payload.get("events", [])
    if not isinstance(events, list):
        return {"code": -1, "error": "事件格式不正确"}
    inserted = app_db.merge_events(user["id"], events)
    memory_system.rebuild_user_memory(user["id"])
    return {"ok": True, "inserted": inserted, "merged": len(events)}


@router.get("/events")
def events(request: Request):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "未登录"}
    return {"events": app_db.list_events(user["id"])}


@router.post("/events")
def append_events(request: Request, payload: dict[str, Any] = Body(...)):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "未登录"}
    events = payload.get("events", [])
    if not isinstance(events, list):
        return {"code": -1, "error": "事件格式不正确"}
    inserted = app_db.merge_events(user["id"], events)
    memory_system.rebuild_user_memory(user["id"])
    return {"ok": True, "inserted": inserted}


@router.get("/personalization/context")
def personalization_context(
    request: Request,
    query: str = "",
    module: str = "",
    lang: str = "zh",
):
    user = current_user(request)
    if not user:
        return {"personalized": False, "reason": "guest"}
    safe_module = module if module in {"practice", "research", "data"} else ""
    return memory_system.memory_context(
        int(user["id"]),
        lang,
        query=query[:500],
        module=safe_module,
    )


@router.post("/assistant/chat")
def assistant_chat(request: Request, payload: dict[str, Any] = Body(...)):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录后使用个人记忆助手"}
    try:
        user_id = int(user["id"])
        message = str(payload.get("message", ""))
        page = str(payload.get("page", "workspace"))
        thread_id = str(payload.get("thread_id", "")).strip()
        project_key = str(payload.get("project_key", "")).strip()
        project_label = str(payload.get("project_label", "")).strip()
        data_context_payload = (
            payload.get("data_context")
            if isinstance(payload.get("data_context"), dict)
            else {}
        )
        attached_ids = list(
            dict.fromkeys(
                str(item).strip()
                for item in data_context_payload.get("analysis_ids", [])
                if str(item).strip()
            )
        )[:5]
        current_analysis_id = str(data_context_payload.get("analysis_id", "")).strip()
        current_dataset_id = str(data_context_payload.get("dataset_id", "")).strip()
        data_request = bool(
            page == "data"
            or re.search(
                r"数据|分析|图表|留存|转化|实验|数据集|异常|均值|置信|趋势|"
                r"chart|dataset|analysis|experiment|trend|correlation",
                message,
                re.I,
            )
        )
        resolved_analyses: list[dict[str, Any]] = []
        candidate_items = []
        if attached_ids or current_analysis_id or data_request:
            resolution = data_memory.resolve_analysis_reference(
                user_id,
                message,
                current_dataset_id=current_dataset_id,
                current_analysis_id=current_analysis_id,
                attached_ids=attached_ids,
            )
            if resolution["status"] == "resolved":
                resolved_analyses = resolution.get("analyses") or (
                    [resolution["analysis"]] if resolution.get("analysis") else []
                )
            elif resolution["status"] == "ambiguous":
                candidate_items = [
                    {
                        "id": item["id"],
                        "label": data_memory.analysis_label(item),
                        "title": item.get("title", ""),
                        "dataset_name": item.get("dataset_name", ""),
                        "created_at": item.get("created_at", ""),
                        "summary": item.get("summary", ""),
                    }
                    for item in resolution["candidates"]
                ]
        data_contexts = []
        for analysis in resolved_analyses[:5]:
            metrics = data_memory.analysis_metrics(
                analysis,
                _lang(str(payload.get("lang", "zh"))),
            )
            data_contexts.append(
                {
                    "id": analysis["id"],
                    "label": data_memory.analysis_label(analysis),
                    "title": analysis.get("title", ""),
                    "question": analysis.get("question", ""),
                    "dataset_name": analysis.get("dataset_name", ""),
                    "summary": analysis.get("summary", ""),
                    "method": analysis.get("method", ""),
                    "insights": analysis.get("insights", []),
                    "quality": analysis.get("quality", {}),
                    "metrics": metrics,
                    "prompt_context": data_memory.analysis_prompt_context(
                        analysis,
                        _lang(str(payload.get("lang", "zh"))),
                    ),
                }
            )
        data_context = data_contexts[0] if len(data_contexts) == 1 else None
        return memory_assistant.chat(
            user_id,
            message,
            _lang(str(payload.get("lang", "zh"))),
            page,
            thread_id=thread_id,
            project_key=project_key,
            project_label=project_label,
            data_context=data_context,
            data_contexts=data_contexts,
            data_candidates=candidate_items,
        )
    except ValueError as exc:
        return {"code": -1, "error": str(exc)}


@router.get("/assistant/history")
def assistant_history(request: Request, limit: int = 30, thread_id: str = ""):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    user_id = int(user["id"])
    thread = app_db.ensure_assistant_thread(user_id, thread_id)
    return {
        "ok": True,
        "thread": thread,
        "messages": memory_assistant.history(
            user_id,
            limit,
            thread_id=str(thread["id"]),
        ),
    }


@router.get("/assistant/threads")
def assistant_threads(
    request: Request,
    status: str = "active",
    q: str = "",
    limit: int = 80,
):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    user_id = int(user["id"])
    app_db.ensure_assistant_thread(user_id)
    return {
        "ok": True,
        "threads": app_db.list_assistant_threads(
            user_id,
            status=status,
            query=q,
            limit=limit,
        ),
    }


@router.post("/assistant/threads")
def assistant_thread_create(
    request: Request,
    payload: dict[str, Any] = Body(...),
):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    thread = app_db.create_assistant_thread(
        int(user["id"]),
        title=str(payload.get("title", "")).strip(),
        kind=str(payload.get("kind", "general")).strip(),
        project_key=str(payload.get("project_key", "")).strip(),
        project_label=str(payload.get("project_label", "")).strip(),
    )
    return {"ok": True, "thread": thread}


@router.patch("/assistant/threads/{thread_id}")
def assistant_thread_update(
    request: Request,
    thread_id: str,
    payload: dict[str, Any] = Body(...),
):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    pinned = payload.get("pinned")
    thread = app_db.update_assistant_thread(
        int(user["id"]),
        thread_id,
        title=str(payload["title"]) if "title" in payload else None,
        pinned=bool(pinned) if pinned is not None else None,
        status=str(payload["status"]) if "status" in payload else None,
    )
    if not thread:
        return {"code": -1, "error": "对话不存在"}
    return {"ok": True, "thread": thread}


@router.get("/assistant/search")
def assistant_search(
    request: Request,
    q: str = "",
    limit: int = 40,
):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    result = memory_assistant.search(
        int(user["id"]),
        q,
        limit=max(1, min(limit, 100)),
    )
    return {"ok": True, **result}


@router.get("/assistant/status")
def assistant_status(request: Request):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    return memory_assistant.status(int(user["id"]))


@router.post("/assistant/feedback")
def assistant_feedback(request: Request, payload: dict[str, Any] = Body(...)):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    try:
        return memory_assistant.feedback(
            int(user["id"]),
            str(payload.get("message_id", "")),
            str(payload.get("rating", "")),
        )
    except ValueError as exc:
        return {"code": -1, "error": str(exc)}


@router.post("/assistant/proactive")
def assistant_proactive(request: Request, payload: dict[str, Any] = Body(...)):
    user = current_user(request)
    if not user:
        return {"ok": False, "personalized": False, "reason": "guest", "insights": []}
    plans = payload.get("plans")
    research = payload.get("research")
    data = payload.get("data")
    return proactive_engine.build_proactive_insights(
        user,
        _lang(str(payload.get("lang", "zh"))),
        plans=plans if isinstance(plans, list) else [],
        research=research if isinstance(research, dict) else {},
        data=data if isinstance(data, dict) else {},
    )


@router.post("/assistant/proactive/feedback")
def assistant_proactive_feedback(
    request: Request,
    payload: dict[str, Any] = Body(...),
):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    action = str(payload.get("action", "")).strip().lower()
    if action not in {"accepted", "dismissed"}:
        return {"code": -1, "error": "无效的主动提醒反馈"}
    app_db.record_proactive_feedback(
        int(user["id"]),
        str(payload.get("insight_id", "")),
        str(payload.get("category", "general")),
        action,
    )
    return {"ok": True, "action": action}


@router.get("/assistant/memories")
def assistant_memories(
    request: Request,
    category: str = "",
    status: str = "active",
    q: str = "",
    limit: int = 200,
):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    items = memory_assistant.list_memories(
        int(user["id"]),
        limit=limit,
        category=category,
        status=status,
        query=q,
    )
    return {
        "ok": True,
        "items": items,
        "categories": memory_assistant.MEMORY_CATEGORIES,
    }


@router.get("/assistant/memory/changes")
def assistant_memory_changes(request: Request, limit: int = 80):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    return {
        "ok": True,
        "items": memory_assistant.memory_changes(int(user["id"]), limit),
    }


@router.delete("/assistant/memory/{memory_id}")
def assistant_memory_delete(request: Request, memory_id: str):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    removed = memory_assistant.archive_memory(int(user["id"]), memory_id)
    return {"ok": removed, "deleted": memory_id if removed else ""}


@router.patch("/assistant/memory/{memory_id}")
def assistant_memory_update(
    request: Request,
    memory_id: str,
    payload: dict[str, Any] = Body(...),
):
    user = current_user(request)
    if not user:
        return {"code": -1, "error": "请先登录"}
    updated = memory_assistant.update_memory(
        int(user["id"]),
        memory_id,
        content=str(payload.get("content", "")),
        title=str(payload.get("title", "")),
        category=str(payload.get("category", "")),
        practice_scope=(
            bool(payload.get("practice_scope"))
            if "practice_scope" in payload
            else None
        ),
        status=str(payload.get("status", "")),
        sensitivity=str(payload.get("sensitivity", "")),
    )
    if not updated:
        return {"code": -1, "error": "记忆不存在"}
    memory_system.rebuild_user_memory(int(user["id"]))
    return {"ok": True, "memory": updated}


@router.post("/memory/analyze")
def analyze_memory(payload: dict[str, Any] = Body(...)):
    # 认知映射：把情绪、地点、人物等“情景记忆”碎片作为检索索引，
    # 通过阶梯线索逼近语义概念；证据不足时只追问，不直接揭晓。
    text = str(payload.get("text", "")).strip()
    history = payload.get("history", [])
    lang = _lang(str(payload.get("lang", "zh")))
    if len(text) < 6:
        return {
            "code": -1,
            "error": "再多给我一个画面、人物、情绪或时间线索。" if lang == "zh" else "Add one more visual, person, emotion, or time cue.",
        }
    history_text = "；".join(str(item) for item in history[-4:]) if isinstance(history, list) else ""
    prompt = f"""
You are a memory retrieval coach. Use tip-of-the-tongue and episodic-memory cues.
Do not reveal a confident answer when evidence is weak. Ask one Socratic follow-up instead.
Language: {"Chinese" if lang == "zh" else "English"}.
User memory fragment: {text}
Previous clarification: {history_text}
Return strict JSON:
{{
  "sufficient": true/false,
  "clues": ["weak cue"],
  "follow_up": "at most one question or null",
  "candidates": [
    {{
      "name": "best candidate",
      "kind": "film|music|book|software|place|person|other",
      "why": "why it matches, 1 sentence",
      "confidence": 0-100
    }}
  ]
}}
Keep 0-3 candidates and 2-6 clues. Never invent a precise fact that the user's fragment does not support.
""".strip()
    try:
        data = _extract_json(_call_llm(prompt))
        candidates = []
        for item in (data.get("candidates") or [])[:3]:
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            kind = str(item.get("kind", "other"))
            candidates.append(
                {
                    "name": name,
                    "kind": kind,
                    "why": str(item.get("why", "")),
                    "confidence": max(0, min(int(float(item.get("confidence", 0))), 100)),
                    "matched_clues": list(data.get("clues", []))[:4],
                    "links": _memory_links(name, kind, lang),
                }
            )
        return {
            "sufficient": bool(data.get("sufficient")),
            "clues": [str(x) for x in data.get("clues", [])][:6],
            "follow_up": data.get("follow_up"),
            "candidates": candidates,
            "source": "ai",
        }
    except Exception:
        return _local_memory_analysis(text, lang)


@router.post("/neural/start")
def start_neural(payload: dict[str, Any] = Body(...)):
    lang = _lang(str(payload.get("lang", "zh")))
    exclude = set(payload.get("exclude", []) or [])
    pool = [item for item in NEURAL_CHALLENGES if item["id"] not in exclude] or NEURAL_CHALLENGES
    challenge = random.choice(pool)
    return {
        "ok": True,
        "challenge": neural_public(challenge, lang, 1),
        "energy": 100,
        "combo": 0,
    }


def _guess_distance(guess: str, challenge: dict[str, Any], lang: str) -> tuple[bool, float]:
    normalized = re.sub(r"\s+", "", guess.lower())
    aliases = [str(item).lower().replace(" ", "") for item in challenge[f"aliases_{lang}"]]
    if normalized in aliases:
        return True, 1.0
    best = max(SequenceMatcher(None, normalized, alias).ratio() for alias in aliases)
    return best >= 0.82, best


@router.post("/neural/guess")
def guess_neural(payload: dict[str, Any] = Body(...)):
    # 认知映射：每次错误猜测产生预测误差，下一层线索用于修正假设；
    # 线索越少即越接近成功提取，因此得分和连击倍率更高。
    challenge = neural_challenge(str(payload.get("challenge_id", "")))
    if not challenge:
        return {"code": -1, "error": "关卡不存在，请重新开始"}
    lang = _lang(str(payload.get("lang", "zh")))
    guess = str(payload.get("guess", "")).strip()
    if not guess:
        return {"code": -1, "error": "先写下一个猜想。" if lang == "zh" else "Enter a guess first."}
    clue_count = max(1, min(int(payload.get("clue_count", 1)), len(challenge[f"clues_{lang}"])))
    combo = max(0, int(payload.get("combo", 0)))
    energy = max(0, min(100, int(payload.get("energy", 100))))
    correct, similarity = _guess_distance(guess, challenge, lang)
    if correct:
        score = max(80, 1000 - clue_count * 120 + combo * 80)
        return {
            "correct": True,
            "score": score,
            "similarity": round(similarity, 2),
            "concept": challenge[f"concept_{lang}"],
            "fact": challenge[f"fact_{lang}"],
            "combo": combo + 1,
            "energy": energy,
            "message": (
                "在预测误差真正被修正的一刻，概念被重新编码。"
                if lang == "zh"
                else "At the moment prediction error is corrected, the concept is re-encoded."
            ),
        }
    next_clue_count = min(clue_count + 1, len(challenge[f"clues_{lang}"]))
    next_energy = max(0, energy - 12)
    if similarity >= 0.55:
        delta_zh = "方向接近，但仍缺少一个关键属性。"
        delta_en = "You are close, but one defining attribute is still missing."
    elif similarity >= 0.25:
        delta_zh = "猜想的语义类别与目标有重合，但核心概念尚未对齐。"
        delta_en = "The semantic category overlaps, but the central concept is not aligned yet."
    else:
        delta_zh = "当前猜想与目标相距较远，建议先重新组织线索之间的共同点。"
        delta_en = "The guess is far from the target. Re-group the common points across the clues first."
    return {
        "correct": False,
        "similarity": round(similarity, 2),
        "semantic_delta": delta_zh if lang == "zh" else delta_en,
        "next_clue": challenge[f"clues_{lang}"][clue_count] if clue_count < len(challenge[f"clues_{lang}"]) else None,
        "clue_count": next_clue_count,
        "energy": next_energy,
        "combo": 0,
        "message": "预测落空，新的线索被释放。" if lang == "zh" else "The prediction failed, and a stronger cue is released.",
    }


@router.get("/arena/recommendations")
def arena_recommendations(request: Request, lang: str = "zh"):
    user = current_user(request)
    return {
        "ok": True,
        "personalized": bool(user),
        "items": practice_memory.recommendations(
            int(user["id"]) if user else None,
            _lang(lang),
        ),
    }


def _new_arena_session(
    sid: str,
    track: str,
    mode: str,
    lang: str,
    industry: str = "",
    job: str = "",
    user_id: int | None = None,
    memory_refs: list[dict[str, Any]] | None = None,
    memory_scenario: dict[str, Any] | None = None,
) -> dict[str, Any]:
    track = practice_memory.normalize_track(track)
    tech_pool = (
        _tech_question_pool(industry, job)
        if track == "interview" and industry and job
        else []
    )
    tech_questions = (
        random.sample(tech_pool, k=min(5, len(tech_pool))) if tech_pool else []
    )
    session = {
        "sid": sid,
        "track": track if track in ARENA_TRACKS else "interview",
        "mode": "stress" if mode == "stress" else "focus",
        "lang": lang,
        "industry": industry,
        "job": job,
        "tech_questions": tech_questions,
        "index": 0,
        "hint_level": 0,
        "answers": [],
        "active_follow": None,
        "follow_depth": 0,
        "user_id": user_id,
        "memory_refs": memory_refs or [],
        "memory_scenario": memory_scenario,
        "started_at": time.time(),
    }
    platform_sessions[sid] = session
    return session


def _request_arena_session(request: Request, sid: str) -> dict[str, Any] | None:
    session = platform_sessions.get(sid)
    if not session:
        return None
    owner_id = session.get("user_id")
    if owner_id is None:
        return session
    user = current_user(request)
    if not user or int(user["id"]) != int(owner_id):
        return None
    return session


def _arena_public(session: dict[str, Any]) -> dict[str, Any]:
    scene = _current_arena_scene(session)
    return {
        **scene,
        "mode": session["mode"],
        "hint_level": session["hint_level"],
        "progress": session["index"] + 1,
        "memory_refs": practice_memory.public_memory_refs(session.get("memory_refs", [])),
    }


def _current_arena_scene(session: dict[str, Any]) -> dict[str, Any]:
    memory_scenario = session.get("memory_scenario")
    if session.get("index") == 0 and memory_scenario:
        return {
            **memory_scenario,
            "index": 0,
            "total": len(ARENA_TRACKS[session["track"]]["scenes"]),
        }
    tech_questions = session.get("tech_questions") or []
    if session["track"] == "interview" and tech_questions:
        item = tech_questions[session["index"]]
        return {
            "track": "interview",
            "index": session["index"],
            "total": len(tech_questions),
            "question": item["question"],
            "hint": (
                item["hint"]
                if session["lang"] == "zh"
                else "Start with the conclusion, then explain evidence, trade-offs, and verification."
            ),
            "probe": (
                item["probe"]
                if session["lang"] == "zh"
                else "Can you support that judgement with one concrete example, your personal action, and the result?"
            ),
            "keywords": item["keywords"],
            "theory": "Tulving context · retrieval under pressure",
            "track_name": ARENA_TRACKS["interview"][session["lang"]],
            "reference": item["reference"],
            "mindmap": item["mindmap"],
            "industry": session.get("industry", ""),
            "job": session.get("job", ""),
        }
    scene = get_arena_scene(session["track"], session["index"], session["lang"])
    scene["reference"] = ""
    scene["mindmap"] = []
    return scene


def _arena_knowledge_snapshot(scene: dict[str, Any]) -> dict[str, Any]:
    return {
        "keywords": list(scene.get("keywords", []) or []),
        "reference": str(scene.get("reference", "") or ""),
        "mindmap": scene.get("mindmap", []) or [],
        "track_name": str(scene.get("track_name", "") or ""),
    }


def _next_arena_follow(
    scene: dict[str, Any],
    evaluation: dict[str, Any],
    depth: int,
    lang: str,
) -> dict[str, str]:
    keywords = [str(item) for item in scene.get("keywords", []) if str(item).strip()]
    blindspots = [str(item) for item in evaluation.get("blindspots", []) if str(item).strip()]
    focus = (blindspots or keywords or ["核心判断"])[0]
    track = scene.get("track", "interview")
    if lang == "en":
        if depth <= 1:
            question = str(scene.get("probe") or "Give one concrete example, your own action, and the result.")
        elif depth == 2:
            if track == "relationship":
                question = f"You have not fully explained “{focus}”. What do you need, and what room will you leave for the other person?"
            elif track == "workplace":
                question = f"You have not fully explained “{focus}”. What decision do you need, and what alternative can you offer?"
            elif track == "defense":
                question = f"You have not fully explained “{focus}”. Which evidence supports it, and where does that evidence stop?"
            else:
                question = (
                    f"You have not fully explained “{focus}”. Where does it sit in your solution, "
                    "what trade-off did you make, and how would you verify it?"
                )
        elif depth == 3:
            if track == "relationship":
                question = "If the other person becomes defensive, how do you pause the escalation without abandoning your boundary?"
            elif track == "workplace":
                question = "If the request is rejected, what fallback keeps the relationship and the work moving?"
            elif track == "defense":
                question = "If the committee challenges the generalisability of your evidence, what claim will you revise?"
            else:
                question = (
                    "Push the answer to its boundary: if traffic grows tenfold or one dependency fails, "
                    "which layer breaks first and how would you contain the failure?"
                )
        elif depth == 4:
            question = (
                "If you could keep only one monitoring signal and one stop-loss action, "
                "which would you choose, and why are they sufficient?"
            )
        else:
            question = (
                "Give the final answer in four sentences: your conclusion, strongest evidence, "
                "failure boundary, and verification method."
            )
        return {"question": question, "focus": focus}

    if depth <= 1:
        question = str(scene.get("probe") or "请用一个真实案例说明你本人做了什么、结果如何。")
    elif depth == 2:
        if track == "relationship":
            question = f"你还没有充分说明“{focus}”。请讲清你的需要，同时说明你会给对方留下什么回应空间。"
        elif track == "workplace":
            question = f"你还没有充分说明“{focus}”。请明确你需要对方做出的决定，以及被拒绝后的替代方案。"
        elif track == "defense":
            question = f"你还没有充分说明“{focus}”。请指出支撑它的具体证据，并说明证据在哪里停止。"
        else:
            question = f"你还没有充分展开“{focus}”。请说明它在你的方案中的位置、关键取舍，以及你会如何验证。"
    elif depth == 3:
        if track == "interview":
            question = "把方案推到边界：如果请求量增长十倍或某个依赖失效，哪一层会先出问题？你会如何降级和验证？"
        elif track == "relationship":
            question = "如果对方开始防御或沉默，你会怎样暂停冲突，同时不放弃自己的边界？"
        elif track == "workplace":
            question = "如果请求被拒绝，你会提出什么替代方案，既保住关系又推动工作？"
        elif track == "defense":
            question = "如果评委质疑你的结论无法外推，你会主动修改哪一句表述？"
        else:
            question = f"如果关键条件突然变化，你认为“{focus}”会怎样影响你的判断？请给出下一步验证动作。"
    elif depth == 4:
        question = "如果只能保留一个监控指标和一个止损动作，你会选什么？为什么它们足以支持你的判断？"
    else:
        question = "请用四句话收束回答：结论、最有力的证据、失败边界，以及验证方式。"
    return {"question": question, "focus": focus}


def _local_arena_eval(scene: dict[str, Any], answer: str, follow: bool = False) -> dict[str, Any]:
    lang = "en" if re.search(r"[A-Za-z]{3,}", answer) and not re.search(r"[\u4e00-\u9fff]", answer) else "zh"
    keywords = scene.get("keywords", [])
    normalized = answer.lower().replace(" ", "")
    keyword_language_mismatch = (
        lang == "en"
        and any(re.search(r"[\u4e00-\u9fff]", str(word)) for word in keywords)
    )
    hits = (
        []
        if keyword_language_mismatch
        else [word for word in keywords if word.lower().replace(" ", "") in normalized]
    )
    ratio = 0.55 if keyword_language_mismatch else len(hits) / max(len(keywords), 1)
    structure = sum(
        1
        for word in (
            ["first", "then", "because", "result", "risk", "fallback"]
            if lang == "en"
            else ["首先", "其次", "因为", "结果", "风险", "回退", "验证", "取舍"]
        )
        if word in answer.lower()
    )
    base = 42 + ratio * 38 + min(len(answer) / 180, 1) * 10 + min(structure, 3) * 3
    score = max(20, min(96, round(base - (5 if follow else 0))))
    accuracy = (
        max(55, min(82, 58 + structure * 4 + min(len(answer) / 200, 1) * 8))
        if keyword_language_mismatch
        else max(20, min(96, 36 + ratio * 60))
    )
    dims = {
        "logic": max(20, min(96, score + (4 if structure >= 2 else -3))),
        "pressure": max(20, min(96, score + (3 if len(answer) > 70 else -5))),
        "accuracy": round(accuracy),
        "adaptability": max(20, min(96, score + (-2 if follow else 2))),
        "mainline": max(20, min(96, score + (5 if structure else -4))),
    }
    missing = [] if keyword_language_mismatch else [word for word in keywords if word not in hits]
    if lang == "en":
        comment = (
            "The answer has a clear structure and enough evidence to be assessed. "
            "This question bank is in Chinese, so the offline fallback scored structure rather than concept matching; "
            "enable GLM or answer in Chinese for concept-level grading."
            if keyword_language_mismatch
            else (
                f"The answer covers {', '.join(hits[:3]) or 'the general direction'}. "
                f"Add concrete evidence for {', '.join(missing[:3]) or 'the final result'}."
            )
        )
    else:
        comment = (
            f"回答覆盖了{'、'.join(hits[:3]) or '大致方向'}，"
            f"还需要用具体证据展开{'、'.join(missing[:3]) or '结果与验证'}。"
        )
    return {
        "score": score,
        "dimensions": dims,
        "hits": hits,
        "blindspots": missing[:5],
        "comment": comment,
        "source": "local",
    }


def _assess_arena(scene: dict[str, Any], answer: str, lang: str, follow: bool = False) -> dict[str, Any]:
    fallback = _local_arena_eval(scene, answer, follow)
    track = practice_memory.normalize_track(str(scene.get("track", "interview")))
    rubric = {
        "interview": (
            "logic = problem framing and reasoning; pressure = stability under follow-up; "
            "accuracy = technical evidence; adaptability = trade-offs and failure handling; "
            "mainline = a coherent solution through the answer."
        ),
        "defense": (
            "logic = argument structure; pressure = composure under challenge; "
            "accuracy = research evidence and claim boundaries; adaptability = response to a new objection; "
            "mainline = contribution, method, evidence, and limits held together."
        ),
        "workplace": (
            "logic = decision and request clarity; pressure = factual stability; "
            "accuracy = known facts and source discipline; adaptability = alternatives and trade-offs; "
            "mainline = the needed decision or agreement."
        ),
        "relationship": (
            "logic = clarity of the situation and need; pressure = emotional regulation; "
            "accuracy = distinction between observed facts and assumptions; adaptability = room for the other person's response; "
            "mainline = honest self-expression with a boundary and a next step."
        ),
    }[track]
    prompt = f"""
You are a cognitive pressure coach and domain interviewer. Return strict JSON only.
Language: {"Chinese" if lang == "zh" else "English"}.
Practice track: {track}
Question: {scene["question"]}
Reference: {scene.get("reference", "")}
Keywords: {scene.get("keywords", [])}
Answer type: {"stress follow-up" if follow else "main answer"}
Candidate answer: {answer}
Scoring rubric:
{rubric}
Return:
{{
  "score": 0-100 integer,
  "dimensions": {{
    "logic": 0-100, "pressure": 0-100, "accuracy": 0-100,
    "adaptability": 0-100, "mainline": 0-100
  }},
  "hits": ["covered concept"],
  "blindspots": ["missing concept or behaviour"],
  "comment": "specific feedback, 60-120 words"
}}
Judge only the supplied answer and track rubric. Do not invent experience or diagnose the candidate.
""".strip()
    try:
        data = _extract_json(_call_llm(prompt))
        dims = data.get("dimensions") if isinstance(data.get("dimensions"), dict) else {}
        merged_dims = {
            key: max(
                0,
                min(
                    100,
                    int(float(dims.get(key, fallback["dimensions"][key]))),
                ),
            )
            for key in ["logic", "pressure", "accuracy", "adaptability", "mainline"]
        }
        return {
            "score": max(0, min(100, int(float(data.get("score", fallback["score"]))))),
            "dimensions": merged_dims,
            "hits": [str(item) for item in data.get("hits", [])][:8],
            "blindspots": [str(item) for item in data.get("blindspots", [])][:6],
            "comment": str(data.get("comment") or fallback["comment"]),
            "source": "ai",
        }
    except Exception:
        return fallback


@router.post("/arena/start")
def arena_start(request: Request, payload: dict[str, Any] = Body(...)):
    sid = str(payload.get("sid") or uuid.uuid4().hex)
    track = practice_memory.normalize_track(str(payload.get("track", "interview")))
    mode = str(payload.get("mode", "focus"))
    lang = _lang(str(payload.get("lang", "zh")))
    industry = str(payload.get("industry", "")).strip()
    job = str(payload.get("job", "")).strip()
    user = current_user(request)
    user_id = int(user["id"]) if user else None
    requested_ids = payload.get("memory_ids")
    memory_ids = [
        str(item)
        for item in requested_ids
        if str(item).strip()
    ][:8] if isinstance(requested_ids, list) else []
    memory_scenario = practice_memory.build_memory_scenario(
        user_id,
        track,
        mode,
        lang,
        seed=str(payload.get("scenario_seed", ""))[:500],
        memory_ids=memory_ids,
    )
    memory_refs = (
        memory_scenario.get("memory_refs", [])
        if memory_scenario
        else practice_memory.select_memories(user_id, track, lang, memory_ids)
    )
    if user_id and track != "interview" and not memory_scenario:
        return {
            "code": -1,
            "error": (
                "还没有找到与这个场景相关的个人记忆。先和 Pilo 说说最近发生了什么。"
                if lang == "zh"
                else "No relevant personal memory was found. Tell Pilo what happened first."
            ),
            "needs_context": True,
        }
    session = _new_arena_session(
        sid,
        track,
        mode,
        lang,
        industry,
        job,
        user_id=user_id,
        memory_refs=memory_refs,
        memory_scenario=memory_scenario,
    )
    question = _arena_public(session)
    app_db.create_practice_session(
        sid=sid,
        user_id=user_id,
        track=track,
        mode=session["mode"],
        scenario=question,
        memory_ids=[item.get("id", "") for item in memory_refs],
    )
    app_db.append_practice_turn(
        session_id=sid,
        user_id=user_id,
        role="assistant",
        content=question.get("question", ""),
        memory_ids=[item.get("id", "") for item in memory_refs],
    )
    return {"ok": True, "sid": sid, "question": question}


@router.post("/arena/hint")
def arena_hint(request: Request, payload: dict[str, Any] = Body(...)):
    sid = str(payload.get("sid", ""))
    session = _request_arena_session(request, sid)
    if not session:
        return {"code": -1, "error": "训练会话不存在"}
    session["hint_level"] = min(3, session["hint_level"] + 1)
    scene = _current_arena_scene(session)
    level = session["hint_level"]
    if level == 1:
        hint = scene["hint"]
    elif level == 2:
        keywords = scene["keywords"][:3]
        hint = (
            f"把注意力放到这些维度：{'、'.join(keywords)}。不要直接套结论。"
            if session["lang"] == "zh"
            else f"Focus on these dimensions: {', '.join(keywords)}. Do not jump to a conclusion."
        )
    else:
        letters = " / ".join(word[:1] for word in scene["keywords"][:4])
        hint = (
            f"最后的弱线索：{letters}。请先说你的判断，再给证据。"
            if session["lang"] == "zh"
            else f"Final weak cue: {letters}. State a judgement before evidence."
        )
    return {"level": level, "hint": hint, "answer": None}


@router.post("/arena/answer")
def arena_answer(request: Request, payload: dict[str, Any] = Body(...)):
    # 认知映射：高压表达同时评估逻辑、准确性、抗压和主线保持；
    # 极限模式加入追问，以模拟注意资源被压力占用后的提取困难。
    sid = str(payload.get("sid", ""))
    session = _request_arena_session(request, sid)
    if not session:
        return {"code": -1, "error": "训练会话不存在"}
    answer = str(payload.get("answer", "")).strip()
    if not answer:
        return {"code": -1, "error": "回答为空"}
    scene = _current_arena_scene(session)
    evaluation = _assess_arena(scene, answer, session["lang"])
    app_db.append_practice_turn(
        session_id=sid,
        user_id=session.get("user_id"),
        role="user",
        content=answer,
        evaluation=evaluation,
        memory_ids=[item.get("id", "") for item in session.get("memory_refs", [])],
    )
    session["answers"].append(
        {
            "question": scene["question"],
            "answer": answer,
            "evaluation": evaluation,
            "is_follow": False,
            "depth": 0,
            "knowledge": _arena_knowledge_snapshot(scene),
        }
    )
    session["follow_depth"] = 0
    if session["mode"] == "stress":
        follow = _next_arena_follow(scene, evaluation, 1, session["lang"])
        session["active_follow"] = {
            "question": follow["question"],
            "focus": follow["focus"],
            "depth": 1,
            "record_index": len(session["answers"]) - 1,
            "started_at": time.time(),
        }
        app_db.append_practice_turn(
            session_id=sid,
            user_id=session.get("user_id"),
            role="assistant",
            content=follow["question"],
            memory_ids=[item.get("id", "") for item in session.get("memory_refs", [])],
        )
        return {
            "type": "follow",
            "follow_question": follow["question"],
            "focus": follow["focus"],
            "provisional": evaluation,
            "depth": 1,
            "max_depth": MAX_ARENA_FOLLOW,
            "reference": scene.get("reference", ""),
            "mindmap": scene.get("mindmap", []),
        }
    return {
        "type": "evaluation",
        "evaluation": evaluation,
        "has_next": session["index"] + 1 < scene["total"],
        "can_follow_more": True,
        "follow_depth": 0,
        "max_depth": MAX_ARENA_FOLLOW,
        "reference": scene.get("reference", ""),
        "mindmap": scene.get("mindmap", []),
    }


@router.post("/arena/follow")
def arena_follow(request: Request, payload: dict[str, Any] = Body(...)):
    sid = str(payload.get("sid", ""))
    session = _request_arena_session(request, sid)
    if not session:
        return {"code": -1, "error": "训练会话不存在"}
    answer = str(payload.get("answer", "")).strip()
    if not answer:
        return {"code": -1, "error": "追问回答为空"}
    scene = _current_arena_scene(session)
    active = session.get("active_follow")
    if not active:
        return {"code": -1, "error": "No active follow-up question"}
    follow_scene = {
        **scene,
        "question": active["question"],
        "keywords": [active.get("focus", "")] + scene.get("keywords", []),
    }
    evaluation = _assess_arena(follow_scene, answer, session["lang"], follow=True)
    app_db.append_practice_turn(
        session_id=sid,
        user_id=session.get("user_id"),
        role="user",
        content=answer,
        evaluation=evaluation,
        memory_ids=[item.get("id", "") for item in session.get("memory_refs", [])],
    )
    depth = int(active.get("depth", session.get("follow_depth", 0) + 1))
    session["answers"].append(
        {
            "question": active["question"],
            "answer": answer,
            "evaluation": evaluation,
            "is_follow": True,
            "depth": depth,
            "knowledge": _arena_knowledge_snapshot(scene),
        }
    )
    session["follow_depth"] = depth
    session["active_follow"] = None
    can_follow_more = depth < MAX_ARENA_FOLLOW
    return {
        "type": "evaluation",
        "evaluation": evaluation,
        "has_next": session["index"] + 1 < scene["total"],
        "can_follow_more": can_follow_more,
        "follow_depth": depth,
        "max_depth": MAX_ARENA_FOLLOW,
        "reference": scene.get("reference", ""),
        "mindmap": scene.get("mindmap", []),
    }


@router.post("/arena/probe")
def arena_probe(request: Request, payload: dict[str, Any] = Body(...)):
    sid = str(payload.get("sid", ""))
    session = _request_arena_session(request, sid)
    if not session:
        return {"code": -1, "error": "Training session not found"}
    active = session.get("active_follow")
    if active:
        return {
            "type": "follow_question",
            "follow_question": active["question"],
            "focus": active.get("focus", ""),
            "depth": active.get("depth", 1),
            "max_depth": MAX_ARENA_FOLLOW,
        }
    depth = int(session.get("follow_depth", 0)) + 1
    if depth > MAX_ARENA_FOLLOW:
        return {
            "code": -1,
            "done": True,
            "can_follow_more": False,
            "error": "Follow-up limit reached",
        }
    scene = _current_arena_scene(session)
    previous = next(
        (
            item
            for item in reversed(session.get("answers", []))
            if not item.get("is_follow")
        ),
        None,
    )
    evaluation = previous.get("evaluation", {}) if previous else {}
    follow = _next_arena_follow(scene, evaluation, depth, session["lang"])
    session["active_follow"] = {
        "question": follow["question"],
        "focus": follow["focus"],
        "depth": depth,
        "record_index": len(session.get("answers", [])) - 1,
        "started_at": time.time(),
    }
    app_db.append_practice_turn(
        session_id=sid,
        user_id=session.get("user_id"),
        role="assistant",
        content=follow["question"],
        memory_ids=[item.get("id", "") for item in session.get("memory_refs", [])],
    )
    return {
        "type": "follow_question",
        "follow_question": follow["question"],
        "focus": follow["focus"],
        "depth": depth,
        "max_depth": MAX_ARENA_FOLLOW,
        "mindmap": scene.get("mindmap", []),
    }


@router.post("/arena/next")
def arena_next(request: Request, payload: dict[str, Any] = Body(...)):
    sid = str(payload.get("sid", ""))
    session = _request_arena_session(request, sid)
    if not session:
        return {"code": -1, "error": "训练会话不存在"}
    total = _current_arena_scene(session)["total"]
    session["index"] += 1
    session["hint_level"] = 0
    session["active_follow"] = None
    session["follow_depth"] = 0
    if session["index"] >= total:
        all_evals = [item["evaluation"] for item in session["answers"]]
        keys = ["logic", "pressure", "accuracy", "adaptability", "mainline"]
        summary = {
            key: round(sum(item["dimensions"][key] for item in all_evals) / len(all_evals))
            if all_evals
            else 0
            for key in keys
        }
        session["finished"] = True
        session["finished_at"] = time.time()
        app_db.finish_practice_session(
            sid=sid,
            user_id=session.get("user_id"),
            summary=summary,
        )
        if session.get("user_id"):
            blindspots = []
            for item in session["answers"]:
                blindspots.extend(item.get("evaluation", {}).get("blindspots", []))
            blindspots = list(dict.fromkeys(str(item) for item in blindspots if str(item).strip()))[:6]
            track_name = (
                session.get("memory_scenario", {}).get("track_name")
                or ARENA_TRACKS[session["track"]][session["lang"]]
            )
            scenario_question = (
                session.get("memory_scenario", {}).get("question")
                or session.get("answers", [{}])[0].get("question", "")
            )
            memory_summary = (
                f"完成了一次{track_name}练习：{scenario_question[:80]}。"
                f" 还需要继续关注：{'、'.join(blindspots) if blindspots else '把回答收束为具体行动'}。"
            )
            memory_assistant.save_memory(
                int(session["user_id"]),
                memory_summary,
                kind="practice",
                module="practice",
                title=f"{track_name}复盘",
                source_type="practice",
                source_id=sid,
                confidence=0.84,
                importance=0.66,
            )
            app_db.merge_events(
                int(session["user_id"]),
                [
                    {
                        "id": f"practice_complete_{sid}",
                        "module": "practice",
                        "type": "practice_complete",
                        "payload": {
                            "score": round(sum(summary.values()) / max(1, len(summary))),
                            "dimensions": summary,
                            "blindspots": blindspots,
                            "track": session["track"],
                            "track_name": track_name,
                            "question": scenario_question,
                        },
                        "title": track_name,
                        "summary": memory_summary,
                        "createdAt": datetime.now().isoformat(timespec="seconds"),
                    }
                ],
            )
            memory_system.rebuild_user_memory(int(session["user_id"]))
        return {"done": True, "summary": summary, "answers": session["answers"]}
    app_db.append_practice_turn(
        session_id=sid,
        user_id=session.get("user_id"),
        role="assistant",
        content=_arena_public(session).get("question", ""),
        memory_ids=[item.get("id", "") for item in session.get("memory_refs", [])],
    )
    return {"done": False, "question": _arena_public(session)}


@router.get("/arena/report/{sid}")
def arena_report(request: Request, sid: str, lang: str = "") -> Response:
    session = _request_arena_session(request, sid)
    if not session:
        return Response(
            content='{"code":-1,"error":"Training session not found"}',
            media_type="application/json",
            status_code=404,
        )
    report_lang = _lang(lang or session.get("lang", "zh"))
    content = build_arena_report_pdf(session, report_lang)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="interview_review_{stamp}.pdf"',
        },
    )


@router.post("/attention/start")
def attention_start(payload: dict[str, Any] = Body(...)):
    lang = _lang(str(payload.get("lang", "zh")))
    exclude = str(payload.get("exclude", ""))
    pool = [item for item in ATTENTION_SCENARIOS if item["id"] != exclude]
    scenario = random.choice(pool or ATTENTION_SCENARIOS)
    return {"ok": True, "scenario": attention_public(scenario, lang)}


def _attention_local(scenario: dict[str, Any], response: str, lang: str) -> dict[str, Any]:
    # 认知映射：把事实约束与情绪/噪声词分开，主线分数用于训练
    # 注意偏向校正，而不是仅对“标准答案”做关键词命中。
    normalized = re.sub(r"\s+", " ", response.lower())

    stopwords = {"a", "an", "the", "of", "to", "and", "or", "in", "on", "is", "are"}

    def fact_present(fact: str, threshold: float = 0.45) -> bool:
        candidate = re.sub(r"\s+", " ", fact.lower()).strip()
        if candidate and candidate in normalized:
            return True
        tokens = re.findall(r"[a-z0-9][a-z0-9-]*|[\u4e00-\u9fff]{2,}", candidate)
        tokens = [token for token in tokens if token not in stopwords]
        if not tokens:
            return False
        if all(re.fullmatch(r"[\u4e00-\u9fff]+", token) for token in tokens):
            compact_response = re.sub(r"\s+", "", normalized)
            token_hits = sum(1 for token in tokens if token in compact_response)
        else:
            response_tokens = set(
                re.findall(r"[a-z0-9][a-z0-9-]*|[\u4e00-\u9fff]{2,}", normalized)
            )
            token_hits = sum(
                1
                for token in tokens
                if token in response_tokens
                or any(
                    len(token) >= 5
                    and SequenceMatcher(None, token, seen).ratio() >= 0.82
                    for seen in response_tokens
                )
            )
        return token_hits / len(tokens) >= threshold

    facts = scenario[f"facts_{lang}"]
    noise = scenario[f"noise_{lang}"]
    emotions = scenario[f"emotion_{lang}"]
    fact_hits = [item for item in facts if fact_present(item)]
    noise_hits = [item for item in noise if fact_present(item, 0.72)]
    emotion_hits = [item for item in emotions if fact_present(item, 0.7)]
    action_hits = sum(
        1
        for word in (["will", "first", "verify", "communicate", "update"] if lang == "en" else ["先", "立即", "验证", "沟通", "更新", "安排"])
        if word in normalized
    )
    fact_ratio = min(100, round(len(fact_hits) / max(len(facts), 1) * 100))
    emotion_ratio = min(100, round((len(noise_hits) + len(emotion_hits)) / max(len(noise) + len(emotions), 1) * 100))
    score = max(10, min(96, 35 + fact_ratio * 0.55 + min(action_hits, 3) * 5 - emotion_ratio * 0.22))
    biases = []
    if noise_hits:
        biases.append(
            f"注意力被无关细节占用：{'、'.join(noise_hits[:3])}"
            if lang == "zh"
            else f"Attention captured by low-relevance detail: {', '.join(noise_hits[:3])}"
        )
    if emotion_hits and fact_ratio < 60:
        biases.append(
            "情绪词进入判断，但事实约束还不够清楚。"
            if lang == "zh"
            else "Emotion entered the judgement while factual constraints remained underspecified."
        )
    if not action_hits:
        biases.append(
            "行动缺少明确顺序与验证点。"
            if lang == "zh"
            else "The action lacks an explicit sequence and verification point."
        )
    reframe = [
        (
            f"主线：{scenario[f'focus_{lang}']}"
            if lang == "zh"
            else f"Mainline: {scenario[f'focus_{lang}']}"
        ),
        (
            f"下一步：先守住 {facts[0]}，再围绕 {'、'.join(facts[1:3])} 协调资源。"
            if lang == "zh"
            else f"Next: protect {facts[0]}, then coordinate around {', '.join(facts[1:3])}."
        ),
        (
            "暂不处理：只影响情绪表达、但不改变行动选择的争论。"
            if lang == "zh"
            else "Defer: disputes that change emotional tone but not action."
        ),
    ]
    return {
        "mainline_score": round(score),
        "fact_ratio": fact_ratio,
        "emotion_ratio": emotion_ratio,
        "biases": biases,
        "reframe": reframe,
        "source": "local",
    }


@router.post("/attention/evaluate")
def attention_evaluate(payload: dict[str, Any] = Body(...)):
    # 与对抗舱共享同一套注意偏向原则：先固定事实，再选择行动，
    # 最后把不改变行动的争论暂时降噪。
    scenario = next((item for item in ATTENTION_SCENARIOS if item["id"] == payload.get("scenario_id")), None)
    if not scenario:
        return {"code": -1, "error": "训练材料不存在"}
    lang = _lang(str(payload.get("lang", "zh")))
    response_text = str(payload.get("response", "")).strip()
    if len(response_text) < 8:
        return {"code": -1, "error": "请先写出你的判断和行动。" if lang == "zh" else "State your judgement and action first."}
    data = _attention_local(scenario, response_text, lang)
    data["focus"] = scenario[f"focus_{lang}"]
    return data


@router.post("/report/pdf")
def cognitive_pdf(request: Request, payload: dict[str, Any] = Body(...)):
    user = current_user(request)
    events = payload.get("events", [])
    if not isinstance(events, list):
        events = []
    if user and not events:
        events = app_db.list_events(user["id"])
    events = events[:2_000]
    name = str(payload.get("profile_name") or (user or {}).get("username") or "").strip()[:40]
    lang = _lang(str(payload.get("lang", "zh")))
    demo = bool(payload.get("demo"))
    content = build_cognitive_report_pdf(events, name, lang, demo)
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": 'attachment; filename="mindpile_profile_report.pdf"',
        },
    )
