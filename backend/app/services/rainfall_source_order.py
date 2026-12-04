"""雨量来源续办单领域服务。

续办单是降雨记录与预警发布之间的正式补办凭证：
- 受理后按「原隐患点 + 原监测站点 + 原小时时段 + 原雨量编号」锁定补核目标；
- 原证未查到时登记缺口，保留原任务交值班处理，绝不拿邻站记录顶替；
- 用原号补回 RN-736 这类真实原雨量行后，补核通过并向预警回传正式确认材料；
- 预警 ``确认发布`` 会核验续办单是否已办结回传。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.rainfall_record import apply_restored_rainfall
from app.services.source_verify import (
    audit_warning_by_ref,
    evaluate_rainfall,
    find_warning_by_ref,
    norm,
    now_text,
    orders_for_warning,
    rain_amount,
)
from app.store import store

MODULE_ORDER = "rainfall_source_order"
MODULE_RAIN = "rainfall_record"
MODULE_WARNING = "early_warning"

# 通用动作别名 → 工作流语义。脚本/工作台用任意一个常见叫法都能驱动同一状态机。
ACCEPT_ACTIONS = {"受理续办", "受理", "受理原站续办"}
START_ACTIONS = {"开始补核", "补核", "发起补核"}
GAP_ACTIONS = {"登记缺口", "记录缺口", "缺口登记", "未查到登记缺口"}
CHECK_ACTIONS = {"补核通过", "补核完成", "继续办理", "核验通过"}
RETURN_ACTIONS = {"回传确认", "回传材料", "确认回传", "回传正式材料", "办结", "完成续办"}
HOLD_ACTIONS = {"退回值班", "保留待办", "保留原任务"}
RESTORE_ACTIONS = {"补回原雨量", "原号补回", "补回原号雨量"}


class RainfallSourceOrderService(BaseModuleService):
    MODULE = MODULE_ORDER
    ENTITY = "雨量来源续办单"
    OPERATION_TERM = "受理续办"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "续办单编号", "关联预警编号", "隐患点编号", "原监测站点",
        "原雨量记录编号", "原时段", "邻站补报编号", "状态", "回传状态",
        "经办人", "受理人", "受理时间", "核验结论", "缺口说明", "备注说明",
    ]
    REQUIRED_FIELDS = ["续办单编号", "关联预警编号", "原监测站点", "原雨量记录编号"]
    STATUS_ORDER = ["待受理", "已受理", "补核中", "待补依据", "已补核", "已办结"]
    ACTION_RULES = {
        "受理续办": "已受理",
        "受理": "已受理",
        "受理原站续办": "已受理",
        "开始补核": "补核中",
        "补核": "补核中",
        "登记缺口": "待补依据",
        "记录缺口": "待补依据",
        "缺口登记": "待补依据",
        "补核通过": "已补核",
        "继续办理": "已补核",
        "回传确认": "已办结",
        "办结": "已办结",
        "退回值班": "已受理",
        "保留待办": "已受理",
    }
    NEGATIVE_ACTIONS = []

    # ───────────────────────────────────────────────────────────────
    # 事务分派：跨模块动作自行管理 edit_modules，避免与基类单模块事务嵌套。
    # ───────────────────────────────────────────────────────────────
    def run_action(self, entry_id: int, action: str, params: dict[str, Any] | None = None):
        params = params or {}
        if action in RETURN_ACTIONS:
            return self.confirm_return(entry_id, params)
        if action in RESTORE_ACTIONS:
            return self.restore_rainfall(entry_id, params)
        if action in GAP_ACTIONS:
            return self.record_gap(entry_id, str(params.get("gap") or params.get("缺口") or ""), params)
        with store.edit(self.MODULE):
            return self._run_action(entry_id, action, params)

    def _append_log(self, order: dict[str, Any], text: str, operator: str = "") -> None:
        order.setdefault("办理记录", []).append(
            {"时间": now_text(), "事项": text, "操作人": operator or order.get("受理人") or "值班员"}
        )

    # ───────────────────────────────────────────────────────────────
    # 受理：补受理留痕（状态流转仍走基类规则）。
    # ───────────────────────────────────────────────────────────────
    def _run_action(self, entry_id: int, action: str, params: dict[str, Any] | None = None):
        result, message = super()._run_action(entry_id, action, params)
        if result is None:
            return result, message
        if action in ACCEPT_ACTIONS and not result.get("受理时间"):
            result["受理人"] = str(params.get("operator") or result.get("经办人") or "值班员")
            result["受理时间"] = now_text()
            result["回传状态"] = result.get("回传状态") or "未回传"
            self._append_log(result, f"受理原站续办：锁定 {result.get('原监测站点')} {result.get('原时段')} 原号 {result.get('原雨量记录编号')}")
        elif action in START_ACTIONS:
            self._append_log(result, "开始按原站原小时补核雨量原证")
        elif action in CHECK_ACTIONS:
            # 补核通过前必须确认真实原雨量行已按原号恢复且身份一致。
            warning = find_warning_by_ref(norm(result.get("关联预警编号")))
            verdict = self._rain_ready(result, warning)
            if verdict is None:
                result["status"] = "补核中"
                result["pending"] = True
                return None, (
                    f"补核未通过：{result.get('原雨量记录编号')} 真实原雨量行尚未按原号补回或身份不一致，"
                    "请先使用「原号补回」登记找回的雨量，或登记缺口保留原任务"
                )
            result["核验结论"] = (
                f"补核一致：{result.get('原监测站点')} {result.get('原时段')} "
                f"{result.get('原雨量记录编号')} 小时雨量 {verdict.get('rain_amount')}mm"
            )
            self._append_log(result, "补核通过：真实原雨量行可见，三重身份一致")
        elif action in HOLD_ACTIONS:
            self._append_log(result, "未查到雨量原证，保留原任务供值班继续处理")
        return result, message

    def _rain_ready(self, order: dict[str, Any], warning: dict[str, Any] | None) -> dict[str, Any] | None:
        """只核验雨量材料本身（不含续办单回传状态门槛），供补核/回传前检查。"""
        if warning is None:
            warning = {
                "预警编号": order.get("关联预警编号"),
                "隐患点": order.get("隐患点编号"),
            }
        ref = {
            "来源类型": "rainfall_record",
            "来源编号": order.get("原雨量记录编号"),
            "站点": order.get("原监测站点"),
            "时段": order.get("原时段"),
        }
        verdict = evaluate_rainfall(ref, warning, [order])
        if verdict["readable"] and verdict["identity_ok"]:
            return verdict
        return None

    # ───────────────────────────────────────────────────────────────
    # 登记缺口：没有雨量原证时写明缺口，任务保留给值班。
    # ───────────────────────────────────────────────────────────────
    def record_gap(self, order_id: int, gap: str, params: dict[str, Any] | None = None):
        params = params or {}
        with store.edit(self.MODULE):
            order = self.get_entry(order_id)
            if order is None:
                return None, f"续办单 {order_id} 不存在"
            gap_text = gap.strip() or norm(order.get("缺口说明")) or (
                f"未查到 {order.get('原监测站点')} {order.get('原时段')} 原号 "
                f"{order.get('原雨量记录编号')} 的雨量原证；缺口已写明，保留原任务供值班处理，"
                "不以邻站补报或现场材料替代雨量找回"
            )
            order["缺口说明"] = gap_text
            order["status"] = "待补依据"
            order["pending"] = True
            order["abnormal"] = True
            order["缺口登记时间"] = now_text()
            self._append_log(order, f"登记雨量缺口：{gap_text}")
            return order, f"已登记缺口并保留续办任务：{gap_text}"

    # ───────────────────────────────────────────────────────────────
    # 原号补回：在同一个跨模块事务里写回真实雨量行并推进续办单。
    # ───────────────────────────────────────────────────────────────
    def restore_rainfall(self, order_id: int, payload: dict[str, Any]):
        payload = payload or {}
        with store.edit_modules([MODULE_ORDER, MODULE_RAIN, MODULE_WARNING]) as bucket:
            order = next((row for row in bucket[MODULE_ORDER] if int(row.get("id", 0)) == int(order_id)), None)
            if order is None:
                return None, f"续办单 {order_id} 不存在"

            identity = {
                "code": norm(order.get("原雨量记录编号")),
                "point": norm(order.get("隐患点编号")),
                "station": norm(order.get("原监测站点")),
                "slot": norm(order.get("原时段")),
            }
            values = {k: v for k, v in payload.items() if not k.startswith("operator")}
            values.setdefault("雨量记录编号", identity["code"])
            # 前端可能只传雨量读数；身份字段以续办单锁定值为准并做冲突校验。
            values.setdefault("关联隐患点", identity["point"])
            values.setdefault("监测站点", identity["station"])
            values.setdefault("小时时段", identity["slot"])

            row, error = apply_restored_rainfall(
                bucket[MODULE_RAIN], values, expected_identity=identity
            )
            if error:
                return None, error

            amount = rain_amount(row.get("小时雨量"))
            order["status"] = "已补核"
            order["pending"] = False
            order["abnormal"] = False
            order["核验结论"] = (
                f"已用原号 {identity['code']} 补回{identity['station']} {identity['slot']} 真实原雨量行："
                f"小时雨量 {row.get('小时雨量')}、日累计 {row.get('日累计雨量') or '—'}；"
                "隐患点/站点/时段三重身份一致，未使用邻站 RN-738 替代"
            )
            order["回传状态"] = "待回传"
            order["补回时间"] = now_text()
            self._append_log(
                order,
                f"原号补回 {identity['code']}：{row.get('小时雨量')}（真实原雨量行已可见），等待回传预警",
                str(payload.get("operator") or order.get("受理人") or "值班员"),
            )

            warning = next(
                (w for w in bucket[MODULE_WARNING] if norm(w.get("预警编号")) == norm(order.get("关联预警编号"))),
                None,
            )
            if warning is not None:
                warning["雨量来源补核状态"] = "原号已补回，待续办单回传正式确认"
                warning.setdefault("办理记录", []).append(
                    {"时间": now_text(), "事项": f"续办单 {order.get('续办单编号')} 已原号补回 {identity['code']}"}
                )
            return {"order": order, "rainfall": row, "warning": warning}, (
                f"已按原号 {identity['code']} 补回{identity['station']}原小时雨量 {row.get('小时雨量')}，"
                "续办单进入「已补核」，可回传预警发布"
            )

    # ───────────────────────────────────────────────────────────────
    # 回传正式确认材料：办结续办单并给预警加盖正式确认戳记。
    # ───────────────────────────────────────────────────────────────
    def confirm_return(self, order_id: int, params: dict[str, Any] | None = None):
        params = params or {}
        with store.edit_modules([MODULE_ORDER, MODULE_WARNING]) as bucket:
            order = next((row for row in bucket[MODULE_ORDER] if int(row.get("id", 0)) == int(order_id)), None)
            if order is None:
                return None, f"续办单 {order_id} 不存在"
            warning = next(
                (w for w in bucket[MODULE_WARNING] if norm(w.get("预警编号")) == norm(order.get("关联预警编号"))),
                None,
            )
            ready = self._rain_ready(order, warning)
            if ready is None:
                return None, (
                    f"回传核验未通过：{order.get('原雨量记录编号')} 缺少可读的真实原雨量行或"
                    "隐患点/站点/时段身份不一致；没有雨量原证时应登记缺口，不能回传虚假确认"
                )

            operator = str(params.get("operator") or order.get("受理人") or "值班员")
            confirmed_at = now_text()
            order["status"] = "已办结"
            order["pending"] = False
            order["abnormal"] = False
            order["回传状态"] = "已回传确认"
            order["办结时间"] = confirmed_at
            order["经办人"] = operator
            order["核验结论"] = order.get("核验结论") or (
                f"补核一致：{order.get('原监测站点')} {order.get('原时段')} "
                f"{order.get('原雨量记录编号')} 小时雨量 {ready.get('rain_amount')}mm"
            )
            self._append_log(order, "向预警发布回传正式确认材料，续办单办结", operator)

            if warning is not None:
                warning["雨量来源确认材料"] = {
                    "续办单编号": order.get("续办单编号"),
                    "雨量记录编号": order.get("原雨量记录编号"),
                    "隐患点编号": order.get("隐患点编号"),
                    "监测站点": order.get("原监测站点"),
                    "原时段": order.get("原时段"),
                    "小时雨量": (ready.get("record") or {}).get("小时雨量"),
                    "rain_amount": ready.get("rain_amount"),
                    "确认人": operator,
                    "确认时间": confirmed_at,
                    "回传说明": "经雨量来源续办单按原站原小时补核，正式确认该雨量为本次预警实际触发来源",
                }
                warning["来源核验状态"] = "雨量来源已正式确认"
                warning.setdefault("办理记录", []).append(
                    {
                        "时间": confirmed_at,
                        "事项": f"收到续办单 {order.get('续办单编号')} 正式确认：{order.get('原雨量记录编号')} 原站原小时雨量",
                    }
                )
            return order, (
                f"续办单 {order.get('续办单编号')} 已办结，{order.get('原雨量记录编号')} 的正式确认材料"
                f"已回传预警 {order.get('关联预警编号')}；预警现在可通过发布核验"
            )

    # ───────────────────────────────────────────────────────────────
    # 只读：续办单与预警核验视图（供路由/前端聚合）。
    # ───────────────────────────────────────────────────────────────
    def order_audit(self, order_id: int) -> dict[str, Any] | None:
        order = self.get_entry(order_id)
        if order is None:
            return None
        warning = find_warning_by_ref(norm(order.get("关联预警编号")))
        audit = audit_warning_by_ref(norm(order.get("关联预警编号"))) if warning else None
        return {"order": order, "warning": warning, "audit": (audit or {}).get("audit") if audit else None}

    def list_with_audit(self) -> list[dict[str, Any]]:
        result = []
        for order in store.rows(self.MODULE):
            warning = find_warning_by_ref(norm(order.get("关联预警编号")))
            verdict = evaluate_warning(warning) if warning else None
            result.append(
                {
                    "order": order,
                    "warning_code": order.get("关联预警编号"),
                    "publishable": (verdict or {}).get("publishable") if verdict else False,
                    "blockers": (verdict or {}).get("blockers", []) if verdict else ["关联预警不存在"],
                }
            )
        return result
