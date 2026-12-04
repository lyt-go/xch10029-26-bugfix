"""预警触发来源核验与审计：恢复「预警 → 来源编号 → 真实材料行 → 隐患点/站点/时段」链路。

根因说明
--------
预警详情页找不到雨量、降雨记录工作台来源关联缺失，是同一个根因：
预警只保存了易失的数字 ``触发数据ID``，而降雨记录的登记字段契约里没有
稳定业务编号（``雨量记录编号``）与 ``关联隐患点``；来源一旦在登记/补录
过程中错位或被邻站记录顶替，按数字 id 就再也解析不到真实原雨量行。

本模块统一提供：
1. 按稳定业务编号（EW/RN/SI）优先、数字 id 兜底解析触发材料；
2. 用「实际触发的隐患点 + 监测站点 + 原小时时段」三重身份校验，
   邻站补报（如 RN-738）即使雨量更大、时段相近也不能替代原站 RN-736；
3. 汇总雨量来源续办单状态、书面缺口和现场路段撤回情况，
   供「确认发布」服务端强校验与预警详情/旧公告回查共用。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from app.store import store

# 雨量读数中表示「原证不可读/空缺」的写法，出现这些值一律视为没有真实雨量。
MISSING_RAIN_TOKENS = {"", "无法读取", "读取失败", "缺失", "无", "未知", "—", "-", "--", "待定", "null", "none"}


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def norm(value: Any) -> str:
    """规范化业务编号/名称：去空白、全角空格，便于稳定匹配。"""
    if value is None:
        return ""
    return str(value).strip().replace("　", "")


def rain_amount(value: Any) -> float | None:
    """从 ``52mm`` / ``52`` / ``无法读取`` 等写法中提取小时雨量数值；取不到返回 None。"""
    text = norm(value)
    if not text or text.lower() in MISSING_RAIN_TOKENS or text in MISSING_RAIN_TOKENS:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    return float(match.group()) if match else None


def slot_matches(record_slot: Any, expected_slot: str) -> bool:
    """时段匹配：支持 ``2026-12-03 15:00-16:00`` 完整时段或仅日期+起始小时的宽松写法。"""
    actual = norm(record_slot)
    expected = norm(expected_slot)
    if not expected:
        return True
    if actual == expected:
        return True
    # 提取两侧的日期与小时，比较「日期 + 起始小时」。
    def key(text: str) -> tuple[str, str]:
        date_match = re.search(r"(\d{4}[-/]\d{1,2}[-/]\d{1,2})", text)
        hour_match = re.search(r"(\d{1,2}):\d{2}", text)
        date = date_match.group(1).replace("/", "-") if date_match else ""
        hour = f"{int(hour_match.group(1)):02d}" if hour_match else ""
        return date, hour

    return key(actual) == key(expected) and key(expected)[1] != ""


def find_warning_by_ref(ref: str) -> dict[str, Any] | None:
    """按预警编号（EW-456）或数字 id 找预警。"""
    text = norm(ref)
    if not text:
        return None
    rows = store.rows("early_warning")
    for row in rows:
        if norm(row.get("预警编号")) == text:
            return row
    if text.isdigit():
        target_id = int(text)
        return next((row for row in rows if int(row.get("id", 0)) == target_id), None)
    return None


def find_rainfall_by_code(code: str) -> dict[str, Any] | None:
    code = norm(code)
    if not code:
        return None
    return next(
        (row for row in store.rows("rainfall_record") if norm(row.get("雨量记录编号")) == code),
        None,
    )


def find_site_inspect_by_code(code: str) -> dict[str, Any] | None:
    code = norm(code)
    if not code:
        return None
    return next(
        (row for row in store.rows("site_inspect") if norm(row.get("检查记录编号")) == code),
        None,
    )


def orders_for_warning(warning_code: str) -> list[dict[str, Any]]:
    code = norm(warning_code)
    return [
        order
        for order in store.rows("rainfall_source_order")
        if norm(order.get("关联预警编号")) == code
    ]


def source_refs(warning: dict[str, Any]) -> list[dict[str, Any]]:
    """取出一次研判收到的全部来源；旧数据只有单来源字段时合成一条。"""
    listing = warning.get("触发来源清单")
    if isinstance(listing, list):
        refs = [dict(item) for item in listing if isinstance(item, dict) and item]
        if refs:
            return refs
    source_type = norm(warning.get("触发来源"))
    code = norm(warning.get("触发来源编号"))
    # 工作台登记可能只留下稳定编号：按编号前缀还原来源类型，避免关联再次悬空。
    if not source_type and code:
        if code.startswith("RN"):
            source_type = "rainfall_record"
        elif code.startswith("SI"):
            source_type = "site_inspect"
        elif code.startswith(("MD", "DD")):
            source_type = "displacement_data"
    if source_type:
        return [
            {
                "来源类型": source_type,
                "来源ID": warning.get("触发数据ID"),
                "来源编号": code,
                "站点": warning.get("原监测站点") or "",
                "时段": warning.get("原时段") or "",
                "角色": "登记触发来源",
            }
        ]
    return []


def _order_for_rain(order_rows: list[dict[str, Any]], code: str) -> dict[str, Any] | None:
    code = norm(code)
    return next(
        (
            order
            for order in order_rows
            if norm(order.get("原雨量记录编号")) == code
            or (not code and norm(order.get("关联预警编号")))
        ),
        order_rows[0] if order_rows else None,
    )


def evaluate_rainfall(ref: dict[str, Any], warning: dict[str, Any], orders: list[dict[str, Any]]) -> dict[str, Any]:
    """核验一条雨量来源：真实行、可读数值、三重身份、续办单回传状态。"""
    code = norm(ref.get("来源编号"))
    record = find_rainfall_by_code(code) if code else None
    if record is None and ref.get("来源ID") not in (None, ""):
        try:
            record = store.find("rainfall_record", int(ref["来源ID"]))
        except (TypeError, ValueError):
            record = None

    order = _order_for_rain(orders, code)
    expected_point = norm(warning.get("隐患点"))
    expected_station = norm(ref.get("站点")) or norm(order.get("原监测站点")) if order else norm(ref.get("站点"))
    expected_slot = norm(ref.get("时段")) or norm(order.get("原时段")) if order else norm(ref.get("时段"))

    identity = {
        "隐患点": (not expected_point) or norm(record.get("关联隐患点")) == expected_point if record else False,
        "监测站点": (not expected_station) or norm(record.get("监测站点")) == expected_station if record else False,
        "原时段": slot_matches(record.get("小时时段") if record else None, expected_slot),
    }
    amount = rain_amount(record.get("小时雨量")) if record else None
    issues: list[str] = []

    if record is None:
        issues.append(
            f"雨量来源 {code or ref.get('来源ID')} 在降雨记录中找不到原行："
            "预警与雨量之间的来源关联在登记后丢失，需发起雨量来源续办单按原号补核"
        )
    else:
        actual_code = norm(record.get("雨量记录编号")) or f"id={record.get('id')}"
        if amount is None:
            issues.append(
                f"雨量 {code or actual_code} 原证无法读取（小时雨量为空或损坏），"
                f"缺口位置：{norm(record.get('监测站点')) or expected_station} "
                f"{norm(record.get('小时时段')) or expected_slot}；没有雨量原证时只能写明缺口，"
                "其他材料不能替代称雨量已找回"
            )
        if not identity["隐患点"]:
            issues.append(
                f"隐患点身份不一致：预警触发点为 {expected_point}，雨量行关联为 "
                f"{norm(record.get('关联隐患点')) or '（未关联）'}，不能用其他隐患点的记录恢复"
            )
        if not identity["监测站点"]:
            issues.append(
                f"站点身份不一致：原触发站点要求 {expected_station}，雨量行站点为 "
                f"{norm(record.get('监测站点')) or '（缺失）'}；邻站补报记录不能替原站关联"
            )
        if not identity["原时段"]:
            issues.append(
                f"时段身份不一致：原小时要求 {expected_slot}，雨量行时段为 "
                f"{norm(record.get('小时时段')) or '（缺失）'}，不能用其他时段记录恢复所欠雨量"
            )

    order_view = None
    order_confirmed = False
    if order is not None:
        order_confirmed = (
            norm(order.get("status")) == "已办结"
            and norm(order.get("回传状态")) == "已回传确认"
        )
        order_view = {
            "续办单编号": order.get("续办单编号"),
            "状态": order.get("status"),
            "回传状态": order.get("回传状态"),
            "核验结论": order.get("核验结论", ""),
            "缺口说明": order.get("缺口说明", ""),
        }
        if not order_confirmed:
            issues.append(
                f"雨量来源续办单 {order.get('续办单编号')} 当前状态为「{order.get('status')}」"
                f"（回传：{order.get('回传状态') or '未回传'}），"
                "尚未按原站原小时补核并向预警发布回传正式确认材料"
            )

    identity_ok = bool(record) and all(identity.values())
    readable = record is not None and amount is not None
    # 可作为发布依据：真实原行 + 读数可读 + 三重身份一致；
    # 若该来源挂了续办单，还必须已办结回传；没有续办单的完整原始材料本身即正式依据。
    usable = readable and identity_ok and (order is None or order_confirmed)
    return {
        "来源类型": "rainfall_record",
        "来源编号": code or (record or {}).get("雨量记录编号", ""),
        "resolved": record is not None,
        "record": record,
        "rain_amount": amount,
        "identity": identity,
        "identity_ok": identity_ok,
        "readable": readable,
        "order": order_view,
        "order_confirmed": order_confirmed,
        "issues": issues,
        "usable": usable,
    }


def _segment_relied(segment: dict[str, Any], relied_refs: list[str]) -> bool:
    sid = norm(segment.get("路段编号"))
    name = norm(segment.get("路段名称"))
    if not relied_refs:
        return True
    for ref in relied_refs:
        ref = norm(ref)
        if not ref:
            continue
        if ref == sid or ref == name or ref == str(segment.get("id", "")):
            return True
        if ref in name or name in ref:
            return True
    return False


def evaluate_site_inspect(
    ref: dict[str, Any], warning: dict[str, Any], params: dict[str, Any] | None = None
) -> dict[str, Any]:
    """核验现场检查来源：逐段核对核定状态，撤回的路段不再支持预警覆盖。"""
    params = params or {}
    code = norm(ref.get("来源编号"))
    record = find_site_inspect_by_code(code) if code else None
    if record is None and ref.get("来源ID") not in (None, ""):
        try:
            record = store.find("site_inspect", int(ref["来源ID"]))
        except (TypeError, ValueError):
            record = None

    relied_refs = [
        norm(x)
        for x in (ref.get("路段") or warning.get("覆盖路段") or [])
        if norm(x)
    ]
    excluded = {norm(x) for x in (warning.get("排除路段") or []) if norm(x)}
    excluded.update(norm(x) for x in (params.get("exclude_segments") or []) if norm(x))

    segments_view: list[dict[str, Any]] = []
    issues: list[str] = []
    if record is None:
        issues.append(
            f"现场检查来源 {code or ref.get('来源ID')} 找不到检查记录原行，"
            "无法确认任何路段核定"
        )
    else:
        for segment in record.get("核定路段明细") or []:
            if not isinstance(segment, dict):
                continue
            sid = norm(segment.get("路段编号"))
            name = norm(segment.get("路段名称"))
            withdrawn = norm(segment.get("状态")) == "已撤回"
            is_excluded = sid in excluded or name in excluded or any(
                ex and (ex in name or name in ex or ex == sid) for ex in excluded
            )
            relied = _segment_relied(segment, relied_refs)
            segments_view.append(
                {
                    "路段编号": sid,
                    "路段名称": name,
                    "核定结论": segment.get("核定结论", ""),
                    "状态": segment.get("状态", ""),
                    "核定人": segment.get("核定人", ""),
                    "核定时间": segment.get("核定时间", ""),
                    "撤回时间": segment.get("撤回时间", ""),
                    "撤回原因": segment.get("撤回原因", ""),
                    "预警依赖该段": relied,
                    "已从预警范围剔除": is_excluded,
                }
            )
            if withdrawn and relied and not is_excluded:
                issues.append(
                    f"现场检查 {code or record.get('检查记录编号')} 已撤回路段「{name}」的核定"
                    f"（撤回时间 {segment.get('撤回时间') or '未知'}）；"
                    "该段不能再作为发布依据，其他材料只能支持自己核过的其余路段，"
                    "请在预警覆盖范围中剔除该段后再发布"
                )

    return {
        "来源类型": "site_inspect",
        "来源编号": code or (record or {}).get("检查记录编号", ""),
        "resolved": record is not None,
        "record": record,
        "segments": segments_view,
        "issues": issues,
        "usable": record is not None and not issues,
    }


def evaluate_other_source(ref: dict[str, Any]) -> dict[str, Any]:
    """位移等普通来源：按数字 id 解析真实材料行。"""
    source_type = norm(ref.get("来源类型"))
    data_id = ref.get("来源ID")
    record = None
    try:
        if data_id not in (None, ""):
            record = store.find(source_type, int(data_id))
    except (TypeError, ValueError, KeyError):
        record = None
    issues = [] if record is not None else [f"{source_type} 来源 {data_id} 找不到触发材料原行"]
    return {
        "来源类型": source_type,
        "来源编号": norm(ref.get("来源编号")),
        "resolved": record is not None,
        "record": record,
        "issues": issues,
        "usable": record is not None,
    }


def evaluate_warning(warning: dict[str, Any], params: dict[str, Any] | None = None) -> dict[str, Any]:
    """对一条预警做完整来源核验，返回发布结论、阻断项与缺口。"""
    orders = orders_for_warning(warning.get("预警编号", ""))
    refs = source_refs(warning)
    sources: list[dict[str, Any]] = []
    blockers: list[str] = []
    if not refs:
        blockers.append(
            f"预警 {warning.get('预警编号') or warning.get('id')} 没有登记任何触发来源"
            "（触发来源/触发来源编号均为空），无法核验实际触发材料，不能发布"
        )
    for ref in refs:
        source_type = norm(ref.get("来源类型"))
        if source_type == "rainfall_record":
            verdict = evaluate_rainfall(ref, warning, orders)
        elif source_type == "site_inspect":
            verdict = evaluate_site_inspect(ref, warning, params)
        else:
            verdict = evaluate_other_source(ref)
        sources.append(verdict)
        blockers.extend(verdict.get("issues", []))

    gaps: list[dict[str, Any]] = []
    for order in orders:
        if norm(order.get("status")) != "已办结":
            gaps.append(
                {
                    "类型": "雨量来源续办",
                    "续办单编号": order.get("续办单编号"),
                    "状态": order.get("status"),
                    "缺口说明": order.get("缺口说明", ""),
                    "原雨量记录编号": order.get("原雨量记录编号"),
                    "原监测站点": order.get("原监测站点"),
                    "原时段": order.get("原时段"),
                }
            )
    for item in warning.get("当时缺口") or []:
        gaps.append({"类型": "公告当时缺口", "内容": str(item)})

    return {
        "warning_code": warning.get("预警编号"),
        "warning_status": warning.get("status"),
        "publishable": not blockers,
        "blockers": blockers,
        "gaps": gaps,
        "sources": sources,
        "orders": [
            {
                "id": order.get("id"),
                "续办单编号": order.get("续办单编号"),
                "状态": order.get("status"),
                "回传状态": order.get("回传状态"),
                "原雨量记录编号": order.get("原雨量记录编号"),
            }
            for order in orders
        ],
        "verified_at": now_text(),
    }


def audit_warning_by_ref(ref: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
    warning = find_warning_by_ref(ref)
    if warning is None:
        return None
    verdict = evaluate_warning(warning, params)
    return {"warning": warning, "audit": verdict}


def gap_queue() -> dict[str, Any]:
    """待补依据队列：未办结续办单 + 已发布公告留档缺口。"""
    items: list[dict[str, Any]] = []
    for order in store.rows("rainfall_source_order"):
        if norm(order.get("status")) == "已办结":
            continue
        warning = find_warning_by_ref(norm(order.get("关联预警编号"))) if order.get("关联预警编号") else None
        verdict = evaluate_warning(warning) if warning else None
        items.append(
            {
                "类型": "雨量来源续办",
                "id": order.get("id"),
                "续办单编号": order.get("续办单编号"),
                "关联预警编号": order.get("关联预警编号"),
                "隐患点编号": order.get("隐患点编号"),
                "原监测站点": order.get("原监测站点"),
                "原雨量记录编号": order.get("原雨量记录编号"),
                "原时段": order.get("原时段"),
                "邻站补报编号": order.get("邻站补报编号"),
                "状态": order.get("status"),
                "缺口说明": order.get("缺口说明"),
                "当前核验问题": (verdict or {}).get("blockers", []),
                "待值班处理": True,
            }
        )
    for warning in store.rows("early_warning"):
        for gap in warning.get("当时缺口") or []:
            items.append(
                {
                    "类型": "旧公告留档缺口",
                    "关联预警编号": warning.get("预警编号"),
                    "隐患点编号": warning.get("隐患点"),
                    "状态": warning.get("status"),
                    "缺口说明": str(gap),
                    "待值班处理": False,
                }
            )
    return {"total": len(items), "items": items}
