# -*- coding: utf-8 -*-
"""Data canvas and profile-aware Evidence Court."""

from __future__ import annotations

import base64
import csv
import io
import json
import math
import os
import re
import uuid
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from statistics import median
from typing import Any

from fastapi import APIRouter, Body, Request, Response
from openpyxl import Workbook, load_workbook

import app_db
import data_memory
from evidence_data import check_case, choose_cases


router = APIRouter(prefix="/api")
BASE_DIR = Path(__file__).resolve().parent
DATA_ROOT = Path(
    os.environ.get(
        "COGNITIVE_DATA_DIR",
        str(BASE_DIR.parents[1] / "temp" / "cognitive-studio"),
    )
).resolve()
DATASET_DIR = DATA_ROOT / "datasets"
DATASET_DIR.mkdir(parents=True, exist_ok=True)
MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_ROWS = 5_000
SESSION_COOKIE = "cognitive_studio_session"


def _lang(value: str) -> str:
    return "en" if str(value).lower().startswith("en") else "zh"


def _owner_id(request: Request | None = None) -> int:
    if request is None:
        return 0
    user = app_db.resolve_session(request.cookies.get(SESSION_COOKIE, ""))
    return int(user["id"]) if user else 0


def _safe_filename(value: str) -> str:
    stem = Path(value or "dataset").stem
    cleaned = re.sub(r"[^A-Za-z0-9_\-\u4e00-\u9fff]+", "_", stem).strip("_")
    return cleaned[:60] or "dataset"


def _coerce_number(value: Any) -> int | float | None:
    if isinstance(value, bool) or value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return value
    text = str(value).strip().replace(",", "").replace("，", "")
    text = text.rstrip("%").strip().lstrip("¥$€£")
    if not re.fullmatch(r"[-+]?\d+(?:\.\d+)?", text):
        return None
    number = float(text)
    return int(number) if number.is_integer() else round(number, 6)


def _normalize_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (int, float, bool)):
        return value
    number = _coerce_number(value)
    return number if number is not None else str(value).strip()


def _parse_csv(payload: bytes) -> tuple[list[str], list[dict[str, Any]]]:
    text = None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            text = payload.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError("无法识别 CSV 编码")
    reader = csv.DictReader(io.StringIO(text))
    headers = [str(item or "").strip() for item in (reader.fieldnames or [])]
    headers = _unique_headers(headers)
    rows = []
    for raw in reader:
        if len(rows) >= MAX_ROWS:
            break
        row = {}
        for index, header in enumerate(headers):
            original = list(raw.keys())[index] if index < len(raw) else header
            row[header] = _normalize_value(raw.get(original))
        rows.append(row)
    return headers, rows


def _parse_xlsx(payload: bytes) -> tuple[list[str], list[dict[str, Any]]]:
    workbook = load_workbook(io.BytesIO(payload), read_only=True, data_only=True)
    sheet = workbook[workbook.sheetnames[0]]
    values = sheet.iter_rows(values_only=True)
    first = next(values, None)
    if not first:
        return [], []
    headers = _unique_headers([str(item or "").strip() for item in first])
    rows = []
    for raw in values:
        if len(rows) >= MAX_ROWS:
            break
        row = {}
        for index, header in enumerate(headers):
            row[header] = _normalize_value(raw[index] if index < len(raw) else None)
        rows.append(row)
    workbook.close()
    return headers, rows


def _parse_pasted_table(text: str) -> tuple[list[str], list[dict[str, Any]], str]:
    lines = [line.rstrip() for line in text.strip().splitlines() if line.strip()]
    if len(lines) < 2:
        raise ValueError("至少需要一行表头和一行数据")
    sample = "\n".join(lines[:8])
    delimiter = None
    delimiter_name = "whitespace"
    for candidate, name in (("\t", "tab"), ("|", "pipe"), (";", "semicolon"), (",", "comma")):
        if candidate in sample:
            delimiter = candidate
            delimiter_name = name
            break
    if delimiter:
        parsed = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter))
    else:
        parsed = [
            [cell.strip() for cell in re.split(r"[ \t\u3000]{2,}", line.strip())]
            for line in lines
        ]
        if any(len(row) < 2 for row in parsed):
            raise ValueError("无法识别列分隔，请使用 Tab、逗号、分号或竖线")
    parsed = [row for row in parsed if any(str(cell).strip() for cell in row)]
    if len(parsed) < 2:
        raise ValueError("没有找到可分析的数据行")
    width = max(len(row) for row in parsed)
    headers = _unique_headers(
        [
            str(parsed[0][index]).strip() if index < len(parsed[0]) else ""
            for index in range(width)
        ]
    )
    rows = []
    for raw in parsed[1 : MAX_ROWS + 1]:
        rows.append(
            {
                header: _normalize_value(raw[index] if index < len(raw) else None)
                for index, header in enumerate(headers)
            }
        )
    return headers, rows, delimiter_name


