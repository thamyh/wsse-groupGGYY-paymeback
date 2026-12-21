"""登入驗證、401 錯誤與 Health 的測試。

對應 W16 簡報的 Security 與 Operation 段落：
- 沒帶 token / 帶壞掉的 token / 帶過期的 token，都要回 401 並維持統一錯誤格式
- 密碼不以明文儲存
- /health 要回報資料庫狀態
"""

from datetime import datetime, timedelta, timezone

import jwt
import pytest

from app.auth import hash_password, verify_password
from app.config import ALGORITHM, JWT_SECRET
from tests.conftest import TEST_USER

# 需要登入才能使用的端點（抽樣每個 router 各一個）
PROTECTED = [
    ("get", "/groups/any-id"),
    ("post", "/groups"),
    ("get", "/groups/any-id/members"),
    ("get", "/groups/any-id/expenses"),
    ("get", "/groups/any-id/balances"),
    ("get", "/groups/any-id/settlement"),
    ("get", "/groups/any-id/payments"),
    ("post", "/settlements/calculate"),
    ("get", "/auth/me"),
]


def assert_error(response, status_code, code):
    """所有錯誤都必須是 {"error": {"code": ..., "message": ...}} 這個格式。"""
    assert response.status_code == status_code
    body = response.json()
    assert body["error"]["code"] == code
    assert body["error"]["message"]


# ---------- 註冊與登入 ----------


def test_register_then_login_returns_token(anon_client):
    created = anon_client.post("/auth/register", json=TEST_USER)
    assert created.status_code == 201
    assert created.json()["username"] == TEST_USER["username"]
    assert "password" not in created.text and "passwordHash" not in created.text

    response = anon_client.post("/auth/login", json=TEST_USER)
    assert response.status_code == 200
    body = response.json()
    assert body["tokenType"] == "bearer"
    assert body["expiresIn"] > 0
    assert body["accessToken"].count(".") == 2  # header.payload.signature


def test_duplicate_username_is_rejected(anon_client):
    assert anon_client.post("/auth/register", json=TEST_USER).status_code == 201
    assert_error(anon_client.post("/auth/register", json=TEST_USER), 409, "USERNAME_TAKEN")


def test_login_with_wrong_password_returns_401(anon_client):
    anon_client.post("/auth/register", json=TEST_USER)
    wrong = {"username": TEST_USER["username"], "password": "WrongPassword123"}
    assert_error(anon_client.post("/auth/login", json=wrong), 401, "INVALID_CREDENTIALS")


def test_login_with_unknown_user_returns_same_error(anon_client):
    """帳號不存在與密碼錯誤回同一種錯誤，避免被用來探測帳號是否存在。"""
    unknown = {"username": "nobody_here", "password": "Passw0rd!123"}
    assert_error(anon_client.post("/auth/login", json=unknown), 401, "INVALID_CREDENTIALS")


def test_unknown_user_still_runs_bcrypt(monkeypatch):
    """帳號不存在時也要跑一次 bcrypt，回應時間才不會洩漏帳號是否存在。"""
    import app.auth as auth_module

    calls = []
    real_verify = auth_module.verify_password
    monkeypatch.setattr(auth_module, "verify_password", lambda p, h: calls.append(h) or real_verify(p, h))

    class EmptyRepo:
        def get_user_by_username(self, username):
            return None

    with pytest.raises(Exception):
        auth_module.AuthService(EmptyRepo()).authenticate("nobody_here", "Passw0rd!123")
    assert calls == [auth_module._DUMMY_HASH]


@pytest.mark.parametrize("password", ["short", "1234567"])
def test_password_must_be_long_enough(anon_client, password):
    body = {"username": "someone_new", "password": password}
    assert_error(anon_client.post("/auth/register", json=body), 422, "VALIDATION_ERROR")


