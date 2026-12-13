# -*- coding: utf-8 -*-
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from bank_data import BANK
from career_data import (
    INDUSTRY_JOBS,
    get_family_questions,
    get_industry_job_tree,
    get_phrase_groups,
)
from export_utils import build_report_docx, build_report_pdf
from app_db import init_db
from platform_api import router as platform_router
from data_api import router as data_router
from research_api import router as research_router
from ai_client import call_llm as call_provider


BASE_DIR = Path(__file__).resolve().parent
app = FastAPI(title="MindPile 真实任务训练与成果工作台")
static_dir = BASE_DIR / "static"
if static_dir.is_dir():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

init_db()
app.include_router(platform_router)
app.include_router(data_router)
app.include_router(research_router)

MAX_FOLLOW_DEPTH = max(1, min(int(os.getenv("MAX_FOLLOW_DEPTH", "2")), 3))

session_store: dict[str, dict[str, Any]] = {}

INDUSTRY_ALIASES = {
    "证券与基金": "证券",
    "财会与审计": "财会",
    "教育与培训": "教育",
    "医疗与健康": "医疗",
}
MODE_LABELS = {
    "single": "逐题练习",
    "batch": "全真面试 · 10 题",
}


@app.get("/")
async def read_index():
    index_path = BASE_DIR / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    fallback = static_dir / "index.html"
    if fallback.exists():
        return FileResponse(str(fallback))
    return {"msg": "未找到 index.html"}


def _now_text() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M")


def _stable_id(*parts: str) -> str:
    raw = "|".join(parts).encode("utf-8")
    return hashlib.sha1(raw).hexdigest()[:16]


def _catalog_job(internal_industry: str, job: str) -> tuple[str, str] | None:
    internal_job = INDUSTRY_JOBS.get(internal_industry, {}).get(job)
    if internal_job:
        return internal_industry, internal_job
    for source_industry, jobs in INDUSTRY_JOBS.items():
        display_industry = INDUSTRY_ALIASES.get(source_industry, source_industry)
        if display_industry == internal_industry and job in jobs:
            return source_industry, jobs[job]
    return None


def get_merged_industry_jobs() -> dict[str, list[str]]:
    merged: dict[str, set[str]] = {}
    for industry, jobs in get_industry_job_tree().items():
        display = INDUSTRY_ALIASES.get(industry, industry)
        merged.setdefault(display, set()).update(jobs)
    for industry, jobs in BANK.items():
        merged.setdefault(industry, set()).update(jobs.keys())
    return {industry: sorted(jobs) for industry, jobs in sorted(merged.items())}


def _convert_curated(industry: str, job: str, item: dict[str, Any]) -> dict[str, Any]:
    mind = item.get("mind") or {}
    branches = mind.get("branches") or []
    mindmap = [
        {
            "name": branch.get("label") or branch.get("name") or "要点",
            "children": branch.get("sub") or branch.get("children") or [],
        }
        for branch in branches
    ]
    if not mindmap:
        mindmap = [
            {"name": "关键概念", "children": item.get("keywords", [])[:4]},
        ]
    keywords = [str(x) for x in item.get("keywords", []) if str(x).strip()]
    question = str(item.get("q") or item.get("question") or "").strip()
    return {
        "qid": _stable_id(industry, job, question),
        "industry": industry,
        "job": job,
        "question": question,
        "hint_level1": "先给结论，再结合岗位场景说明依据与取舍。",
        "hint_level2": "、".join(keywords[:6]),
        "ref_answer": str(item.get("ans") or item.get("ref_answer") or "").strip(),
        "keywords": keywords,
        "mindmap": mindmap,
        "source": "curated",
    }


def _generic_questions(industry: str, job: str) -> list[dict[str, Any]]:
    found = _catalog_job(industry, job)
    family = found[1] if found else "operations"
    questions: list[dict[str, Any]] = []
    for index, raw in enumerate(get_family_questions(family), 1):
        question = str(raw["q"]).replace("{岗位}", job).replace("{行业}", industry)
        keywords = [str(x) for x in raw.get("keywords", [])]
        mind = raw.get("mind") or {}
        mindmap = [
            {
                "name": branch.get("label") or branch.get("name") or "要点",
                "children": branch.get("sub") or branch.get("children") or [],
            }
            for branch in mind.get("branches", [])
        ]
        questions.append(
            {
                "qid": _stable_id(industry, job, str(index), question),
                "industry": industry,
                "job": job,
                "question": question,
                "hint_level1": f"围绕{job}的核心任务，采用“情境-行动-结果-复盘”回答。",
                "hint_level2": "、".join(keywords[:6]),
                "ref_answer": str(raw.get("ans", "")),
                "keywords": keywords,
                "mindmap": mindmap,
                "source": "generic",
            }
        )
    return questions


