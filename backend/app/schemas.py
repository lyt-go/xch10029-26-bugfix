"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    # 通用动作端点必须传 action；专用流程端点（accept/confirm 等）可不传。
    action: str = ""
    remark: str | None = None
    # 动作附带的结构化参数（如撤回路段的 segment_id、发布时剔除的路段等）。
    params: dict[str, Any] = Field(default_factory=dict)


class GapPayload(BaseModel):
    """登记雨量缺口：gap 为缺口书面说明，缺省时由续办单锁定身份生成。"""

    gap: str | None = None
    reason: str | None = None
    operator: str | None = None


class RestoreRainfallPayload(BaseModel):
    """用原号补回 RN-736 这类原站原小时雨量；身份字段须与续办单一致。"""

    雨量记录编号: str | None = None
    关联隐患点: str | None = None
    监测站点: str | None = None
    小时时段: str | None = None
    小时雨量: str | float | None = None
    日累计雨量: str | float | None = None
    降雨强度: str | None = None
    触发阈值: str | None = None
    记录人: str | None = None
    记录日期: str | None = None
    来源状态: str | None = None
    备注说明: str | None = None
    operator: str | None = None


class WithdrawSegmentPayload(BaseModel):
    """撤回现场检查中的某一段核定（按路段编号或名称定位）。"""

    segment: str | None = None
    segment_id: str | None = None
    reason: str | None = None
    operator: str | None = None
