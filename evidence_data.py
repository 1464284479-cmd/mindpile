# -*- coding: utf-8 -*-
"""Profile-aware evidence court cases."""

from __future__ import annotations

import random
from typing import Any


CASES: list[dict[str, Any]] = [
    {
        "id": "channel_cagr",
        "domain_zh": "运营与增长",
        "domain_en": "Growth and operations",
        "roles": ["运营", "市场", "增长", "电商", "销售", "manager", "marketing", "growth", "sales"],
        "title_zh": "增长最快的渠道，值得继续加预算吗？",
        "title_en": "Should the fastest-growing channel get more budget?",
        "claim_zh": "A 渠道收入同比增长 80%，增长最快，因此下季度应把预算全部转向 A 渠道。",
        "claim_en": "Channel A revenue is up 80% year over year, so next quarter's entire budget should shift to Channel A.",
        "context_zh": "桌面上有三份材料。你只能向负责人出示一份最关键的证据。",
        "context_en": "Three pieces of material are on the table. Present the one exhibit that most changes the decision.",
        "evidence": [
            {
                "id": "refund",
                "zh": "A 渠道退款率 38%，B 渠道 8%。",
                "en": "Channel A has a 38% refund rate; Channel B has 8%.",
            },
            {
                "id": "traffic",
                "zh": "A 渠道本季度投放金额是上季度的三倍。",
                "en": "Channel A's media spend tripled this quarter.",
            },
            {
                "id": "samples",
                "zh": "A 渠道新上线，B 渠道已有三年用户积累。",
                "en": "Channel A just launched; Channel B has three years of users.",
            },
        ],
        "correct": "refund",
        "explanation_zh": "收入增长不等于高质量增长。高退款率直接改变单位经济性，单看同比收入会把规模误当成价值。",
        "explanation_en": "Revenue growth is not quality growth. A high refund rate changes unit economics and makes scale look like value.",
        "action_zh": "同时比较净收入、获客成本、退款率和复购率，再做渠道预算分配。",
        "action_en": "Compare net revenue, acquisition cost, refund rate, and repeat purchase before allocating budget.",
    },
    {
        "id": "profit_oneoff",
        "domain_zh": "财务与经营",
        "domain_en": "Finance and operations",
        "roles": ["财务", "会计", "审计", "经营", "金融", "finance", "accounting", "analyst"],
        "title_zh": "利润增长就等于经营改善吗？",
        "title_en": "Does profit growth prove the business improved?",
        "claim_zh": "本月利润增长 45%，说明主营业务效率显著提升。",
        "claim_en": "Profit rose 45% this month, proving the core business became significantly more efficient.",
        "context_zh": "财务负责人需要判断利润改善是否可持续。请找出最关键的反证。",
        "context_en": "The finance lead needs to know whether the improvement is sustainable. Find the strongest counter-evidence.",
        "evidence": [
            {
                "id": "oneoff",
                "zh": "利润中含一笔一次性资产处置收益，占本月利润的 60%。",
                "en": "The profit includes a one-off asset sale representing 60% of the month's profit.",
            },
            {
                "id": "headcount",
                "zh": "员工人数本月保持不变。",
                "en": "Headcount stayed flat this month.",
            },
            {
                "id": "currency",
                "zh": "报表以人民币计价。",
                "en": "The report is denominated in RMB.",
            },
        ],
        "correct": "oneoff",
        "explanation_zh": "一次性收益不能代表持续经营能力。去掉非经常性损益后，主营业务的改善可能并不成立。",
        "explanation_en": "One-off gains do not establish recurring operating performance. Strip them out before judging core improvement.",
        "action_zh": "拆出非经常性损益，再比较毛利、经营现金流和同口径利润率。",
        "action_en": "Isolate non-recurring items, then compare gross profit, operating cash flow, and like-for-like margin.",
    },
    {
        "id": "hiring_speed",
        "domain_zh": "招聘与人才",
        "domain_en": "Hiring and people",
        "roles": ["HR", "招聘", "人力", "人事", "猎头", "people", "recruiter", "human resources"],
        "title_zh": "招聘周期缩短，说明招聘更强了吗？",
        "title_en": "Does a shorter hiring cycle prove better recruiting?",
        "claim_zh": "平均招聘周期从 30 天缩短到 12 天，招聘效率明显提升，应继续压缩到 7 天。",
        "claim_en": "Average time-to-hire fell from 30 to 12 days. Recruiting is clearly more efficient and should be cut to seven days.",
        "context_zh": "团队正在讨论是否把招聘周期设为唯一核心指标。",
        "context_en": "The team is deciding whether time-to-hire should become the only core metric.",
        "evidence": [
            {
                "id": "attrition",
                "zh": "同一时期，新员工 90 天流失率从 9% 升至 27%。",
                "en": "During the same period, 90-day new-hire attrition rose from 9% to 27%.",
            },
            {
                "id": "jobs",
                "zh": "招聘团队本月使用了新的面试评分表。",
                "en": "The recruiting team introduced a new interview scorecard this month.",
            },
            {
                "id": "channel",
                "zh": "内推渠道占比提高。",
                "en": "The share of employee referrals increased.",
            },
        ],
        "correct": "attrition",
        "explanation_zh": "速度只有在质量稳定的前提下才有意义。高早期流失率说明招聘周期可能牺牲了匹配度。",
        "explanation_en": "Speed only matters when quality holds. Higher early attrition suggests hiring may have traded speed for fit.",
        "action_zh": "把招聘周期与 90 天留存、用人经理满意度和试用期绩效一起看。",
        "action_en": "Track time-to-hire together with 90-day retention, manager satisfaction, and probation performance.",
    },
    {
        "id": "release_stability",
        "domain_zh": "技术与产品",
        "domain_en": "Technology and product",
        "roles": ["开发", "工程师", "测试", "产品", "运维", "software", "engineer", "developer", "product", "qa"],
        "title_zh": "一周没有故障，可以取消灰度吗？",
        "title_en": "No incidents for a week: can the team skip the canary release?",
        "claim_zh": "新版本上线一周没有故障，说明风险很低，下次可以直接全量发布。",
        "claim_en": "The new version ran for a week without incidents, so future releases can skip canary and go fully live.",
        "context_zh": "负责人想减少发布流程，提高迭代速度。请选择最能改变判断的证据。",
        "context_en": "Leadership wants a faster release process. Choose the evidence that most changes the decision.",
        "evidence": [
            {
                "id": "coverage",
                "zh": "本周只有 2% 的用户进入了新版本。",
                "en": "Only 2% of users received the new version this week.",
            },
            {
                "id": "owners",
                "zh": "发布负责人认为流程还可以优化。",
                "en": "The release owner believes the process can still improve.",
            },
            {
                "id": "docs",
                "zh": "本次发布准备了变更说明。",
                "en": "The team prepared release notes for this update.",
            },
        ],
        "correct": "coverage",
        "explanation_zh": "极低覆盖率无法证明全量风险。没有故障可能只是样本太小，而不是版本足够稳定。",
        "explanation_en": "A tiny exposure does not prove full-scale safety. No incidents may simply reflect an insufficient sample.",
        "action_zh": "逐级提高灰度比例，并设置错误率、延迟、核心转化和回滚阈值。",
        "action_en": "Increase canary exposure in stages with error-rate, latency, conversion, and rollback thresholds.",
    },
    {
        "id": "survey_rating",
        "domain_zh": "通用数据分析",
        "domain_en": "General data analysis",
        "roles": [],
        "title_zh": "满意度 4.6 分，可以证明产品优秀吗？",
        "title_en": "Does a 4.6 satisfaction score prove the product is excellent?",
        "claim_zh": "用户满意度达到 4.6 分，产品体验已经达到行业领先水平。",
        "claim_en": "User satisfaction reached 4.6 out of 5, proving industry-leading product experience.",
        "context_zh": "这是一次内部汇报。请找出最需要补充的关键背景。",
        "context_en": "This is an internal report. Identify the most important missing context.",
        "evidence": [
            {
                "id": "response",
                "zh": "问卷只回收了 40 份，且主要来自最活跃用户。",
                "en": "Only 40 responses were collected, mostly from the most active users.",
            },
            {
                "id": "scale",
                "zh": "评分采用 1 至 5 分制。",
                "en": "The survey uses a 1-to-5 scale.",
            },
            {
                "id": "date",
                "zh": "调研持续了五天。",
                "en": "The survey ran for five days.",
            },
        ],
        "correct": "response",
        "explanation_zh": "4.6 分缺少样本量和人群代表性。活跃用户的评分不能直接代表所有用户，更不能外推行业水平。",
        "explanation_en": "The score lacks sample size and population context. Responses from active users cannot represent all users or prove industry leadership.",
        "action_zh": "报告样本量、响应率、用户分层和置信区间，再与真实行业基准比较。",
        "action_en": "Report sample size, response rate, user segments, and confidence interval before comparing with an external benchmark.",
    },
]


