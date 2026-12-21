"""資料庫連線設定：用環境變數 DATABASE_URL 切換 SQLite／PostgreSQL。

- 沒設 DATABASE_URL（本機、CI）：sqlite:///./paymeback.db
- 正式環境（Neon 等）：DATABASE_URL=postgresql://帳號:密碼@主機/資料庫?sslmode=require

PostgreSQL 網址的處理：
- postgres://、postgresql:// 一律改成 postgresql+psycopg://（psycopg v3 驅動）
- 網址沒寫 sslmode 就自動補 sslmode=require（Neon 一定要 SSL）；
  本機自己架、沒有 SSL 的 PostgreSQL，請在網址明寫 ?sslmode=disable

其他程式拿資料庫連線的方式：
- FastAPI 端點：`db: Session = Depends(get_db)`（from app.database import get_db）
- 存取分帳資料：app/repository.py；存取帳號：app/user_repository.py
"""

import os
from datetime import datetime, timezone
from typing import Iterator, Optional

from fastapi import Request
from sqlalchemy import DateTime, Engine, MetaData, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator

DEFAULT_DATABASE_URL = "sqlite:///./paymeback.db"


class Base(DeclarativeBase):
    """所有資料表（app/models.py）的共同父類別。"""

    # 約束條件的命名規則：產生的 DDL 與錯誤訊息比較好讀
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


class UTCDateTime(TypeDecorator):
    """存進資料庫前轉成 UTC，讀出來一律帶 UTC 時區。

    SQLite 不會記時區，讀出來是「沒有時區」的時間；這裡統一補上 UTC，
    讓 API 不管接哪種資料庫，輸出的 createdAt 格式都一樣。
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: Optional[datetime], dialect):
        if value is not None and value.tzinfo is not None:
            value = value.astimezone(timezone.utc)
        return value

    def process_result_value(self, value: Optional[datetime], dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value


def get_database_url() -> str:
    return os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL


def normalize_database_url(url: str) -> str:
    """PostgreSQL 改用 psycopg（v3）驅動，沒指定 sslmode 時補上 sslmode=require。"""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    if url.startswith("postgresql+psycopg://"):
        parsed = make_url(url)
        if "sslmode" not in parsed.query:
            url = parsed.update_query_dict({"sslmode": "require"}).render_as_string(hide_password=False)
    return url


def create_db_engine(url: Optional[str] = None) -> Engine:
    url = normalize_database_url(url or get_database_url())
    if make_url(url).get_backend_name() == "sqlite":
        # FastAPI 的同步端點跑在多個執行緒，SQLite 預設不允許跨執行緒共用連線
        engine = create_engine(url, connect_args={"check_same_thread": False})

        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, connection_record):
            # SQLite 預設不檢查外鍵，要每條連線自己打開
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

        return engine
    # pool_pre_ping：Neon 閒置一陣子會斷線，用之前先確認連線還活著
    return create_engine(url, pool_pre_ping=True)


class Database:
    """一個資料庫連線（engine）＋開 Session 的工廠。

    每個 App 各自擁有一個 Database（create_app 裡建立，放在 app.state.database），
    所以測試可以各自連到自己的暫存資料庫，互不污染。
    """

    def __init__(self, url: Optional[str] = None) -> None:
        self.engine: Engine = create_db_engine(url)
        self.SessionLocal = sessionmaker(self.engine, expire_on_commit=False)

    @property
    def dialect(self) -> str:
        """sqlite 或 postgresql"""
        return self.engine.dialect.name

    def session(self) -> Session:
        return self.SessionLocal()

    def create_tables(self) -> None:
        """建立還不存在的資料表（已存在的不會動，資料不會被清掉）。"""
        from . import models  # noqa: F401  確保所有資料表都已註冊

        Base.metadata.create_all(self.engine)

    def drop_tables(self) -> None:
        """刪掉所有資料表（只給測試用，正式環境不要呼叫）。"""
        Base.metadata.drop_all(self.engine)

    def ping(self) -> bool:
        """SELECT 1，確認資料庫連得上（/health 用）。"""
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return True
        except Exception:
            return False

    def close(self) -> None:
        self.engine.dispose()


def get_db(request: Request) -> Iterator[Session]:
    """FastAPI 依賴注入：每個請求拿一個 Session，請求結束自動關閉。

        from app.database import get_db

        @router.get("/me")
        def me(db: Session = Depends(get_db)):
            ...

    寫入後記得 db.commit()。
    """
    session = request.app.state.database.session()
    try:
        yield session
    finally:
        session.close()
