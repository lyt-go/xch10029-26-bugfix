"""预警发布领域服务：字段、状态和动作来自业务配置。

关键修复：``确认发布`` 不再无条件把状态改成「已发布」。发布前必须由服务端
按真实触发材料做来源核验（预警 → 来源编号 → 原雨量行/现场检查段），
雨量原证缺失、续办单未回传、现场核定路段被撤回等情况一律阻断，
前端工作台即使持有未刷新的旧状态也无法绕过。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.source_verify import evaluate_warning, norm, now_text


class EarlyWarningService(BaseModuleService):
    MODULE = "early_warning"
    ENTITY = "预警信息"
    OPERATION_TERM = "分析研判"
    ACTION_HOLD = None
    # 触发来源字段纳入登记契约：登记预警时保留来源类型、数字指针与稳定业务编号，
    # 避免「触发雨量来源在登记后丢失」。
    LIST_FIELDS = [
        "预警编号", "隐患点", "预警等级", "触发来源", "触发数据ID", "触发来源编号",
        "影响范围", "发布范围", "发布人", "发布时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["预警编号", "隐患点", "预警等级"]
    STATUS_ORDER = ["待研判", "已研判", "已发布", "已解除"]
    ACTION_RULES = {"分析研判": "已研判", "确认发布": "已发布", "解除预警": "已解除", "升级预警": "待研判"}
    NEGATIVE_ACTIONS = []

    def _run_action(
        self, entry_id: int, action: str, params: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        params = params or {}
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        if action == "确认发布" and entry.get("status") != "已发布":
            verdict = evaluate_warning(entry, params)
            if not verdict["publishable"]:
                # 返回 None 让路由层生成 ok=false；entry 状态保持「已研判」不变。
                detail = "；".join(verdict["blockers"])
                return None, f"发布核验未通过，已阻止「{entry.get('预警编号')}」发布：{detail}"

        was_abnormal = entry.get("abnormal")
        result, message = super()._run_action(entry_id, action, params)
        if result is not None and action == "确认发布":
            # 已发布是正式状态：不再计入待处理；预警本身的异常标记保留（如暴雨红色预警）。
            result["pending"] = False
            result["abnormal"] = bool(was_abnormal)
            result["发布时间"] = result.get("发布时间") or now_text()
            # 发布时按当前证据剔除已撤回路段，剔除决定留痕并回写预警范围，
            # 使详情页/回查与发布时的依据一致（其他材料只支持自己核过的部分）。
            excluded = [norm(x) for x in (result.get("排除路段") or []) if norm(x)]
            for segment in params.get("exclude_segments") or []:
                if norm(segment) and norm(segment) not in excluded:
                    excluded.append(norm(segment))
            if excluded:
                result["排除路段"] = excluded
                result.setdefault("办理记录", []).append(
                    {
                        "时间": now_text(),
                        "事项": f"发布核验时按当前证据剔除已撤回核定路段：{'、'.join(excluded)}",
                    }
                )
            verdict = evaluate_warning(result, params)
            result["发布核验"] = {
                "核验时间": now_text(),
                "结论": "通过",
                "来源数": len(verdict["sources"]),
                "剔除路段": excluded,
                "核验项": [
                    {
                        "来源类型": item.get("来源类型"),
                        "来源编号": item.get("来源编号"),
                        "是否解析到原行": item.get("resolved"),
                        "是否可用": item.get("usable"),
                    }
                    for item in verdict["sources"]
                ],
            }
            message = f"{self.ENTITY}已确认发布，触发材料核验通过（{len(verdict['sources'])} 个来源）"
        return result, message