def test_password_is_hashed_not_stored_in_plaintext():
    """BR：密碼只存雜湊，而且同樣的密碼每次雜湊結果都不同（salt）。"""
    first = hash_password("Passw0rd!123")
    second = hash_password("Passw0rd!123")
    assert first != "Passw0rd!123"
    assert first != second
    assert verify_password("Passw0rd!123", first)
    assert not verify_password("WrongPassword", first)


# ---------- 401：保護端點 ----------


@pytest.mark.parametrize("method,path", PROTECTED)
def test_protected_endpoint_without_token_returns_401(anon_client, method, path):
    response = anon_client.request(method.upper(), path, json={})
    assert_error(response, 401, "UNAUTHORIZED")
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_garbage_token_returns_401(anon_client):
    anon_client.headers["Authorization"] = "Bearer not-a-real-token"
    assert_error(anon_client.get("/auth/me"), 401, "INVALID_TOKEN")


def test_token_signed_with_wrong_key_returns_401(anon_client):
    """用別的金鑰簽出來的 token 不能通過（驗證簽章真的有在做）。"""
    forged = jwt.encode({"sub": "whoever"}, "a" * 32, algorithm=ALGORITHM)
    anon_client.headers["Authorization"] = f"Bearer {forged}"
    assert_error(anon_client.get("/auth/me"), 401, "INVALID_TOKEN")


def test_expired_token_returns_401(anon_client):
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    expired = jwt.encode(
        {"sub": "whoever", "exp": expired_at}, JWT_SECRET, algorithm=ALGORITHM
    )
    anon_client.headers["Authorization"] = f"Bearer {expired}"
    assert_error(anon_client.get("/auth/me"), 401, "TOKEN_EXPIRED")


@pytest.mark.parametrize("subject", ["999999", "not-an-id"])
def test_valid_token_for_unknown_user_returns_401(anon_client, subject):
    """簽章正確但使用者不存在（帳號已刪，或 sub 根本不是合法 id）也要擋下來。"""
    token = jwt.encode({"sub": subject}, JWT_SECRET, algorithm=ALGORITHM)
    anon_client.headers["Authorization"] = f"Bearer {token}"
    assert_error(anon_client.get("/auth/me"), 401, "INVALID_TOKEN")


def test_logged_in_user_can_access_protected_endpoint(client):
    response = client.get("/auth/me")
    assert response.status_code == 200
    assert response.json()["username"] == TEST_USER["username"]


# ---------- 不需要 token 的端點 ----------


@pytest.mark.parametrize("path", ["/health", "/docs", "/openapi.json"])
def test_public_endpoints_need_no_token(anon_client, path):
    """CI 健檢、部署健檢與 Swagger 都不能被 token 擋住。"""
    assert anon_client.get(path).status_code == 200


# ---------- Health 與 Log ----------


def test_health_reports_database_status(anon_client):
    """/health 的完整格式（連不上時回 503 的測試在 test_database.py）。"""
    from app.config import APP_VERSION

    response = anon_client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == APP_VERSION
    assert body["uptimeSeconds"] >= 0
    assert body["database"]["type"] == "sqlite"
    assert body["database"]["connected"] is True
    assert body["database"]["latencyMs"] >= 0


def test_health_failure_is_logged(anon_client, monkeypatch, caplog):
    """資料庫連不上時除了回 503，也要在日誌留下 ERROR，方便部署後追查。"""
    monkeypatch.setattr(anon_client.app.state.database, "ping", lambda: False)
    with caplog.at_level("ERROR", logger="paymeback.access"):
        assert anon_client.get("/health").status_code == 503
    assert any("資料庫" in r.getMessage() for r in caplog.records if r.levelname == "ERROR")


def test_every_response_carries_request_id(anon_client):
    """每個回應都帶 X-Request-ID，方便從日誌追查單一請求。"""
    response = anon_client.get("/health")
    assert len(response.headers["X-Request-ID"]) == 8


def test_requests_are_logged(anon_client, caplog):
    with caplog.at_level("INFO", logger="paymeback.access"):
        anon_client.get("/health")
    assert any("GET /health -> 200" in record.getMessage() for record in caplog.records)


