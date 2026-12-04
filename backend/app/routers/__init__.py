"""业务路由汇总：固定的来源续办/回查路由必须在通用动态资源路由之前注册。"""
from __future__ import annotations

from app.routers import resource, warning_flow

ROUTERS = [warning_flow, resource]
