"""预警来源续办与回查接口。

这些固定路径必须在通用动态路由 ``/{module}`` 之前注册（见 app.routers.ROUTERS），
避免 ``warning-audit`` 等被当作模块名。接口覆盖任务要求的四类核对：
- 已发覆盖：全部预警（含已发布）的来源核验概览；
- 待补依据：未办结续办单与历史缺口队列；
- 旧公告回查：按原预警编号回查实际触发材料或当时留下的缺口；
- 这次来源：EW-456 同次研判两个来源的完整还原与续办闭环。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from app.schemas import ActionPayload, GapPayload, RestoreRainfallPayload, WithdrawSegmentPayload
from app.services import service_for
from app.services.rainfall_source_order import RainfallSourceOrderService
from app.services.site_inspect import SiteInspectService
from app.services.source_verify import audit_warning_by_ref, gap_queue

router = APIRouter(prefix="/api", tags=["预警来源续办"])

order_service: RainfallSourceOrderService = service_for("rainfall_source_order")  # type: ignore[assignment]
inspect_service: SiteInspectService = service_for("site_inspect")  # type: ignore[assignment]


def _not_found(message: str) -> HTTPException:
    return HTTPException(status_code=404, detail=message)


# ═══════════════════════════════════════════════════════════════
# 核验 / 回查（只读）
# ═══════════════════════════════════════════════════════════════

@router.get("/warning-audits")
def list_warning_audits() -> dict[str, Any]:
    """全部预警的来源核验概览：已发覆盖核对用。"""
    from app.store import store

    items = []
    for warning in store.rows("early_warning"):
        audit = audit_warning_by_ref(str(warning.get("id")))
        if audit is None:
            continue
        verdict = audit["audit"]
        items.append(
            {
                "id": warning.get("id"),
                "预警编号": warning.get("预警编号"),
                "隐患点": warning.get("隐患点"),
                "预警等级": warning.get("预警等级"),
                "status": warning.get("status"),
                "发布时间": warning.get("发布时间", ""),
                "publishable": verdict["publishable"],
                "blocker_count": len(verdict["blockers"]),
                "gap_count": len(verdict["gaps"]),
                "source_count": len(verdict["sources"]),
                "blockers": verdict["blockers"],
                "gaps": verdict["gaps"],
            }
        )
    return {"total": len(items), "items": items}


@router.get("/warning-audit/{warning_ref}")
def warning_audit(warning_ref: str) -> dict[str, Any]:
    """按预警编号（EW-456 / EW-25002）或数字 id 回查完整来源链与缺口。"""
    result = audit_warning_by_ref(warning_ref)
    if result is None:
        raise _not_found(f"预警 {warning_ref} 不存在")
    return result


@router.get("/announcements/{warning_code}")
def announcement_lookup(warning_code: str) -> dict[str, Any]:
    """旧公告回查：按原编号取回已发布公告及其实际触发材料 / 当时缺口。"""
    result = audit_warning_by_ref(warning_code)
    if result is None:
        raise _not_found(f"公告编号 {warning_code} 不存在")
    warning = result["warning"]
    audit = result["audit"]
    return {
        "公告编号": warning.get("预警编号"),
        "状态": warning.get("status"),
        "预警等级": warning.get("预警等级"),
        "隐患点": warning.get("隐患点"),
        "影响范围": warning.get("影响范围"),
        "发布范围": warning.get("发布范围"),
        "发布人": warning.get("发布人"),
        "发布时间": warning.get("发布时间"),
        "公告正文备注": warning.get("备注说明"),
        "实际触发材料": [
            {
                "来源类型": item.get("来源类型"),
                "来源编号": item.get("来源编号"),
                "解析到原行": item.get("resolved"),
                "可作为依据": item.get("usable"),
                "关键内容": _source_brief(item),
            }
            for item in audit["sources"]
        ],
        "当时缺口": warning.get("当时缺口") or [],
        "当前核验阻断": audit["blockers"],
        "缺口台账": audit["gaps"],
        "回查结论": _announcement_conclusion(warning, audit),
    }


@router.get("/source-gaps")
def source_gaps() -> dict[str, Any]:
    """待补依据队列：未办结雨量续办单 + 旧公告留档缺口。"""
    return gap_queue()


@router.get("/rainfall-source-orders")
def list_source_orders() -> dict[str, Any]:
    """续办单列表（附带关联预警的实时核验结论）。"""
    items = order_service.list_with_audit()
    return {"total": len(items), "items": items}


@router.get("/rainfall-source-orders/{order_id}/audit")
def source_order_audit(order_id: int) -> dict[str, Any]:
    result = order_service.order_audit(order_id)
    if result is None:
        raise _not_found(f"雨量来源续办单 {order_id} 不存在")
    return result


# ═══════════════════════════════════════════════════════════════
# 续办流程动作（专用端点；通用 /{module}/{id}/actions 同样可用）
# ═══════════════════════════════════════════════════════════════

@router.post("/rainfall-source-orders/{order_id}/accept")
def accept_source_order(order_id: int, payload: ActionPayload) -> dict[str, Any]:
    entry, message = order_service.run_action(order_id, "受理续办", payload.params)
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.post("/rainfall-source-orders/{order_id}/gap")
def record_source_gap(order_id: int, payload: GapPayload) -> dict[str, Any]:
    entry, message = order_service.record_gap(
        order_id, payload.gap or payload.reason or "", {"operator": payload.operator}
    )
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.post("/rainfall-source-orders/{order_id}/restore-rainfall")
def restore_order_rainfall(order_id: int, payload: RestoreRainfallPayload) -> dict[str, Any]:
    data = payload.model_dump(exclude_none=True)
    entry, message = order_service.restore_rainfall(order_id, data)
    if entry is None:
        return {"ok": False, "message": message, "entry": None}
    return {"ok": True, "message": message, **(entry if isinstance(entry, dict) else {})}


@router.post("/rainfall-source-orders/{order_id}/confirm")
def confirm_source_order(order_id: int, payload: ActionPayload) -> dict[str, Any]:
    entry, message = order_service.confirm_return(order_id, payload.params)
    return {"ok": entry is not None, "message": message, "entry": entry}


@router.post("/site-inspect/{inspect_id}/withdraw-segment")
def withdraw_inspect_segment(inspect_id: int, payload: WithdrawSegmentPayload) -> dict[str, Any]:
    segment_ref = payload.segment_id or payload.segment or ""
    entry, message = inspect_service.withdraw_segment(
        inspect_id, segment_ref, payload.reason or "", payload.operator or ""
    )
    return {"ok": entry is not None and "已撤回" in message, "message": message, "entry": entry}


def _source_brief(item: dict[str, Any]) -> dict[str, Any]:
    """把来源原行压缩成回查时可读的关键内容。"""
    record = item.get("record") or {}
    if item.get("来源类型") == "rainfall_record":
        return {
            "雨量记录编号": record.get("雨量记录编号"),
            "监测站点": record.get("监测站点"),
            "关联隐患点": record.get("关联隐患点"),
            "小时时段": record.get("小时时段"),
            "小时雨量": record.get("小时雨量"),
            "日累计雨量": record.get("日累计雨量"),
            "来源状态": record.get("来源状态"),
        }
    if item.get("来源类型") == "site_inspect":
        return {
            "检查记录编号": record.get("检查记录编号"),
            "检查隐患点": record.get("检查隐患点"),
            "检查结果": record.get("检查结果"),
            "核定路段": item.get("segments"),
        }
    return {key: record.get(key) for key in ("关联设备", "水平位移", "采集时间", "status") if key in record}


def _announcement_conclusion(warning: dict[str, Any], audit: dict[str, Any]) -> str:
    if warning.get("status") == "已发布":
        if audit["publishable"] and not warning.get("当时缺口"):
            return "该旧公告可按原编号回查到完整实际触发材料，来源链当前仍可解析。"
        parts = []
        if audit["sources"]:
            resolved = [s for s in audit["sources"] if s.get("resolved")]
            parts.append(f"实际触发材料 {len(resolved)}/{len(audit['sources'])} 条可回查")
        if warning.get("当时缺口"):
            parts.append("发布当时留有缺口：" + "；".join(warning["当时缺口"]))
        if audit["blockers"]:
            parts.append("当前核验仍有问题：" + "；".join(audit["blockers"]))
        return "；".join(parts) or "已按原编号回查。"
    return "预警尚未发布，以本次来源核验结论为准。"
