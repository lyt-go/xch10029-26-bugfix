"""现场检查领域服务。

在通用状态流转之外，支持「路段核定明细」的逐段撤回：
一条现场检查记录可能核准多个路段（如靠河路段 A/B 段），
撤回其中一段时只把该段置为「已撤回」并留痕，其余已核段仍然有效。
预警发布核验按段读取当前状态——趁预警工作台未刷新用旧状态尝试发布，
服务端仍会按最新撤回结果阻断。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.source_verify import norm, now_text
from app.store import store


class SiteInspectService(BaseModuleService):
    MODULE = "site_inspect"
    ENTITY = "检查记录"
    OPERATION_TERM = "开始检查"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "检查记录编号", "检查隐患点", "关联巡查路线", "检查项目", "检查结果",
        "变形迹象", "裂缝描述", "检查人", "检查日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["检查隐患点", "检查项目", "检查结果"]
    STATUS_ORDER = ["待检查", "检查中", "情况稳定", "情况恶化", "需应急"]
    ACTION_RULES = {
        "开始检查": "检查中", "记录稳定": "情况稳定", "标记恶化": "情况恶化",
        "启动应急": "需应急",
    }
    # 路段撤回是证据状态变更，不改变检查记录本身的总体状态，单独处理。
    SEGMENT_WITHDRAW_ACTIONS = {"撤回核定", "撤回路段核定", "撤回路段"}
    NEGATIVE_ACTIONS = []

    @staticmethod
    def _find_segment(entry: dict[str, Any], ref: str) -> dict[str, Any] | None:
        target = norm(ref)
        if not target:
            return None
        for segment in entry.get("核定路段明细") or []:
            if not isinstance(segment, dict):
                continue
            candidates = [
                norm(segment.get("路段编号")),
                norm(segment.get("路段名称")),
                norm(segment.get("编号")),
                str(segment.get("id", "")),
            ]
            if target in candidates:
                return segment
            # 允许用路段名称的一部分匹配（如「K0+200至K0+900」）。
            name = norm(segment.get("路段名称"))
            if name and (target in name or name in target):
                return segment
        return None

    def _withdraw_segment(
        self, entry: dict[str, Any], params: dict[str, Any]
    ) -> tuple[dict[str, Any], str]:
        segment_ref = (
            params.get("segment_id")
            or params.get("segment")
            or params.get("路段")
            or params.get("路段编号")
            or params.get("remark")
            or ""
        )
        segment = self._find_segment(entry, segment_ref) if segment_ref else None
        if segment is None:
            available = [
                f"{s.get('路段编号', '')} {s.get('路段名称', '')}".strip()
                for s in (entry.get("核定路段明细") or [])
                if isinstance(s, dict)
            ]
            if not available:
                return entry, "该检查记录没有可逐段撤回的核定路段明细"
            return entry, (
                "未指定要撤回的路段，请通过 segment/segment_id 指定路段编号或名称；"
                f"当前核定路段：{'、'.join(available)}"
            )
        if norm(segment.get("状态")) == "已撤回":
            return entry, f"路段「{segment.get('路段名称')}」已经撤回，无需重复操作"

        reason = str(params.get("reason") or params.get("撤回原因") or "现场检查撤回该段核定")
        operator = str(params.get("operator") or entry.get("检查人") or "值班员")
        segment["状态"] = "已撤回"
        segment["撤回时间"] = now_text()
        segment["撤回原因"] = reason
        segment["撤回人"] = operator
        entry.setdefault("撤回记录", []).append(
            {
                "时间": now_text(),
                "路段编号": segment.get("路段编号"),
                "路段名称": segment.get("路段名称"),
                "撤回原因": reason,
                "撤回人": operator,
            }
        )
        entry["abnormal"] = True
        return entry, (
            f"已撤回 {entry.get('检查记录编号') or entry.get('id')} "
            f"路段「{segment.get('路段名称')}」的核定；其余已核路段仍可各自支持对应范围"
        )

    def withdraw_segment(self, entry_id: int, segment_ref: str, reason: str = "", operator: str = "") -> tuple[dict[str, Any] | None, str]:
        """供专用路由调用：在本模块写事务内撤回指定路段。"""
        params = {"segment": segment_ref, "reason": reason, "operator": operator}
        with store.edit(self.MODULE):
            entry = self.get_entry(entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            updated, message = self._withdraw_segment(entry, params)
            return updated, message

    def _run_action(
        self, entry_id: int, action: str, params: dict[str, Any] | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        if action in self.SEGMENT_WITHDRAW_ACTIONS:
            entry = self.get_entry(entry_id)
            if entry is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            updated, message = self._withdraw_segment(entry, params or {})
            # 找不到路段属于业务失败：返回 None 使接口 ok=false，且不改变任何状态。
            if "未指定" in message or "没有可逐段撤回" in message:
                return None, message
            return updated, message
        return super()._run_action(entry_id, action, params)
