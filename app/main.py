"""你錢給我（PayMeBack）API 進入點。

啟動：uvicorn app.main:app --reload
文件：http://127.0.0.1:8000/docs
"""

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from .errors import register_error_handlers
from .repository import InMemoryRepository
from .routers import expenses, groups, payments, settlements
from .services import SplitService

DESCRIPTION = """
多人分帳與最少轉帳結算 Web Service（GGYY 組・W05 提案 MVP）

**建議測試流程**：建立群組（帶 6 位成員）→ 新增支出 → 查看淨額 → 取得結算建議 → 記錄還款 → 再看淨額是否歸零。

- 金額一律為新台幣整數「元」
- 錯誤格式：`{"error": {"code": "...", "message": "..."}}`
- 資料存在記憶體，重開伺服器就會清空
"""


def create_app() -> FastAPI:
    """每次呼叫都建立一個全新的 App（測試時用來確保資料互不影響）。"""
    app = FastAPI(title="你錢給我 PayMeBack API", version="0.1.0", description=DESCRIPTION)
    app.state.service = SplitService(InMemoryRepository())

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
        return {"status": "ok"}

    return app


app = create_app()
