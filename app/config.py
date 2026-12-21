"""環境設定（NFR：安全性、可部署性）。

所有可由環境變數調整的設定集中在這裡，部署到 Render / Railway 時只要設環境變數。

| 環境變數 | 預設值 | 說明 |
|---|---|---|
| SECRET_KEY | （開發用預設值） | JWT 簽章金鑰，正式環境**必須**自行設定 |
| ACCESS_TOKEN_EXPIRE_MINUTES | 60 | Access Token 有效分鐘數 |
| LOG_LEVEL | INFO | 日誌等級 |
| DATABASE_URL | （未使用） | 預留給 Database 週次 |
"""

import logging
import os

APP_VERSION = "0.3.0"

# ---------- JWT ----------

ALGORITHM = "HS256"

# 開發與測試用的預設金鑰。正式環境一定要用環境變數覆蓋，否則 token 可被偽造。
_DEV_SECRET_KEY = "dev-only-insecure-secret-change-me"
SECRET_KEY = os.getenv("SECRET_KEY") or _DEV_SECRET_KEY

ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))

# ---------- 日誌 ----------

LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()


def configure_logging() -> None:
    """設定日誌格式；重複呼叫不會重複加 handler。"""
    logging.basicConfig(
        level=LOG_LEVEL,
        format="%(asctime)s %(levelname)-5s %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def warn_if_insecure() -> None:
    """正式環境忘了設 SECRET_KEY 時，在日誌留下明確警告。"""
    if SECRET_KEY == _DEV_SECRET_KEY:
        logging.getLogger("paymeback").warning(
            "SECRET_KEY 未設定，正在使用開發用預設金鑰；正式環境請務必設定 SECRET_KEY 環境變數。"
        )