# ---------- 帳號不分大小寫 ----------


def test_username_is_case_insensitive(anon_client):
    """GgyyUser 與 ggyyuser 是同一個帳號：不能重複註冊，大小寫打錯也能登入。"""
    created = anon_client.post("/auth/register", json={"username": "GgyyUser", "password": "Passw0rd!123"})
    assert created.status_code == 201
    assert created.json()["username"] == "ggyyuser"  # 一律存成小寫

    duplicate = anon_client.post("/auth/register", json={"username": "ggyyuser", "password": "OtherPass!456"})
    assert_error(duplicate, 409, "USERNAME_TAKEN")

    for spelling in ["ggyyuser", "GGYYUSER", "gGyYuSeR"]:
        assert anon_client.post("/auth/login", json={"username": spelling, "password": "Passw0rd!123"}).status_code == 200


# ---------- 未預期的錯誤（500） ----------


def _add_broken_route(app):
    @app.get("/_test_boom")
    def boom():
        raise RuntimeError("simulated bug")


def test_unhandled_error_returns_unified_format_with_request_id(app, anon_client):
    """程式出錯時也要是統一錯誤格式，並附上 X-Request-ID 讓使用者回報。"""
    _add_broken_route(app)
    response = anon_client.get("/_test_boom")
    assert response.status_code == 500
    request_id = response.headers["X-Request-ID"]
    assert response.json()["error"]["code"] == "INTERNAL_ERROR"
    assert request_id in response.json()["error"]["message"]
    assert "simulated bug" not in response.text  # 不把內部錯誤細節洩漏給客戶端


def test_unhandled_error_is_logged_with_traceback(app, anon_client, caplog):
    _add_broken_route(app)
    with caplog.at_level("ERROR", logger="paymeback.access"):
        request_id = anon_client.get("/_test_boom").headers["X-Request-ID"]
    record = next(r for r in caplog.records if r.levelname == "ERROR")
    assert request_id in record.getMessage()  # 用回應裡的編號就能在日誌找到這一筆
    assert record.exc_info is not None        # 有完整 stack trace


# ---------- 來源 IP 與安全事件 ----------


def test_access_log_includes_client_ip_from_proxy_header(anon_client, caplog):
    """Render 前面有代理伺服器，真正的來源 IP 在 X-Forwarded-For 第一個。"""
    with caplog.at_level("INFO", logger="paymeback.access"):
        anon_client.get("/health", headers={"X-Forwarded-For": "203.0.113.7, 10.0.0.1"})
    assert any("203.0.113.7 GET /health -> 200" in r.getMessage() for r in caplog.records)


def test_client_ip_header_cannot_inject_log_lines(anon_client, caplog):
    with caplog.at_level("INFO", logger="paymeback.access"):
        anon_client.get("/health", headers={"X-Forwarded-For": "1.2.3.4 FAKE LOG LINE"})
    line = next(r.getMessage() for r in caplog.records if "/health" in r.getMessage())
    assert "FAKE LOG LINE" not in line


def test_lockout_is_logged_as_security_warning(anon_client, caplog):
    """帳號被鎖時記一筆 WARNING：有帳號與來源 IP，絕對沒有密碼。"""
    wrong = {"username": TEST_USER["username"], "password": "SuperSecretGuess1"}
    with caplog.at_level("WARNING", logger="paymeback.security"):
        for _ in range(5):
            anon_client.post("/auth/login", json=wrong, headers={"X-Forwarded-For": "198.51.100.9"})
    warnings = [r.getMessage() for r in caplog.records if r.name == "paymeback.security"]
    assert len(warnings) == 1
    assert TEST_USER["username"] in warnings[0] and "198.51.100.9" in warnings[0]
    assert "SuperSecretGuess1" not in warnings[0]


def test_uvicorn_access_log_is_disabled():
    """避免每個請求在日誌裡出現兩次（uvicorn 一次、我們一次）。"""
    import logging

    assert logging.getLogger("uvicorn.access").disabled is True
