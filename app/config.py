"""環境設定（NFR：安全性、可部署性）。

所有可由環境變數調整的設定集中在這裡，部署到 Render / Railway 時只要設環境變數。

| 環境變數 | 預設值 | 說明 |
|---|---|---|
| APP_ENV | development | 執行環境；設為 production 時會強制檢查 JWT_SECRET |
| JWT_SECRET | （開發用預設值） | JWT 簽章金鑰；APP_ENV=production 時沒設會直接報錯、服務不啟動 |
| ACCESS_TOKEN_EXPIRE_MINUTES | 60 | Access Token 有效分鐘數 |
| LOGIN_MAX_ATTEMPTS | 5 | 同一帳號在鎖定時間內允許失敗的次數 |
| LOGIN_LOCKOUT_SECONDS | 300 | 計算失敗次數的時間範圍，也是鎖住的秒數 |
| LOG_LEVEL | INFO | 日誌等級 |
| DATABASE_URL | 本機 SQLite | 見 app/database.py |
"""

import logging
import os
from typing import Mapping

APP_VERSION = "0.3.0"

# ---------- JWT ----------

ALGORITHM = "HS256"

# 開發、測試與 CI 用的預設金鑰。正式環境一定要用 JWT_SECRET 覆蓋，否則 token 可被偽造。
_DEV_JWT_SECRET = "dev-only-insecure-secret-change-me"


def is_production(environ: Mapping[str, str] = os.environ) -> bool:
    return environ.get("APP_ENV", "development").strip().lower() == "production"


def resolve_jwt_secret(environ: Mapping[str, str] = os.environ) -> str:
    """決定 JWT 金鑰：有設 JWT_SECRET 就用；沒設時開發環境用預設值，正式環境直接報錯。"""
    secret = environ.get("JWT_SECRET", "").strip()
    if secret:
        return secret
    if is_production(environ):
        raise RuntimeError("APP_ENV=production 時必須設定 JWT_SECRET 環境變數，服務不啟動")
    return _DEV_JWT_SECRET


APP_ENV = os.getenv("APP_ENV", "development").strip().lower()
JWT_SECRET = resolve_jwt_secret()  # 正式環境沒設時，在 import 階段就失敗，uvicorn 起不來

ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

# ---------- 登入失敗次數限制 ----------

LOGIN_MAX_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
LOGIN_LOCKOUT_SECONDS = int(os.getenv("LOGIN_LOCKOUT_SECONDS", "300"))

# ---------- 日誌 ----------

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()


def configure_logging() -> None:
    """設定日誌格式；重複呼叫不會重複加 handler。"""
    logging.basicConfig(
        level=LOG_LEVEL,
        format="%(asctime)s %(levelname)-5s %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    # 我們的 middleware 已經記了每個請求（含來源 IP、編號、耗時），
    # 關掉 uvicorn 自己的 access log，避免每個請求在日誌裡出現兩次
    logging.getLogger("uvicorn.access").disabled = True


def warn_if_insecure() -> None:
    """開發環境沒設 JWT_SECRET 時，在日誌留下提醒（正式環境沒設在更早就會報錯）。"""
    if JWT_SECRET == _DEV_JWT_SECRET:
        logging.getLogger("paymeback").warning(
            "JWT_SECRET 未設定，正在使用開發用預設金鑰；正式環境請設定 JWT_SECRET 並設 APP_ENV=production。"
        )
