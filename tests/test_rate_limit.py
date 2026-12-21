"""登入失敗次數限制。

預設規則：同一帳號 300 秒內失敗 5 次 → 鎖 300 秒，回 429 並附 Retry-After。
用假時鐘控制時間，不需要真的等。
"""

import pytest

from app.rate_limit import LoginRateLimiter
from tests.conftest import TEST_USER

WRONG = {"username": TEST_USER["username"], "password": "WrongPass999"}


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock(app):
    fake = FakeClock()
    app.state.login_limiter.clock = fake
    return fake


@pytest.fixture
def registered(anon_client):
    assert anon_client.post("/auth/register", json=TEST_USER).status_code == 201
    return anon_client


def fail_login(client, times, body=WRONG):
    for _ in range(times):
        assert client.post("/auth/login", json=body).status_code == 401


# ---------- 透過 API ----------


def test_locked_after_max_failures_even_with_correct_password(registered, clock):
    fail_login(registered, 5)
    response = registered.post("/auth/login", json=TEST_USER)  # 密碼正確也擋
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "TOO_MANY_LOGIN_ATTEMPTS"
    assert response.headers["Retry-After"] == "300"


def test_four_failures_do_not_lock(registered, clock):
    fail_login(registered, 4)
    assert registered.post("/auth/login", json=TEST_USER).status_code == 200


def test_unlocks_after_lockout_period(registered, clock):
    fail_login(registered, 5)
    clock.advance(299)
    response = registered.post("/auth/login", json=TEST_USER)
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "1"
    clock.advance(1)
    assert registered.post("/auth/login", json=TEST_USER).status_code == 200


def test_success_resets_failure_count(registered, clock):
    fail_login(registered, 4)
    assert registered.post("/auth/login", json=TEST_USER).status_code == 200
    fail_login(registered, 4)  # 重新從 0 開始算，4 次還不會鎖
    assert registered.post("/auth/login", json=TEST_USER).status_code == 200


def test_old_failures_expire(registered, clock):
    fail_login(registered, 4)
    clock.advance(301)  # 超過時間範圍，前 4 次不再算
    fail_login(registered, 1)
    assert registered.post("/auth/login", json=TEST_USER).status_code == 200


def test_unknown_username_is_locked_too(anon_client, clock):
    """不存在的帳號也照算，否則「會被鎖」就等於「帳號存在」。"""
    ghost = {"username": "nobody_here", "password": "Passw0rd!123"}
    fail_login(anon_client, 5, ghost)
    assert anon_client.post("/auth/login", json=ghost).status_code == 429


def test_lock_is_per_username_and_case_insensitive(registered, clock):
    other = {"username": "someone_else", "password": "Passw0rd!123"}
    assert registered.post("/auth/register", json=other).status_code == 201
    fail_login(registered, 5, {"username": TEST_USER["username"].upper(), "password": "WrongPass999"})
    assert registered.post("/auth/login", json=TEST_USER).status_code == 429  # 大小寫算同一個
    assert registered.post("/auth/login", json=other).status_code == 200      # 別的帳號不受影響


def test_locked_login_skips_bcrypt(registered, clock, monkeypatch):
    """鎖住時直接擋，不跑 bcrypt，避免被拿來耗 CPU。"""
    import app.auth as auth_module

    fail_login(registered, 5)
    calls = []
    monkeypatch.setattr(auth_module, "verify_password", lambda p, h: calls.append(1) or False)
    assert registered.post("/auth/login", json=TEST_USER).status_code == 429
    assert calls == []


def test_registration_and_token_use_are_not_limited(registered, clock):
    """限制只針對登入；已經拿到的 token 照常可用。"""
    token = registered.post("/auth/login", json=TEST_USER).json()["accessToken"]
    fail_login(registered, 5)
    me = registered.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200


# ---------- 限制器本身 ----------


def test_settings_come_from_config(app):
    from app.config import LOGIN_LOCKOUT_SECONDS, LOGIN_MAX_ATTEMPTS

    limiter = app.state.login_limiter
    assert (limiter.max_attempts, limiter.lockout_seconds) == (LOGIN_MAX_ATTEMPTS, LOGIN_LOCKOUT_SECONDS)


def test_memory_is_pruned_when_many_usernames_are_tried(monkeypatch):
    """有人用大量亂打的帳號名稱猜，過期紀錄會被清掉，不會一直佔記憶體。"""
    import app.rate_limit as rl

    monkeypatch.setattr(rl, "_PRUNE_THRESHOLD", 10)
    clock = FakeClock()
    limiter = LoginRateLimiter(max_attempts=5, lockout_seconds=300, clock=clock)
    for i in range(10):
        limiter.record_failure(f"user{i}")
    clock.advance(301)
    limiter.record_failure("trigger")  # 超過門檻，順手清理
    assert set(limiter._failures) == {"trigger"}
