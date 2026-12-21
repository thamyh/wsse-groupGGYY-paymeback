"""你錢給我（PayMeBack）API 進入點。

啟動：uvicorn app.main:app --reload
文件：http://127.0.0.1:8000/docs
"""

from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import JSONResponse, RedirectResponse

from .database import Database
from .errors import register_error_handlers
from .repository import SqlAlchemyRepository
from .user_repository import UserRepository
from .routers import expenses, groups, payments, settlements
from .services import SplitService

DESCRIPTION = """
多人分帳與最少轉帳結算 Web Service（GGYY 組・W05 提案 MVP）

**建議測試流程**：建立群組（帶 6 位成員）→ 新增支出 → 查看淨額 → 取得結算建議 → 記錄還款 → 再看淨額是否歸零。

- 金額一律為新台幣整數「元」
- 錯誤格式：`{"error": {"code": "...", "message": "..."}}`
- 資料存在資料庫（本機 SQLite、正式環境 PostgreSQL，用環境變數 `DATABASE_URL` 切換）
"""


def create_app(database_url: Optional[str] = None) -> FastAPI:
    """建立 App。

    database_url 沒給就讀環境變數 DATABASE_URL，再沒有就用本機 SQLite（paymeback.db）。
    測試時每個測試傳入自己的暫存資料庫，資料互不影響。
    """
    # 建立 Database 時還不會連線；伺服器啟動時才建資料表，關閉時釋放連線
    database = Database(database_url)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        database.create_tables()
        yield
        database.close()

    app = FastAPI(title="你錢給我 PayMeBack API", version="0.2.0", description=DESCRIPTION, lifespan=lifespan)
    app.state.database = database  # get_db() 從這裡拿 Session
    app.state.service = SplitService(SqlAlchemyRepository(database, create_tables=False))
    app.state.user_repo = UserRepository(database)

    register_error_handlers(app)
    app.include_router(groups.router)
    app.include_router(expenses.router)
    app.include_router(payments.router)
    app.include_router(settlements.router)

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse(url="/docs")

    @app.get("/health", tags=["系統 System"], summary="健康檢查")
    def health():
        """順便 SELECT 1 檢查資料庫；連不上回 503。"""
        connected = database.ping()
        body = {"status": "ok" if connected else "error", "database": {"type": database.dialect, "connected": connected}}
        return JSONResponse(status_code=200 if connected else 503, content=body)

    return app


app = create_app()