def _unique_headers(headers: list[str]) -> list[str]:
    result = []
    used = set()
    for index, header in enumerate(headers, 1):
        name = header or f"column_{index}"
        candidate = name
        suffix = 2
        while candidate in used:
            candidate = f"{name}_{suffix}"
            suffix += 1
        used.add(candidate)
        result.append(candidate)
    return result


def _infer_columns(headers: list[str], rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    columns = []
    for header in headers:
        values = [row.get(header) for row in rows]
        non_null = [value for value in values if value not in (None, "")]
        numeric = [value for value in non_null if isinstance(value, (int, float))]
        is_number = bool(non_null) and len(numeric) / len(non_null) >= 0.8
        kind = "number" if is_number else "text"
        if not is_number:
            date_hits = sum(bool(re.search(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", str(value))) for value in non_null[:30])
            if non_null and date_hits / min(len(non_null), 30) >= 0.7:
                kind = "date"
        item = {
            "name": header,
            "type": kind,
            "missing": len(values) - len(non_null),
        }
        if is_number:
            item["min"] = min(numeric)
            item["max"] = max(numeric)
        columns.append(item)
    return columns


def _dataset_path(dataset_id: str, user_id: int = 0) -> Path:
    if not re.fullmatch(r"[a-f0-9]{24}", dataset_id):
        raise ValueError("数据集编号无效")
    owner_dir = DATASET_DIR / f"user-{user_id or 'guest'}"
    owner_dir.mkdir(parents=True, exist_ok=True)
    return owner_dir / f"{dataset_id}.json"


def _load_dataset(dataset_id: str, user_id: int = 0) -> dict[str, Any]:
    path = _dataset_path(dataset_id, user_id)
    if not path.is_file():
        raise KeyError("数据集不存在")
    return json.loads(path.read_text(encoding="utf-8"))


def _save_dataset(
    filename: str,
    headers: list[str],
    rows: list[dict[str, Any]],
    source_type: str,
    user_id: int = 0,
) -> dict[str, Any]:
    dataset_id = uuid.uuid4().hex[:24]
    dataset = {
        "id": dataset_id,
        "filename": filename,
        "source_type": source_type,
        "columns": _infer_columns(headers, rows),
        "rows": rows,
        "corrections": [],
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    _dataset_path(dataset_id, user_id).write_text(
        json.dumps(dataset, ensure_ascii=False),
        encoding="utf-8",
    )
    return _public_dataset(dataset, user_id)


def _public_dataset(dataset: dict[str, Any], user_id: int = 0) -> dict[str, Any]:
    dataset_id = str(dataset.get("id", ""))
    return {
        "ok": True,
        "dataset_id": dataset_id,
        "filename": dataset.get("filename", "dataset"),
        "source_type": dataset.get("source_type", "file"),
        "columns": dataset.get("columns", []),
        "rows": dataset.get("rows", []),
        "row_count": len(dataset.get("rows", [])),
        "corrections": dataset.get("corrections", []),
        "saved_to": str(_dataset_path(dataset_id, user_id)),
    }


def _group_rows(
    rows: list[dict[str, Any]],
    x_name: str,
    y_name: str,
    aggregation: str,
) -> list[dict[str, Any]]:
    buckets: dict[str, list[float]] = {}
    for row in rows:
        x_value = row.get(x_name)
        y_value = row.get(y_name)
        if x_value in (None, "") or not isinstance(y_value, (int, float)):
            continue
        key = str(x_value)
        buckets.setdefault(key, []).append(float(y_value))
    result = []
    for key, values in buckets.items():
        if aggregation == "avg":
            value = sum(values) / len(values)
        elif aggregation == "count":
            value = len(values)
        else:
            value = sum(values)
        result.append({"label": key, "value": round(value, 4), "count": len(values)})
    result.sort(key=lambda item: item["value"], reverse=True)
    if len(result) > 30:
        result = result[:30]
    return result


def _pearson(pairs: list[tuple[float, float]]) -> float | None:
    if len(pairs) < 3:
        return None
    mean_x = sum(item[0] for item in pairs) / len(pairs)
    mean_y = sum(item[1] for item in pairs) / len(pairs)
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in pairs)
    denominator_x = math.sqrt(sum((x - mean_x) ** 2 for x, _ in pairs))
    denominator_y = math.sqrt(sum((y - mean_y) ** 2 for _, y in pairs))
    denominator = denominator_x * denominator_y
    if denominator <= 1e-12:
        return None
    return max(-1.0, min(1.0, numerator / denominator))


def _quantile(values: list[float], position: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = (len(ordered) - 1) * position
    lower = math.floor(index)
    upper = math.ceil(index)
    fraction = index - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _correlation_visualization(
    rows: list[dict[str, Any]],
    numeric_fields: list[str],
) -> dict[str, Any]:
    labels = numeric_fields[:8]
    matrix: list[list[float | None]] = []
    pair_counts: list[list[int]] = []
    for left in labels:
        row_values = []
        row_counts = []
        for right in labels:
            pairs = []
            for row in rows:
                x_value = row.get(left)
                y_value = row.get(right)
                if isinstance(x_value, (int, float)) and isinstance(y_value, (int, float)):
                    pairs.append((float(x_value), float(y_value)))
            correlation = _pearson(pairs)
            row_values.append(1.0 if left == right else (round(correlation, 4) if correlation is not None else None))
            row_counts.append(len(pairs))
        matrix.append(row_values)
        pair_counts.append(row_counts)
    return {
        "type": "heatmap",
        "labels": labels,
        "matrix": matrix,
        "pair_counts": pair_counts,
        "method": "Pearson correlation",
    }


def _scatter_visualization(
    rows: list[dict[str, Any]],
    x_name: str,
    y_name: str,
) -> dict[str, Any]:
    points = []
    pairs = []
    for row_index, row in enumerate(rows):
        x_value = row.get(x_name)
        y_value = row.get(y_name)
        if not isinstance(x_value, (int, float)) or not isinstance(y_value, (int, float)):
            continue
        pair = (float(x_value), float(y_value))
        pairs.append(pair)
        points.append({"x": pair[0], "y": pair[1], "row": row_index + 2})
        if len(points) >= 2_000:
            break
    correlation = _pearson(pairs)
    slope = None
    intercept = None
    if len(pairs) >= 3:
        mean_x = sum(x for x, _ in pairs) / len(pairs)
        mean_y = sum(y for _, y in pairs) / len(pairs)
        denominator = sum((x - mean_x) ** 2 for x, _ in pairs)
        if denominator > 1e-12:
            slope = sum((x - mean_x) * (y - mean_y) for x, y in pairs) / denominator
            intercept = mean_y - slope * mean_x
    return {
        "type": "scatter",
        "x": x_name,
        "y": y_name,
        "points": points,
        "correlation": round(correlation, 4) if correlation is not None else None,
        "trend": (
            {"slope": round(slope, 6), "intercept": round(intercept, 6)}
            if slope is not None and intercept is not None
            else None
        ),
        "method": "Pearson correlation with linear trend",
    }


def _box_visualization(
    rows: list[dict[str, Any]],
    group_name: str,
    metric_name: str,
) -> dict[str, Any]:
    buckets: dict[str, list[float]] = {}
    for row in rows:
        label = row.get(group_name)
        value = row.get(metric_name)
        if label in (None, "") or not isinstance(value, (int, float)):
            continue
        buckets.setdefault(str(label), []).append(float(value))
    groups = []
    for label, values in sorted(buckets.items(), key=lambda item: item[0]):
        q1 = _quantile(values, 0.25)
        median = _quantile(values, 0.5)
        q3 = _quantile(values, 0.75)
        iqr = q3 - q1
        lower_fence = q1 - iqr * 1.5 if iqr > 0 else min(values)
        upper_fence = q3 + iqr * 1.5 if iqr > 0 else max(values)
        inliers = [value for value in values if lower_fence <= value <= upper_fence]
        groups.append(
            {
                "label": label,
                "count": len(values),
                "min": round(min(inliers or values), 4),
                "q1": round(q1, 4),
                "median": round(median, 4),
                "q3": round(q3, 4),
                "max": round(max(inliers or values), 4),
                "outliers": [
                    round(value, 4)
                    for value in values
                    if value < lower_fence or value > upper_fence
                ][:50],
            }
        )
    groups.sort(key=lambda item: item["median"], reverse=True)
    return {
        "type": "box",
        "dimension": group_name,
        "metric": metric_name,
        "groups": groups[:12],
        "method": "Tukey box plot · IQR 1.5×",
    }


def _build_visualization(
    spec: dict[str, Any],
    rows: list[dict[str, Any]],
    columns: list[dict[str, Any]],
) -> dict[str, Any] | None:
    chart_type = spec["type"]
    numeric = [item["name"] for item in columns if item["type"] == "number"]
    if chart_type == "heatmap":
        return _correlation_visualization(rows, spec.get("fields") or numeric)
    if chart_type == "scatter":
        return _scatter_visualization(rows, spec["x"], spec["y"])
    if chart_type == "box":
        return _box_visualization(rows, spec["x"], spec["y"])
    return None


def _choose_fields(
    question: str,
    columns: list[dict[str, Any]],
) -> tuple[dict[str, Any], str, str]:
    numeric = [item["name"] for item in columns if item["type"] == "number"]
    dimensions = [item["name"] for item in columns if item["type"] != "number"]
    temporal = [item["name"] for item in columns if item["type"] == "date"]
    heatmap_requested = bool(
        re.search(
            r"热力|heatmap|相关矩阵|correlation matrix|字段之间的相关|相关性",
            question,
            re.I,
        )
    )
    scatter_requested = bool(re.search(r"散点|scatter|关系|association|relationship", question, re.I))
    box_requested = bool(
        re.search(r"箱线|分布|实验组|组间差异|box|distribution|variance", question, re.I)
    )
    selected_y = next(
        (name for name in numeric if name.lower() in question.lower()),
        numeric[0] if numeric else "",
    )
    selected_x = next(
        (name for name in dimensions if name.lower() in question.lower()),
        temporal[0] if temporal else (dimensions[0] if dimensions else ""),
    )
    aggregation = "avg" if re.search(r"平均|均值|average|mean", question, re.I) else "sum"
    chart_type = "line" if re.search(r"趋势|变化|走势|trend|over time", question, re.I) and selected_x in temporal else "bar"
    if re.search(r"占比|比例|share|percentage", question, re.I):
        chart_type = "doughnut"
    if heatmap_requested:
        chart_type = "heatmap"
        selected_x = numeric[1] if len(numeric) > 1 else ""
        selected_y = numeric[0] if numeric else ""
    elif scatter_requested:
        chart_type = "scatter"
        selected_x = numeric[1] if len(numeric) > 1 else (numeric[0] if numeric else "")
        selected_y = numeric[0] if numeric else ""
    elif box_requested:
        chart_type = "box"
    return (
        {
            "type": chart_type,
            "x": selected_x,
            "y": selected_y,
            "aggregation": aggregation,
            "title": question[:80],
            "fields": numeric[:8],
        },
        selected_x,
        selected_y,
    )


def _local_insights(
    question: str,
    rows: list[dict[str, Any]],
    columns: list[dict[str, Any]],
    points: list[dict[str, Any]],
    lang: str,
    visualization: dict[str, Any] | None = None,
) -> dict[str, Any]:
    missing = sum(item["missing"] for item in columns)
    if visualization:
        chart_type = visualization.get("type")
        if chart_type == "heatmap":
            labels = visualization.get("labels", [])
            matrix = visualization.get("matrix", [])
            candidates = [
                (abs(matrix[row][column]), row, column, matrix[row][column])
                for row in range(len(labels))
                for column in range(row + 1, len(labels))
                if row < len(matrix)
                and column < len(matrix[row])
                and isinstance(matrix[row][column], (int, float))
            ]
            insights = []
            if candidates:
                _, row, column, value = max(candidates)
                direction = "正相关" if value > 0 else "负相关"
                insights.append(
                    f"相关性最强的字段组合是 {labels[row]} 与 {labels[column]}，Pearson r = {value}（{direction}）。"
                    if lang == "zh"
                    else f"Strongest association: {labels[row]} and {labels[column]}, Pearson r = {value}."
                )
            insights.append(
                "热力图使用成对完整记录计算 Pearson 相关系数；空单元格表示样本不足或方差为零。"
                if lang == "zh"
                else "The heatmap uses pairwise complete records; empty cells indicate insufficient data or zero variance."
            )
            if missing:
                insights.append(
                    f"数据中有 {missing} 个缺失值，相关性只基于成对有效记录。"
                    if lang == "zh"
                    else f"{missing} missing values remain; correlations use pairwise complete records."
                )
            summary = (
                f"已计算 {len(labels)} 个数值字段的相关矩阵。"
                if lang == "zh"
                else f"Computed a correlation matrix across {len(labels)} numeric fields."
            )
            return {"summary": summary, "insights": insights, "source_rows": len(rows)}
        if chart_type == "scatter":
            correlation = visualization.get("correlation")
            count = len(visualization.get("points", []))
            insights = [
                (
                    f"散点图包含 {count} 个有效观测，Pearson r = {correlation}。"
                    if lang == "zh"
                    else f"The scatter plot contains {count} valid observations, Pearson r = {correlation}."
                ),
                (
                    "趋势线只描述线性关系，不能单独证明因果关系。"
                    if lang == "zh"
                    else "The trend line describes a linear association and does not establish causality."
                ),
            ]
            return {
                "summary": (
                    f"检查了 {visualization.get('x')} 与 {visualization.get('y')} 的关系。"
                    if lang == "zh"
                    else f"Examined the relationship between {visualization.get('x')} and {visualization.get('y')}."
                ),
                "insights": insights,
                "source_rows": len(rows),
            }
        if chart_type == "box":
            groups = visualization.get("groups", [])
            insights = []
            if groups:
                widest = max(groups, key=lambda item: item["q3"] - item["q1"])
                highest = max(groups, key=lambda item: item["median"])
                insights = [
                    (
                        f"“{widest['label']}”组内离散程度最大，IQR = {round(widest['q3'] - widest['q1'], 4)}。"
                        if lang == "zh"
                        else f"{widest['label']} has the widest within-group spread (IQR {round(widest['q3'] - widest['q1'], 4)})."
                    ),
                    (
                        f"“{highest['label']}”组中位数最高，为 {highest['median']}。"
                        if lang == "zh"
                        else f"{highest['label']} has the highest median at {highest['median']}."
                    ),
                ]
            return {
                "summary": (
                    f"按 {visualization.get('dimension')} 分组比较 {visualization.get('metric')} 的分布。"
                    if lang == "zh"
                    else f"Compared the distribution of {visualization.get('metric')} across {visualization.get('dimension')}."
                ),
                "insights": insights,
                "source_rows": len(rows),
            }
    if not points:
        summary = (
            "当前字段不足以生成图表，请检查数值列和分类列。"
            if lang == "zh"
            else "The current fields are insufficient for a chart. Check numeric and dimension columns."
        )
        return {"summary": summary, "insights": [], "source_rows": len(rows)}
    top = points[0]
    bottom = sorted(points, key=lambda item: item["value"])[0]
    insights = [
        (
            f"最高值为 {top['label']}：{top['value']}，覆盖 {top['count']} 行。"
            if lang == "zh"
            else f"Highest: {top['label']} at {top['value']}, based on {top['count']} rows."
        ),
        (
            f"最低值为 {bottom['label']}：{bottom['value']}。"
            if lang == "zh"
            else f"Lowest: {bottom['label']} at {bottom['value']}."
        ),
    ]
    if missing:
        insights.append(
            f"数据中有 {missing} 个缺失值，结论需谨慎。"
            if lang == "zh"
            else f"The data contains {missing} missing values, so treat conclusions cautiously."
        )
    summary = (
        f"共分析 {len(rows)} 行，图表只呈现有值的记录。"
        if lang == "zh"
        else f"Analyzed {len(rows)} rows; the chart only includes records with values."
    )
    return {"summary": summary, "insights": insights, "source_rows": len(rows)}


def _suggest_data_correction(
    dataset: dict[str, Any],
    row_index: int,
    field: str,
    issue_type: str,
    lang: str,
) -> dict[str, Any] | None:
    if issue_type == "duplicate":
        return {
            "action": "delete",
            "value": None,
            "method": "重复行剔除",
            "explanation": (
                "该行与更早的记录完全一致，建议保留首次出现的记录。"
                if lang == "zh"
                else "This row exactly matches an earlier record; keep its first occurrence."
            ),
        }

    column = next(
        (item for item in dataset.get("columns", []) if item.get("name") == field),
        None,
    )
    if not column:
        return None
    values = [
        row.get(field)
        for index, row in enumerate(dataset.get("rows", []))
        if index != row_index and row.get(field) not in (None, "")
    ]
    if column.get("type") == "number":
        numeric = [
            float(value)
            for value in values
            if isinstance(value, (int, float)) and not isinstance(value, bool)
        ]
        if not numeric:
            return None
        replacement = median(numeric)
        return {
            "action": "replace",
            "value": int(replacement) if float(replacement).is_integer() else round(replacement, 6),
            "method": "中位数替代" if lang == "zh" else "Median replacement",
            "explanation": (
                "使用同字段其他有效记录的中位数，降低极端值对整体分布的影响。"
                if lang == "zh"
                else "Use the median of other valid values to reduce distortion from extreme values."
            ),
        }

    counts = Counter(str(value).strip() for value in values)
    if not counts:
        return None
    replacement, _ = counts.most_common(1)[0]
    return {
        "action": "replace",
        "value": replacement,
        "method": "众数补充" if lang == "zh" else "Mode fill",
        "explanation": (
            "使用同字段出现频率最高的有效值补齐。"
            if lang == "zh"
            else "Fill with the most frequent valid value in the same field."
        ),
    }


@router.post("/evidence/start")
def evidence_start(payload: dict[str, Any] = Body(...)):
    lang = _lang(str(payload.get("lang", "zh")))
    profile = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
    try:
        count = int(payload.get("count", 1))
    except (TypeError, ValueError):
        count = 1
    exclude = payload.get("exclude", "")
    if not isinstance(exclude, (str, list)):
        exclude = ""
    cases = choose_cases(
        str(profile.get("profession", "")),
        str(profile.get("industry", "")),
        lang,
        exclude,
        max(1, min(count, 3)),
    )
    return {"ok": True, "case": cases[0], "cases": cases}


@router.post("/evidence/check")
def evidence_check(payload: dict[str, Any] = Body(...)):
    try:
        result = check_case(
            str(payload.get("case_id", "")),
            str(payload.get("card_id", "")),
            _lang(str(payload.get("lang", "zh"))),
        )
    except KeyError:
        return {"code": -1, "error": "案件不存在"}
    return result


@router.post("/data/upload")
def upload_dataset(request: Request, payload: dict[str, Any] = Body(...)):
    owner_id = _owner_id(request)
    filename = str(payload.get("filename", "dataset.csv"))
    suffix = Path(filename).suffix.lower()
    if suffix not in {".csv", ".xlsx"}:
        return {"code": -1, "error": "仅支持 CSV 或 XLSX 文件"}
    encoded = str(payload.get("content_base64", ""))
    try:
        raw = base64.b64decode(encoded, validate=True)
    except Exception:
        return {"code": -1, "error": "文件内容无效"}
    if len(raw) > MAX_FILE_BYTES:
        return {"code": -1, "error": "文件不能超过 8 MB"}
    try:
        headers, rows = _parse_csv(raw) if suffix == ".csv" else _parse_xlsx(raw)
    except Exception as exc:
        return {"code": -1, "error": f"无法读取文件：{exc}"}
    if not headers or not rows:
        return {"code": -1, "error": "文件中没有可分析的数据"}
    return _save_dataset(_safe_filename(filename) + suffix, headers, rows, "file", owner_id)


@router.post("/data/paste")
def paste_dataset(request: Request, payload: dict[str, Any] = Body(...)):
    owner_id = _owner_id(request)
    text = str(payload.get("text", ""))
    if not text.strip():
        return {"code": -1, "error": "请粘贴表格数据"}
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        return {"code": -1, "error": "粘贴内容不能超过 8 MB"}
    try:
        headers, rows, delimiter = _parse_pasted_table(text)
    except Exception as exc:
        return {"code": -1, "error": f"无法识别表格：{exc}"}
    if not headers or not rows:
        return {"code": -1, "error": "没有找到可分析的数据"}
    filename = f"粘贴表格_{datetime.now().strftime('%m%d_%H%M')}.csv"
    result = _save_dataset(filename, headers, rows, "paste", owner_id)
    result["delimiter"] = delimiter
    return result


@router.post("/data/correct")
def correct_dataset(request: Request, payload: dict[str, Any] = Body(...)):
    owner_id = _owner_id(request)
    try:
        dataset = _load_dataset(str(payload.get("dataset_id", "")), owner_id)
    except (ValueError, KeyError):
        return {"code": -1, "error": "Dataset not found or expired"}
    rows = dataset.get("rows", [])
    try:
        row_index = int(payload.get("row_index", -1))
    except (TypeError, ValueError):
        row_index = -1
    if row_index < 0 or row_index >= len(rows):
        return {"code": -1, "error": "Row number is out of range"}
    field = str(payload.get("field", ""))
    issue_type = str(payload.get("issue_type", ""))
    action = str(payload.get("action", "")).lower()
    lang = _lang(str(payload.get("lang", "zh")))
    if action not in {"replace", "fill", "delete", "ai"}:
        return {"code": -1, "error": "Unsupported correction action"}

    correction = None
    apply_action = action
    corrected_value = payload.get("value")
    if action == "ai":
        correction = _suggest_data_correction(dataset, row_index, field, issue_type, lang)
        if not correction:
            return {"code": -1, "error": "Not enough valid data to suggest a correction"}
        apply_action = str(correction["action"])
        corrected_value = correction.get("value")

    old_value = rows[row_index].get(field) if field else dict(rows[row_index])
    if apply_action == "delete":
        rows.pop(row_index)
        corrected_value = None
    else:
        column = next(
            (item for item in dataset.get("columns", []) if item.get("name") == field),
            None,
        )
        if not column:
            return {"code": -1, "error": "Correction field not found"}
        if column.get("type") == "number":
            normalized = _coerce_number(corrected_value)
            if normalized is None:
                return {"code": -1, "error": "This field requires a numeric value"}
        else:
            normalized = str(corrected_value if corrected_value is not None else "").strip()
        rows[row_index][field] = normalized
        corrected_value = normalized

    headers = [item["name"] for item in dataset.get("columns", [])]
    dataset["columns"] = _infer_columns(headers, rows)
    dataset.setdefault("corrections", []).append(
        {
            "row": row_index + 2,
            "field": field or "*",
            "issue_type": issue_type,
            "action": apply_action,
            "old_value": old_value,
            "new_value": corrected_value,
            "method": (correction or {}).get("method", "manual" if apply_action != "delete" else "delete"),
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
    )
    _dataset_path(str(dataset["id"]), owner_id).write_text(
        json.dumps(dataset, ensure_ascii=False),
        encoding="utf-8",
    )
    return {
        "ok": True,
        "dataset": _public_dataset(dataset, owner_id),
        "correction": correction,
    }


@router.post("/data/analyze")
def analyze_dataset(request: Request, payload: dict[str, Any] = Body(...)):
    owner_id = _owner_id(request)
    try:
        dataset = _load_dataset(str(payload.get("dataset_id", "")), owner_id)
    except (ValueError, KeyError):
        return {"code": -1, "error": "数据集不存在或已失效"}
    question = str(payload.get("question", "")).strip()
    if not question:
        return {"code": -1, "error": "请输入分析问题"}
    lang = _lang(str(payload.get("lang", "zh")))
    columns = dataset["columns"]
    rows = dataset["rows"]
    spec, x_name, y_name = _choose_fields(question, columns)
    numeric_fields = [item["name"] for item in columns if item["type"] == "number"]
    if spec["type"] == "heatmap" and len(numeric_fields) < 2:
        return {"code": -1, "error": "热力图至少需要两个数值字段"}
    if spec["type"] == "scatter" and len(numeric_fields) < 2:
        return {"code": -1, "error": "散点图至少需要两个数值字段"}
    if spec["type"] != "heatmap" and (not x_name or not y_name):
        return {"code": -1, "error": "请至少提供一个分类字段和一个数值字段"}
    visualization = _build_visualization(spec, rows, columns)
    points = (
        []
        if visualization
        else _group_rows(rows, x_name, y_name, spec["aggregation"])
    )
    insights = _local_insights(question, rows, columns, points, lang, visualization)
    try:
        from platform_api import _call_llm, _extract_json

        prompt_visualization = None
        if visualization:
            prompt_visualization = {
                key: value
                for key, value in visualization.items()
                if key != "points"
            }
            if visualization.get("type") == "scatter":
                prompt_visualization["point_count"] = len(visualization.get("points", []))
        prompt = f"""
You are a grounded data analyst. Return strict JSON only.
Language: {"Chinese" if lang == "zh" else "English"}.
Question: {question}
Fields: {json.dumps(columns, ensure_ascii=False)}
Computed chart points: {json.dumps(points[:15], ensure_ascii=False)}
Computed advanced visualization: {json.dumps(prompt_visualization, ensure_ascii=False) if prompt_visualization else "none"}
Source row count: {len(rows)}
Rules:
- Use only the supplied computed values and field metadata.
- Do not invent totals, causes, benchmarks, or business background.
- Mention missing data when relevant.
Return:
{{"summary":"one sentence about what was computed","insights":["1-3 evidence-based observations"]}}
""".strip()
        data = _extract_json(_call_llm(prompt))
        insights = {
            "summary": str(data.get("summary") or insights["summary"]),
            "insights": [str(item) for item in data.get("insights", [])][:3]
            or insights["insights"],
            "source_rows": len(rows),
        }
        analysis_source = "ai"
    except Exception:
        analysis_source = "local"
    result = {
        "ok": True,
        "spec": spec,
        "points": points,
        "visualization": visualization,
        "columns": columns,
        "row_count": len(rows),
        "analysis_source": analysis_source,
        **insights,
    }
    analysis = data_memory.save_analysis(
        owner_id,
        dataset,
        question,
        result,
        payload.get("quality") if isinstance(payload.get("quality"), dict) else {},
    )
    if analysis:
        result["analysis"] = analysis
        result["analysis_id"] = analysis["id"]
        result["memory_id"] = analysis.get("memory_id", "")
        result["analysis_label"] = data_memory.analysis_label(analysis, lang)
    return result


@router.get("/data/analyses")
def list_data_analysis_history(
    request: Request,
    query: str = "",
    status: str = "active",
    limit: int = 100,
):
    owner_id = _owner_id(request)
    if not owner_id:
        return {"ok": True, "items": []}
    return {
        "ok": True,
        "items": data_memory.list_analyses(
            owner_id,
            limit=limit,
            query=query,
            status=status,
        ),
    }


@router.get("/data/analyses/{analysis_id}")
def get_data_analysis_record(request: Request, analysis_id: str):
    owner_id = _owner_id(request)
    if not owner_id:
        return {"code": -1, "error": "请先登录"}
    analysis = app_db.get_data_analysis(owner_id, analysis_id)
    if not analysis:
        return {"code": -1, "error": "分析记录不存在"}
    return {"ok": True, "analysis": analysis}


@router.patch("/data/analyses/{analysis_id}")
def update_data_analysis_record(
    request: Request,
    analysis_id: str,
    payload: dict[str, Any] = Body(...),
):
    owner_id = _owner_id(request)
    if not owner_id:
        return {"code": -1, "error": "请先登录"}
    analysis = app_db.update_data_analysis(
        owner_id,
        analysis_id,
        alias=str(payload.get("alias", "")),
        status=str(payload.get("status", "")),
        title=str(payload.get("title", "")),
        snapshot=payload.get("snapshot") if isinstance(payload.get("snapshot"), dict) else None,
    )
    if not analysis:
        return {"code": -1, "error": "分析记录不存在"}
    return {"ok": True, "analysis": analysis}


def _issue_rows(payload: dict[str, Any]) -> list[list[Any]]:
    issues = payload.get("issues")
    if not isinstance(issues, list):
        issues = payload.get("anomalies") if isinstance(payload.get("anomalies"), list) else []
    rows = []
    for item in issues:
        rows.append(
            [
                int(item.get("rowIndex", -1)) + 2,
                item.get("type", "outlier"),
                item.get("field", ""),
                item.get("value", ""),
                item.get("reason", ""),
                item.get("resolution", ""),
            ]
        )
    return rows


def _add_issue_sheets(workbook: Workbook, dataset: dict[str, Any], payload: dict[str, Any]) -> None:
    issue_sheet = workbook.create_sheet("Issues")
    issue_sheet.append(["Source row", "Issue", "Field", "Value", "Reason", "Resolution"])
    for row in _issue_rows(payload):
        issue_sheet.append(row)
    corrections = dataset.get("corrections", [])
    if corrections:
        correction_sheet = workbook.create_sheet("Corrections")
        correction_sheet.append(
            ["Source row", "Field", "Issue", "Action", "Old value", "New value", "Method", "Time"]
        )
        for item in corrections:
            correction_sheet.append(
                [
                    item.get("row", ""),
                    item.get("field", ""),
                    item.get("issue_type", ""),
                    item.get("action", ""),
                    json.dumps(item.get("old_value"), ensure_ascii=False),
                    json.dumps(item.get("new_value"), ensure_ascii=False),
                    item.get("method", ""),
                    item.get("created_at", ""),
                ]
            )


@router.post("/data/export/xlsx")
def export_dataset_xlsx(request: Request, payload: dict[str, Any] = Body(...)):
    owner_id = _owner_id(request)
    try:
        dataset = _load_dataset(str(payload.get("dataset_id", "")), owner_id)
    except (ValueError, KeyError):
        return Response("数据集不存在", status_code=404)
    headers = [item["name"] for item in dataset["columns"]]
    export_kind = str(payload.get("export_kind", "report"))
    workbook = Workbook()
    sheet = workbook.active
    if export_kind == "issues":
        sheet.title = "Issues"
        sheet.append(["Source row", "Issue", "Field", "Value", "Reason", "Resolution"])
        for row in _issue_rows(payload):
            sheet.append(row)
    else:
        sheet.title = "CorrectedData"
        sheet.append(headers)
        for row in dataset["rows"]:
            sheet.append([row.get(header) for header in headers])
    notes = workbook.create_sheet("Analysis")
    notes.append(["Question", str(payload.get("question", ""))])
    notes.append(["Summary", str(payload.get("summary", ""))])
    for insight in payload.get("insights", []) or []:
        notes.append(["Insight", str(insight)])
    quality = payload.get("quality") if isinstance(payload.get("quality"), dict) else {}
    if quality:
        quality_sheet = workbook.create_sheet("Quality")
        quality_sheet.append(["Metric", "Value"])
        for key in ("score", "missing", "duplicates", "typeConflicts", "method", "issues"):
            value = quality.get(key)
            if key == "issues" and isinstance(value, list):
                value = len(value)
            quality_sheet.append([key, value])
    if export_kind != "issues":
        _add_issue_sheets(workbook, dataset, payload)
    output = io.BytesIO()
    workbook.save(output)
    suffix = "issues" if export_kind == "issues" else "corrected"
    return Response(
        content=output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="cognitive_data_{suffix}.xlsx"'},
    )


@router.post("/data/export/csv")
def export_dataset_csv(request: Request, payload: dict[str, Any] = Body(...)):
    owner_id = _owner_id(request)
    try:
        dataset = _load_dataset(str(payload.get("dataset_id", "")), owner_id)
    except (ValueError, KeyError):
        return Response("鏁版嵁闆嗕笉瀛樺湪", status_code=404)
    export_kind = str(payload.get("export_kind", "corrected"))
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    if export_kind == "issues":
        writer.writerow(["Source row", "Issue", "Field", "Value", "Reason", "Resolution"])
        writer.writerows(_issue_rows(payload))
        suffix = "issues"
    else:
        headers = [item["name"] for item in dataset["columns"]]
        writer.writerow(headers)
        for row in dataset["rows"]:
            writer.writerow([row.get(header) for header in headers])
        suffix = "corrected"
    return Response(
        content=("\ufeff" + output.getvalue()).encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="cognitive_data_{suffix}.csv"'},
    )