def get_question_pool(industry: str, job: str) -> list[dict[str, Any]]:
    pool: list[dict[str, Any]] = []
    for item in BANK.get(industry, {}).get(job, []):
        converted = _convert_curated(industry, job, item)
        if converted["question"]:
            pool.append(converted)
    pool.extend(_generic_questions(industry, job))
    unique: dict[str, dict[str, Any]] = {}
    for item in pool:
        unique[item["qid"]] = item
    return list(unique.values())


def call_model(prompt: str, timeout: int = 20) -> str:
    return call_provider(prompt, timeout=timeout, temperature=0.25)


def extract_json(raw_text: str) -> dict[str, Any]:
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
    raise ValueError("未从模型返回中找到 JSON 对象")


def _clean_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def local_assessment(q: dict[str, Any], answer: str, *, is_follow: bool = False) -> dict[str, Any]:
    normalized = re.sub(r"\s+", "", answer).lower()
    keywords = _clean_list(q.get("keywords", []))
    hit = [word for word in keywords if word.lower().replace(" ", "") in normalized]
    miss = [word for word in keywords if word not in hit]
    ratio = len(hit) / max(len(keywords), 1)
    specificity = 1 if re.search(r"\d|%|项目|案例|当时|结果", answer) else 0
    length_bonus = min(len(normalized) / 180, 1)
    score = int(24 + ratio * 63 + specificity * 6 + length_bonus * 7)
    if len(normalized) < 15:
        score = min(score, 35)
    score = max(20, min(score, 96))

    if hit and miss:
        gap_text = f"已覆盖{'、'.join(hit[:3])}，但还需要展开{'、'.join(miss[:3])}。"
    elif hit:
        gap_text = f"核心要点覆盖较完整，重点补强{'、'.join(hit[:3])}背后的具体案例。"
    else:
        gap_text = f"描述方向可以，但缺少{'、'.join(keywords[:4]) or '岗位关键点'}等关键信息。"
    if is_follow:
        prefix = "追问回答" if score >= 60 else "追问回答偏概括"
        comment = f"{prefix}。{gap_text}建议补充你做了什么、如何验证以及结果。"
    else:
        prefix = "回答结构较完整" if score >= 60 else "回答有思路但仍偏概括"
        comment = f"{prefix}。{gap_text}建议用真实案例把行动和结果说具体。"
    return {
        "score": score,
        "hit_keywords": hit,
        "miss_keywords": miss,
        "comment": comment,
        "mindmap": q.get("mindmap", []),
        "grading_source": "local",
    }


def assess_answer(q: dict[str, Any], answer: str, *, is_follow: bool = False) -> dict[str, Any]:
    fallback = local_assessment(q, answer, is_follow=is_follow)
    prompt = f"""
你是专业面试考官。请严格输出一个 JSON 对象，不要 markdown。
岗位：{q.get('industry')} / {q.get('job')}
题目：{q.get('question')}
参考关键词：{q.get('keywords')}
回答类型：{"压力追问" if is_follow else "主问题"}
候选人回答：{answer}
JSON 字段：
score: 0-100 的整数
hit_keywords: 命中的关键词数组
miss_keywords: 缺失的关键词数组
comment: 80-140 字，先讲有效之处，再给一个具体改进动作，不能空泛
""".strip()
    try:
        data = extract_json(call_model(prompt))
        score = int(float(data.get("score", fallback["score"])))
        data["score"] = max(0, min(score, 100))
        data["hit_keywords"] = _clean_list(data.get("hit_keywords")) or fallback["hit_keywords"]
        data["miss_keywords"] = _clean_list(data.get("miss_keywords")) or fallback["miss_keywords"]
        data["comment"] = str(data.get("comment") or fallback["comment"]).strip()
        data["mindmap"] = data.get("mindmap") or fallback["mindmap"]
        data["grading_source"] = "ai"
        return data
    except Exception:
        return fallback