def _public_case(case: dict[str, Any], lang: str, profession: str, industry: str) -> dict[str, Any]:
    return {
        "id": case["id"],
        "domain": case[f"domain_{lang}"],
        "title": case[f"title_{lang}"],
        "claim": case[f"claim_{lang}"],
        "context": case[f"context_{lang}"],
        "evidence": [
            {"id": item["id"], "text": item[lang]}
            for item in case["evidence"]
        ],
        "recommended_for": profession or industry or ("all users" if lang == "en" else "通用用户"),
    }


def choose_cases(
    profession: str,
    industry: str,
    lang: str,
    exclude: str | list[str] = "",
    count: int = 1,
) -> list[dict[str, Any]]:
    excluded = {exclude} if isinstance(exclude, str) else set(exclude)
    excluded.discard("")
    profile_text = f"{profession} {industry}".lower()
    pool = [case for case in CASES if case["id"] not in excluded]
    if not pool:
        pool = list(CASES)
    random.shuffle(pool)
    pool.sort(
        key=lambda case: sum(
            1 for role in case["roles"] if role.lower() in profile_text
        ),
        reverse=True,
    )
    count = max(1, min(int(count), len(pool)))
    return [
        _public_case(case, lang, profession, industry)
        for case in pool[:count]
    ]


def choose_case(
    profession: str,
    industry: str,
    lang: str,
    exclude: str = "",
) -> dict[str, Any]:
    return choose_cases(profession, industry, lang, exclude, 1)[0]


def check_case(case_id: str, card_id: str, lang: str) -> dict[str, Any]:
    case = next((item for item in CASES if item["id"] == case_id), None)
    if not case:
        raise KeyError("case")
    return {
        "correct": card_id == case["correct"],
        "correct_card": case["correct"],
        "explanation": case[f"explanation_{lang}"],
        "action": case[f"action_{lang}"],
    }
