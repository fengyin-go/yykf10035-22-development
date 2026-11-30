"""航空气象情报协作台 后端服务入口。

启动：uvicorn app.main:app --host 127.0.0.1 --port 8000
健康检查：GET /api/health
"""
from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import ROUTERS
from app.store import store

app = FastAPI(title="航空气象情报协作台", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class PersistMiddleware(BaseHTTPMiddleware):
    """写请求成功返回后统一落盘，保证任何领域写操作都能跨重启恢复。

    领域服务内部已显式 save（原子写、幂等），这里是跨模块组合操作的兜底：
    GET/HEAD/OPTIONS 不落盘；非 2xx 响应视为业务失败也不落盘。
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        if request.method.upper() in {"POST", "PUT", "PATCH", "DELETE"} and response.status_code < 400:
            store.save()
        return response


app.add_middleware(PersistMiddleware)


@app.get("/api/health")
def health() -> dict[str, object]:
    """健康检查：确认服务已经监听、示例数据已经就绪。"""
    return {"ok": True, "app": settings.app_name, "modules": len(store.module_names())}


@app.get("/api/overview")
def overview() -> dict[str, object]:
    """运营概览：把各业务模块的待处理量汇总成看板卡片。"""
    return store.overview()


# 资源路由含 /api/{module}，必须放在 health / overview 之后注册，
# 否则固定路径会被动态路径抢先匹配。
# 跨模块路由也需优先注册以避免路由冲突
for module in ROUTERS:
    app.include_router(module.router)
