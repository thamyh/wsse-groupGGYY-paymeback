"""登入驗證（Authentication）：密碼雜湊、JWT 簽發與驗證。

設計重點
- 密碼永遠不存明文，使用 bcrypt 雜湊（每個帳號自動帶不同的 salt）
- 登入成功後發 JWT（HS256），之後每次請求帶 `Authorization: Bearer <token>`
- 驗證失敗一律回 401，並維持全專案統一的錯誤格式
- 金鑰與有效期間放在 `app/config.py`，由環境變數控制

與資料庫的分工：本層只負責「雜湊密碼」與「發 / 驗 token」，
帳號的實際存取一律透過 `request.app.state.user_repo`（UserRepository）。
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import ACCESS_TOKEN_EXPIRE_MINUTES, ALGORITHM, JWT_SECRET
from .errors import conflict, too_many_requests, unauthorized
from .rate_limit import LoginRateLimiter

from .user_repository import User, UsernameTaken

# 密碼長度上限（bcrypt 只吃前 72 個 byte）在 schemas.MAX_PASSWORD_BYTES 驗證


# ---------- 密碼雜湊 ----------


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


security_log = logging.getLogger("paymeback.security")


def get_client_ip(request: Request) -> str:
    """來源 IP。Render 前面有代理伺服器，真正的來源在 X-Forwarded-For 的第一個。

    只拿來記日誌，不拿來做安全判斷（這個 header 客戶端可以偽造）。
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    ip = forwarded.split(",")[0].strip() if forwarded else (request.client.host if request.client else "")
    # 避免有人在 header 塞換行或超長字串污染日誌
    ip = "".join(ch for ch in ip if ch.isalnum() or ch in ".:-_")[:45]
    return ip or "-"


# 帳號不存在時拿來「陪跑」一次 bcrypt，讓回應時間跟密碼錯誤一樣，避免靠時間差探測帳號
_DUMMY_HASH = bcrypt.hashpw(b"dummy-password-for-timing", bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:  # 雜湊格式壞掉時不要讓整個請求爆炸
        return False


# ---------- JWT ----------


def create_access_token(user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.id),  # JWT 的 sub 依規範是字串，user.id 是整數要先轉
        "username": user.username,
        "iat": now,
        "exp": now + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict:
    """解開 token；失敗時丟出 401 AppError。"""
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise unauthorized("TOKEN_EXPIRED", "登入已過期，請重新登入")
    except jwt.InvalidTokenError:
        raise unauthorized("INVALID_TOKEN", "Token 無效")


# ---------- Service ----------


class AuthService:
    """包在 UserRepository 外面的一層，負責雜湊密碼與把例外轉成統一錯誤格式。"""

    def __init__(self, user_repo, limiter: Optional[LoginRateLimiter] = None) -> None:
        self.users = user_repo
        self.limiter = limiter

    def register(self, username: str, password: str) -> User:
        try:
            return self.users.create_user(username, hash_password(password))
        except UsernameTaken:
            raise conflict("USERNAME_TAKEN", f"帳號 {username} 已經被註冊")

    def authenticate(self, username: str, password: str, client_ip: str = "-") -> User:
        # 失敗太多次的帳號先擋下，連 bcrypt 都不跑
        if self.limiter is not None:
            wait = self.limiter.retry_after(username)
            if wait is not None:
                raise too_many_requests(
                    "TOO_MANY_LOGIN_ATTEMPTS", f"登入失敗次數過多，請 {wait} 秒後再試", retry_after=wait
                )

        user = self.users.get_user_by_username(username)
        # 帳號不存在與密碼錯誤回同一種錯誤、花差不多的時間，避免被用來探測哪些帳號存在
        if user is None:
            verify_password(password, _DUMMY_HASH)
            ok = False
        else:
            ok = verify_password(password, user.password_hash)

        if not ok:
            if self.limiter is not None and self.limiter.record_failure(username):
                # 安全事件：只記帳號與來源 IP，絕不記密碼
                security_log.warning(
                    "帳號 %s 登入失敗 %d 次，鎖定 %d 秒（來源 %s）",
                    username, self.limiter.max_attempts, self.limiter.lockout_seconds, client_ip,
                )
            raise unauthorized("INVALID_CREDENTIALS", "帳號或密碼錯誤")
        if self.limiter is not None:
            self.limiter.record_success(username)
        return user

    def get_by_token_subject(self, subject: str) -> Optional[User]:
        try:
            return self.users.get_user(int(subject))
        except (TypeError, ValueError):
            return None


# ---------- FastAPI 依賴 ----------

# auto_error=False：預設的 HTTPBearer 在沒帶 header 時會回 403，
# 我們要自己判斷才能回 401 並套用統一錯誤格式。
bearer_scheme = HTTPBearer(auto_error=False, description="貼上 /auth/login 拿到的 accessToken")


def get_auth_service(request: Request) -> AuthService:
    """每次請求現場組一個；repository 與登入次數限制器都是整個 App 共用的。"""
    return AuthService(request.app.state.user_repo, getattr(request.app.state, "login_limiter", None))


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    auth: AuthService = Depends(get_auth_service),
) -> User:
    """保護端點用的依賴：沒帶 token、token 壞掉或使用者不存在都回 401。"""
    if credentials is None or not credentials.credentials:
        raise unauthorized("UNAUTHORIZED", "請先登入並帶上 Authorization: Bearer <token>")

    payload = decode_access_token(credentials.credentials)
    user = auth.get_by_token_subject(payload.get("sub", ""))
    if user is None:
        raise unauthorized("INVALID_TOKEN", "Token 對應的使用者不存在")
    return user
