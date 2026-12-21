"""註冊與登入端點（不需要 token）。"""

from fastapi import APIRouter, Depends, Request, status

from ..auth import AuthService, create_access_token, get_auth_service, get_client_ip, get_current_user
from ..config import ACCESS_TOKEN_EXPIRE_MINUTES
from ..schemas import LoginIn, RegisterIn, TokenOut, UserOut
from ..user_repository import User

router = APIRouter(prefix="/auth", tags=["登入驗證 Auth"])


def _user_out(user: User) -> UserOut:
    return UserOut(id=user.id, username=user.username, created_at=user.created_at)


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    summary="註冊帳號",
    responses={409: {"description": "帳號已被註冊（USERNAME_TAKEN）"}},
)
def register(body: RegisterIn, auth: AuthService = Depends(get_auth_service)):
    return _user_out(auth.register(body.username, body.password))


@router.post(
    "/login",
    response_model=TokenOut,
    summary="登入取得 Access Token",
    responses={
        401: {"description": "帳號或密碼錯誤（INVALID_CREDENTIALS）"},
        429: {"description": "失敗次數過多，暫時鎖住（TOO_MANY_LOGIN_ATTEMPTS），Retry-After 為等待秒數"},
    },
)
def login(body: LoginIn, request: Request, auth: AuthService = Depends(get_auth_service)):
    user = auth.authenticate(body.username, body.password, client_ip=get_client_ip(request))
    return TokenOut(
        access_token=create_access_token(user),
        token_type="bearer",
        expires_in=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
    )


@router.get(
    "/me",
    response_model=UserOut,
    summary="查詢目前登入者（需要 token）",
    responses={401: {"description": "未登入或 token 無效（UNAUTHORIZED / INVALID_TOKEN / TOKEN_EXPIRED）"}},
)
def me(user: User = Depends(get_current_user)):
    return _user_out(user)
