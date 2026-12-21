"""你錢給我（PayMeBack）API 進入點。

啟動：uvicorn app.main:app --reload
文件：http://127.0.0.1:8000/docs
"""

import logging
import time
import uuid
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse, RedirectResponse

from .auth import get_current_user
from .config import (
    APP_VERSION,
    LOGIN_LOCKOUT_SECONDS,
    LOGIN_MAX_ATTEMPTS,
    configure_logging,
    warn_if_insecure,
)
from .database import Database
from .errors import register_error_handlers
from .rate_limit import LoginRateLimiter
from .repository import SqlAlchemyRepository
from .routers import auth, expenses, groups, payments, settlements
from .services import SplitService
from .user_repository import UserRepository

DESCRIPTION = """
多人分帳與最少轉帳結算 Web Service（GGYY 組）

**建議測試流程**：`POST /auth/register` 註冊 → `POST /auth/login` 取得 token →
右上角 **Authorize** 貼上 token → 建立群組（帶 6 位成員）→ 新增支出 → 查看淨額 →
取得結算建議 → 記錄還款 → 再看淨額是否歸零。

- 除了 `/auth/register`、`/auth/login` 與 `/health`，其餘端點都需要 `Authorization: Bearer <token>`
- 金額一律為新台幣整數「元」
- 錯誤格式：`{"error": {"code": "...", "message": "..."}}`
- 資料存在資料庫（本機 SQLite、正式環境 PostgreSQL，用環境變數 `DATABASE_URL` 切換）
"""

access_log = logging.getLogger("paymeback.access")


def create_app(database_url: Optional[str] = None) -> FastAPI:
    """建立 App。

    database_url 沒給就讀環境變數 DATABASE_URL，再沒有就用本機 SQLite（paymeback.db）。
    測試時每個測試傳入自己的暫存資料庫，資料互不影響。
    """
    configure_logging()
    warn_if_insecure()

    # 建立 Database 時還不會連線；伺服器啟動時才建資料表，關閉時釋放連線
    database = Database(database_url)
    started_at = time.monotonic()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database.create_tables()
        yield
        database.close()

    app = FastAPI(
        title="你錢給我 PayMeBack API",
        version=APP_VERSION,
        description=DESCRIPTION,
        lifespan=lifespan,
    )
    app.state.database = database  # get_db() 從這裡拿 Session
    app.state.service = SplitService(SqlAlchemyRepository(database, create_tables=False))
    app.state.user_repo = UserRepository(database)
    app.state.login_limiter = LoginRateLimiter(LOGIN_MAX_ATTEMPTS, LOGIN_LOCKOUT_SECONDS)

    register_error_handlers(app)

    # 需要登入的資源（FR-01 ~ FR-09 的所有業務端點）
    protected = [Depends(get_current_user)]
    app.include_router(auth.router)  # /auth/* 本身不需要 token
    app.include_router(groups.router, dependencies=protected)
    app.include_router(expenses.router, dependencies=protected)
    app.include_router(payments.router, dependencies=protected)
    app.include_router(settlements.router, dependencies=protected)

    @app.middleware("http")
    async def log_requests(request, call_next):
        """每個請求記一行：method、路徑、狀態碼、耗時，並回傳 X-Request-ID 方便追錯。"""
        request_id = uuid.uuid4().hex[:8]
        request.state.request_id = request_id
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            elapsed = (time.perf_counter() - started) * 1000
            access_log.exception(
                "%s %s %s -> 500 %.1fms", request_id, request.method, request.url.path, elapsed
            )
            raise
        elapsed = (time.perf_counter() - started) * 1000
        level = logging.WARNING if response.status_code >= 500 else logging.INFO
        access_log.log(
            level,
            "%s %s %s -> %s %.1fms",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            elapsed,
        )
        response.headers["X-Request-ID"] = request_id
        return response

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse(url="/docs")

    @app.get("/health", tags=["系統 System"], summary="健康檢查（含資料庫狀態）")
    def health():
        """部署與 CI 的健檢端點，不需要登入。

        資料庫以 `SELECT 1` 實際探測，連不上回 503，讓 Render / GitHub Actions
        能直接依狀態碼判斷服務是否健康。
        """
        probe_started = time.perf_counter()
        connected = database.ping()
        latency_ms = round((time.perf_counter() - probe_started) * 1000, 1)

        body = {
            "status": "ok" if connected else "error",
            "version": APP_VERSION,
            "uptimeSeconds": round(time.monotonic() - started_at, 1),
            "database": {
                "type": database.dialect,
                "connected": connected,
                "latencyMs": latency_ms,
            },
        }
        if not connected:
            access_log.error("健康檢查失敗：資料庫（%s）連不上", database.dialect)
        return JSONResponse(status_code=200 if connected else 503, content=body)

    return app


app = create_app()