def _new_session(sid: str, industry: str, job: str, mode: str) -> dict[str, Any]:
    existing = session_store.get(sid)
    if existing and existing.get("industry") == industry and existing.get("job") == job:
        existing["mode"] = mode if mode in MODE_LABELS else "single"
        existing["updated_at"] = time.time()
        return existing
    session = {
        "sid": sid,
        "industry": industry,
        "job": job,
        "mode": mode if mode in MODE_LABELS else "single",
        "created_at": time.time(),
        "updated_at": time.time(),
        "q": None,
        "start_time": time.time(),
        "records": [],
        "weak": [],
        "last_record_id": None,
        "active_follow": None,
        "batch_progress": 0,
        "batch_cycle_ids": [],
        "batch_summary": None,
        "recent_question_ids": [],
    }
    session_store[sid] = session
    return session


def _pick_question(pool: list[dict[str, Any]], recent_ids: list[str]) -> dict[str, Any]:
    fresh = [item for item in pool if item["qid"] not in recent_ids[-3:]]
    return random.choice(fresh or pool)


def _session_or_error(sid: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not sid:
        return None, {"code": -1, "error": "缺少会话编号"}
    session = session_store.get(sid)
    if not session:
        return None, {"code": -1, "error": "会话不存在，请先开始面试"}
    return session, None


def _record_for_report(record: dict[str, Any]) -> dict[str, Any]:
    copy = dict(record)
    scores = [int(record.get("score", 0))]
    scores.extend(int(follow.get("score", 0)) for follow in record.get("follow_ups", []))
    copy["score"] = min(scores)
    copy["follow_ups"] = [dict(follow) for follow in record.get("follow_ups", [])]
    return copy


def build_session_report(sid: str, scope: str = "wrong") -> dict[str, Any]:
    session = session_store.get(sid)
    if not session:
        raise KeyError("会话不存在")
    records = session.get("records", [])
    report_records = [_record_for_report(item) for item in records]
    wrong = [
        item
        for item in report_records
        if int(item.get("score", 0)) < 60
        or any(int(follow.get("score", 0)) < 60 for follow in item.get("follow_ups", []))
    ]
    scores = [int(item.get("score", 0)) for item in records]
    avg_score = round(sum(scores) / len(scores)) if scores else 0
    follow_count = sum(len(item.get("follow_ups", [])) for item in records)
    weak_points: list[str] = []
    for record in records:
        for keyword in record.get("miss_keywords", []):
            if keyword not in weak_points:
                weak_points.append(keyword)
        for follow in record.get("follow_ups", []):
            for keyword in follow.get("miss_keywords", []):
                if keyword not in weak_points:
                    weak_points.append(keyword)

    batch_summary = session.get("batch_summary") or {}
    if avg_score >= 80:
        overview = "整体表达清晰，岗位核心要点覆盖较好，已经具备较稳定的面试输出。下一步重点是把案例细节和量化结果讲得更扎实。"
    elif avg_score >= 60:
        overview = "回答具备基本结构，能够说明思路，但部分关键能力还停留在结论层。继续用具体经历证明判断、行动和结果，会明显提升说服力。"
    elif records:
        overview = "当前回答较概括，关键信息和案例证据不足。建议先使用常用话术建立答题结构，再针对薄弱关键词逐项补充真实经历。"
    else:
        overview = "本场还没有完成有效作答。可以先选择岗位、朗读题目并使用语音或文字完成第一题。"

    if weak_points:
        suggestion = (
            f"优先复习：{'、'.join(weak_points[:6])}。每个知识点准备一个 90 秒案例，"
            "按“背景-任务-行动-结果-复盘”复述，并再次进行压力追问练习。"
        )
    else:
        suggestion = "继续增加真实案例中的量化结果，并练习在追问下说明风险、取舍和验证方式。"

    return {
        "meta": {
            "sid": sid,
            "industry": session.get("industry", ""),
            "job": session.get("job", ""),
            "mode": session.get("mode", "single"),
            "mode_label": MODE_LABELS.get(session.get("mode", "single"), "逐题练习"),
            "generated_at": _now_text(),
        },
        "stats": {
            "answered": len(records),
            "avg_score": avg_score,
            "wrong_count": len(wrong),
            "follow_count": follow_count,
        },
        "overview": batch_summary.get("overall_comment") or overview,
        "suggestion": batch_summary.get("suggestion") or suggestion,
        "weak_points": weak_points[:10],
        "wrong_items": wrong if scope != "all" else report_records,
        "records": report_records,
    }


def _fallback_follow(record: dict[str, Any], depth: int, job: str) -> dict[str, str]:
    missed = record.get("miss_keywords", [])
    if depth <= 1 and missed:
        focus = f"{missed[0]}"
        question = (
            f"你刚才的回答里没有充分展开“{missed[0]}”。作为{job}，"
            "请结合一个真实场景说明你当时怎么判断、采取了什么行动，结果如何？"
        )
        rationale = "检查回答是否只有结论，缺少可验证的经历证据。"
    elif depth <= 1:
        focus = "案例证据"
        question = (
            f"你刚才讲的是思路。如果把这套方法用到{job}的真实工作里，"
            "请给我一个具体案例，并说明你本人承担了哪一部分？"
        )
        rationale = "追问个人贡献、行动细节和最终结果。"
    else:
        focus = "边界与风险"
        question = (
            "假设时间只剩一半，同时关键协作方不配合，你刚才的方案还成立吗？"
            "你会优先保住什么、放弃什么，如何判断方案已经失败？"
        )
        rationale = "检查压力条件下的取舍、风险意识和止损标准。"
    return {
        "follow_question": question,
        "focus": focus,
        "rationale": rationale,
        "source": "local",
    }


def generate_follow(record: dict[str, Any], session: dict[str, Any]) -> dict[str, Any]:
    depth = len(record.get("follow_ups", [])) + 1
    fallback = _fallback_follow(record, depth, session.get("job", ""))
    previous = record.get("follow_ups", [])
    prompt = f"""
你是压力面试官。根据候选人主回答和已有追问，生成下一轮追问。
严格输出 JSON，不要 markdown。
岗位：{session.get('industry')} / {session.get('job')}
主问题：{record.get('question')}
主回答：{record.get('user_answer')}
遗漏关键词：{record.get('miss_keywords')}
已有追问记录：{json.dumps(previous, ensure_ascii=False)}
当前追问轮次：{depth}
要求：
1. 只追问一个问题，不要给答案。
2. 必须承接上一轮回答，优先追问证据、个人贡献、取舍、风险或量化结果。
3. 语气专业、有压力但不要攻击。
JSON 字段：follow_question, focus, rationale
""".strip()
    try:
        data = extract_json(call_model(prompt))
        question = str(data.get("follow_question") or "").strip()
        if not question:
            return fallback
        return {
            "follow_question": question,
            "focus": str(data.get("focus") or "经历证据"),
            "rationale": str(data.get("rationale") or ""),
            "source": "ai",
        }
    except Exception:
        return fallback


def build_batch_summary(session: dict[str, Any], cycle_ids: list[str]) -> dict[str, Any]:
    records = [r for r in session["records"] if r.get("record_id") in cycle_ids]
    scores = [int(item.get("score", 0)) for item in records]
    avg_score = round(sum(scores) / len(scores)) if scores else 0
    weak_points: list[str] = []
    for record in records:
        for keyword in record.get("miss_keywords", []):
            if keyword not in weak_points:
                weak_points.append(keyword)
    overview = (
        f"本组 10 题平均 {avg_score} 分。"
        + ("整体结构稳定，继续补充量化证据与风险应对。" if avg_score >= 75 else "回答有基本思路，但关键能力和案例细节仍需加强。")
    )
    suggestion = (
        f"优先复习 {'、'.join(weak_points[:6])}。"
        if weak_points
        else "继续用 STAR 结构练习，并为每道题准备一个可追问的真实案例。"
    )
    prompt = f"""
你是资深面试官，请严格输出 JSON。下面是候选人连续 10 题的作答记录。
岗位：{session.get('industry')} / {session.get('job')}
记录：{json.dumps(records, ensure_ascii=False)}
字段：
avg_score: 0-100 整数
weak_points: 薄弱知识点数组
overall_comment: 150 字内整体评价
suggestion: 100 字内下一步建议
""".strip()
    try:
        data = extract_json(call_model(prompt))
        summary = {
            "avg_score": max(0, min(int(float(data.get("avg_score", avg_score))), 100)),
            "weak_points": _clean_list(data.get("weak_points")) or weak_points[:8],
            "overall_comment": str(data.get("overall_comment") or overview),
            "suggestion": str(data.get("suggestion") or suggestion),
        }
    except Exception:
        summary = {
            "avg_score": avg_score,
            "weak_points": weak_points[:8],
            "overall_comment": overview,
            "suggestion": suggestion,
        }
    summary["records"] = records
    return summary


@app.get("/api/health")
def health():
    catalog = get_merged_industry_jobs()
    return {
        "ok": True,
        "industries": len(catalog),
        "jobs": sum(len(jobs) for jobs in catalog.values()),
        "llm_enabled": os.getenv("DISABLE_LLM") != "1",
        "max_follow_depth": MAX_FOLLOW_DEPTH,
    }


@app.get("/api/industry-job")
def get_industry_job():
    return get_merged_industry_jobs()


@app.get("/api/phrases")
def get_phrases():
    return {"items": get_phrase_groups()}


@app.post("/api/random-question")
def random_q(payload: dict[str, Any] = Body(...)):
    industry = str(payload.get("industry", "")).strip()
    job = str(payload.get("job", "")).strip()
    sid = str(payload.get("sid", "")).strip()
    mode = str(payload.get("mode", "single")).strip()
    if not sid or not industry or not job:
        return {"code": -1, "msg": "请先选择行业和岗位"}
    pool = get_question_pool(industry, job)
    if not pool:
        return {"code": -1, "msg": "该行业岗位暂时没有可用题目"}
    session = _new_session(sid, industry, job, mode)
    q = _pick_question(pool, session.get("recent_question_ids", []))
    session["q"] = q
    session["start_time"] = time.time()
    session["active_follow"] = None
    session["recent_question_ids"] = (session.get("recent_question_ids", []) + [q["qid"]])[-12:]
    session["updated_at"] = time.time()
    return q


@app.post("/api/submit-answer")
def submit_answer(payload: dict[str, Any] = Body(...)):
    answer = str(payload.get("answer", "")).strip()
    sid = str(payload.get("sid", "")).strip()
    source = str(payload.get("source", "text")).strip()
    session, error = _session_or_error(sid)
    if error:
        return error
    if not session.get("q"):
        return {"code": -1, "error": "当前没有题目，请先抽题"}
    if not answer:
        return {"code": -1, "error": "回答为空，请重新作答"}

    q = session["q"]
    cost = round(time.time() - session.get("start_time", time.time()), 1)
    assessment = assess_answer(q, answer)
    record = {
        "record_id": _stable_id(sid, q["qid"], str(time.time())),
        "question": q["question"],
        "ref_answer": q["ref_answer"],
        "user_answer": answer,
        "time_cost": cost,
        "keywords": q["keywords"],
        "hit_keywords": assessment["hit_keywords"],
        "miss_keywords": assessment["miss_keywords"],
        "score": assessment["score"],
        "comment": assessment["comment"],
        "mindmap": assessment["mindmap"],
        "grading_source": assessment.get("grading_source", "local"),
        "answer_source": source,
        "follow_ups": [],
        "created_at": _now_text(),
    }
    session["records"].append(record)
    session["last_record_id"] = record["record_id"]
    session["active_follow"] = None
    session["updated_at"] = time.time()
    if record["score"] < 60:
        session["weak"].append(q)

    if session.get("mode") == "batch":
        session["batch_progress"] = int(session.get("batch_progress", 0)) + 1
        session["batch_cycle_ids"].append(record["record_id"])
        count = session["batch_progress"]
        if count >= 10:
            cycle_ids = list(session["batch_cycle_ids"])
            summary = build_batch_summary(session, cycle_ids)
            session["batch_summary"] = summary
            session["batch_progress"] = 0
            session["batch_cycle_ids"] = []
            return {"type": "batch_end", "data": summary}
        return {
            "type": "batch_wait",
            "count": count,
            "record": record,
            "msg": f"已完成 {count}/10 题，正在进入下一题",
        }

    return {"type": "single", "data": record}


@app.post("/api/start-follow")
def start_follow(payload: dict[str, Any] = Body(...)):
    sid = str(payload.get("sid", "")).strip()
    session, error = _session_or_error(sid)
    if error:
        return error
    records = session.get("records", [])
    if not records:
        return {"code": -1, "error": "请先完成一道主问题"}
    record = records[-1]
    if len(record.get("follow_ups", [])) >= MAX_FOLLOW_DEPTH:
        return {
            "code": -1,
            "done": True,
            "error": f"本题已完成 {MAX_FOLLOW_DEPTH} 轮追问",
        }
    active = session.get("active_follow")
    if active and active.get("record_id") == record["record_id"]:
        return {"type": "follow_question", **active, "max_depth": MAX_FOLLOW_DEPTH}
    generated = generate_follow(record, session)
    depth = len(record.get("follow_ups", [])) + 1
    active = {
        "record_id": record["record_id"],
        "question": generated["follow_question"],
        "focus": generated["focus"],
        "rationale": generated.get("rationale", ""),
        "depth": depth,
        "source": generated.get("source", "local"),
        "start_time": time.time(),
    }
    session["active_follow"] = active
    session["updated_at"] = time.time()
    return {"type": "follow_question", **active, "max_depth": MAX_FOLLOW_DEPTH}


@app.post("/api/submit-follow-answer")
def submit_follow_answer(payload: dict[str, Any] = Body(...)):
    answer = str(payload.get("answer", "")).strip()
    sid = str(payload.get("sid", "")).strip()
    source = str(payload.get("source", "text")).strip()
    session, error = _session_or_error(sid)
    if error:
        return error
    if not answer:
        return {"code": -1, "error": "追问回答为空，请重新作答"}
    active = session.get("active_follow")
    if not active:
        return {"code": -1, "error": "当前没有待回答的追问"}
    record = next(
        (item for item in session.get("records", []) if item["record_id"] == active["record_id"]),
        None,
    )
    if not record:
        return {"code": -1, "error": "找不到对应的主问题记录"}
    q = session.get("q")
    if not q:
        return {"code": -1, "error": "题目上下文丢失，请重新抽题"}
    assessment = assess_answer(q, answer, is_follow=True)
    cost = round(time.time() - active.get("start_time", time.time()), 1)
    follow = {
        "question": active["question"],
        "focus": active.get("focus", ""),
        "user_answer": answer,
        "time_cost": cost,
        "score": assessment["score"],
        "hit_keywords": assessment["hit_keywords"],
        "miss_keywords": assessment["miss_keywords"],
        "comment": assessment["comment"],
        "answer_source": source,
        "created_at": _now_text(),
    }
    record["follow_ups"].append(follow)
    session["active_follow"] = None
    session["updated_at"] = time.time()
    can_more = len(record["follow_ups"]) < MAX_FOLLOW_DEPTH
    return {
        "type": "follow_result",
        "data": follow,
        "record_id": record["record_id"],
        "follow_index": len(record["follow_ups"]),
        "can_follow_more": can_more,
        "max_depth": MAX_FOLLOW_DEPTH,
    }


@app.post("/api/get-opening")
def opening(payload: dict[str, Any] = Body(...)):
    industry = str(payload.get("industry", "")).strip()
    job = str(payload.get("job", "")).strip()
    if not industry or not job:
        return {"error": "请先选择行业和岗位"}
    fallback = (
        f"你好，欢迎参加今天的{industry}·{job}面试。我们会围绕岗位能力、真实经历和解决问题的思路展开，"
        "过程中可能会追问细节。回答时先给结论，再结合具体案例说明。我们开始吧。"
    )
    try:
        content = call_model(
            f"你是{industry}·{job}岗位面试官，写一段自然、专业的中文面试开场白，"
            "说明会关注真实经历和追问，100 字以内，只输出开场白。",
            timeout=15,
        )
        return {"opening": content}
    except Exception:
        return {"opening": fallback, "fallback": True}


@app.get("/api/weak-question")
def get_weak(sid: str):
    session, error = _session_or_error(sid)
    if error:
        return {"msg": error["error"]}
    if not session.get("weak"):
        return {"msg": "暂未积累错题。先完成 1-2 道题即可开始错题重练。"}
    q = random.choice(session["weak"])
    session["q"] = q
    session["start_time"] = time.time()
    session["active_follow"] = None
    session["updated_at"] = time.time()
    return q


@app.post("/api/reset-session")
def reset_session(payload: dict[str, Any] = Body(...)):
    sid = str(payload.get("sid", "")).strip()
    session_store.pop(sid, None)
    return {"ok": True}


@app.get("/api/report")
def report_data(sid: str, scope: str = "wrong"):
    try:
        return build_session_report(sid, scope)
    except KeyError:
        return {"code": -1, "error": "会话不存在，暂无可导出报告"}


@app.get("/api/export-report")
def export_report(sid: str, format: str = "pdf", scope: str = "wrong"):
    try:
        report = build_session_report(sid, scope)
    except KeyError:
        return Response(
            content="会话不存在，暂无可导出报告",
            media_type="text/plain; charset=utf-8",
            status_code=404,
        )
    report_format = format.lower()
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    if report_format == "pdf":
        content = build_report_pdf(report)
        media_type = "application/pdf"
        suffix = "pdf"
    elif report_format in {"docx", "wps"}:
        content = build_report_docx(report)
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        suffix = "docx"
    else:
        return Response(
            content="仅支持 pdf 或 docx/wps",
            media_type="text/plain; charset=utf-8",
            status_code=400,
        )
    filename = f"interview_report_{stamp}.{suffix}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)
