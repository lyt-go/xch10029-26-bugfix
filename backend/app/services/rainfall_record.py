"""降雨记录领域服务。

修复点：
- 字段契约补回 ``雨量记录编号``（稳定业务编号，如 RN-736）与
  ``关联隐患点``（实际触发的隐患点）以及 ``小时时段``，
  登记时这些关联不再被通用创建逻辑丢弃——这是「降雨记录工作台来源关联缺失」
  与「预警详情找不到雨量」的同一根因。
- 支持「用原号补回」：登记/补录时若 ``雨量记录编号`` 已存在
  （如 RN-736 原行读数无法读取），按原号更新真实原雨量行，
  不新增重复行、不改变预警持有的数字 id 指针；邻站编号（RN-738）
  永远不会匹配到 RN-736 的原关联。
"""
from __future__ import annotations

import re
from typing import Any

from app.services.base import BaseModuleService
from app.services.source_verify import norm, now_text, rain_amount
from app.store import store


def infer_rain_status(hourly_value: Any, current_status: str = "") -> str:
    """按小时雨量推断状态；保留调用方显式给出的合法状态。"""
    amount = rain_amount(hourly_value)
    if amount is None:
        return current_status or "已记录"
    if amount >= 70:
        return "特大暴雨"
    if amount >= 40:
        return "暴雨预警"
    return current_status or "正常降雨"


def apply_restored_rainfall(
    rows: list[dict[str, Any]],
    values: dict[str, Any],
    *,
    expected_identity: dict[str, str] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """按原号把找回的真实雨量写回原行（或在原行缺失时补建）。

    expected_identity 给出续办单锁定的 (编号, 隐患点, 站点, 时段)；
    若补回数据与之冲突则拒绝，确保邻站/其他时段记录不能顶替。
    """
    code = norm(values.get("雨量记录编号")) or norm(
        (expected_identity or {}).get("code")
    )
    if not code:
        return None, "缺少雨量记录编号，无法按原号补回"

    if expected_identity:
        if code != norm(expected_identity.get("code")):
            return None, (
                f"必须使用原号 {expected_identity.get('code')} 补回；"
                f"收到编号 {code}（如邻站补报 RN-738）不能替代原站 RN-736 的关联"
            )
        checks = [
            ("关联隐患点", "point", "隐患点"),
            ("监测站点", "station", "监测站点"),
            ("小时时段", "slot", "原小时时段"),
        ]
        for field, key, label in checks:
            provided = norm(values.get(field))
            required = norm(expected_identity.get(key))
            if provided and required and provided != required:
                return None, (
                    f"补回身份与续办单锁定的{label}不一致：要求「{required}」，"
                    f"收到「{provided}」；只能由实际触发的隐患点、站点和时段恢复所欠雨量"
                )
            # 表单缺省时用续办单锁定的原身份补齐，保证三重关联完整。
            if not provided and required:
                values[field] = expected_identity.get(key)

    existing = next((row for row in rows if norm(row.get("雨量记录编号")) == code), None)

    hourly = values.get("小时雨量")
    amount = rain_amount(hourly)
    if hourly not in (None, "") and amount is None:
        return None, f"「{hourly}」不是可读的小时雨量数值，无法作为正式原证补回"

    if existing is None:
        next_id = max((int(row.get("id", 0)) for row in rows), default=0) + 1
        entry: dict[str, Any] = {
            "id": next_id,
            "status": infer_rain_status(hourly),
            "pending": False,
            "abnormal": False,
        }
        for field in RainfallRecordService.LIST_FIELDS:
            entry[field] = values.get(field) or ("" if field != "雨量记录编号" else code)
        entry["雨量记录编号"] = code
        rows.append(entry)
        target = entry
    else:
        target = existing
        for field in RainfallRecordService.LIST_FIELDS:
            if field in values and str(values.get(field) if values.get(field) is not None else "").strip():
                target[field] = values.get(field)
        target["雨量记录编号"] = code
        target["status"] = values.get("status") or infer_rain_status(hourly, norm(target.get("status")))
        target["pending"] = False
        target["abnormal"] = False

    # 数值规范化：纯数字补 mm 单位，与台账既有写法一致。
    if amount is not None:
        raw = norm(hourly)
        if re.fullmatch(r"-?\d+(?:\.\d+)?", raw):
            target["小时雨量"] = f"{raw}mm"
    target["来源状态"] = "原证补回"
    target["核验状态"] = "已补核"
    target["补核时间"] = now_text()
    record_log = target.setdefault("补核记录", [])
    record_log.append(
        {
            "时间": now_text(),
            "动作": "按原号补回原站原小时雨量",
            "雨量记录编号": code,
            "小时雨量": target.get("小时雨量"),
            "说明": values.get("备注说明") or "原站找回 RN-736，经续办单补核一致",
        }
    )
    return target, ""


class RainfallRecordService(BaseModuleService):
    MODULE = "rainfall_record"
    ENTITY = "降雨数据"
    OPERATION_TERM = "录入数据"
    ACTION_HOLD = None
    # 稳定来源编号 + 隐患点关联 + 原小时时段必须留在字段契约里。
    LIST_FIELDS = [
        "雨量记录编号", "关联隐患点", "监测站点", "小时时段",
        "小时雨量", "日累计雨量", "降雨强度", "触发阈值",
        "记录人", "记录日期", "来源状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["监测站点", "小时雨量", "日累计雨量"]
    STATUS_ORDER = ["已记录", "数据缺失", "正常降雨", "暴雨预警", "特大暴雨"]
    ACTION_RULES = {"录入数据": "正常降雨", "暴雨警报": "暴雨预警", "特大警报": "特大暴雨", "解除警报": "已记录"}
    NEGATIVE_ACTIONS = []

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        code = norm(values.get("雨量记录编号"))
        rows = store.rows(self.MODULE)
        # 原号补回：同编号原行已存在（典型：RN-736 读数无法读取）时更新原行，
        # 而不是登记出第二条同号记录、让预警指针与真实行再次错位。
        if code and any(norm(row.get("雨量记录编号")) == code for row in rows):
            entry, error = apply_restored_rainfall(rows, dict(values))
            if error:
                return None, [error]
            return entry, []
        return super()._create_entry(values)
