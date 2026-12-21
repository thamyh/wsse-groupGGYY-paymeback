"""所有測試共用的 fixture：每個測試都有自己的暫存 SQLite 資料庫，互不污染。

在任何 tests/test_*.py 裡直接把參數名稱寫上就能用，不用 import：

    def test_something(client):            # 打 API（已登入，自動帶 token）
        client.get("/groups")

    def test_401(anon_client):             # 打 API（未登入，測 401 用）
        anon_client.get("/groups/x")

    def test_db(db_session):               # 直接操作資料庫
        db_session.execute(...)

不會碰到你本機的 paymeback.db，也不受環境變數 DATABASE_URL 影響。
"""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app

TEST_USER = {"username": "ggyy_test", "password": "Passw0rd!123"}


def login(test_client: TestClient, user: dict = TEST_USER) -> str:
    """給自己開 TestClient 的測試用：註冊（已存在就略過）＋登入，並讓之後的請求自動帶 token。

        with TestClient(create_app(db_url)) as c:
            login(c)
            c.post("/groups", ...)
    """
    test_client.post("/auth/register", json=user)  # 已註冊會回 409，直接略過
    response = test_client.post("/auth/login", json=user)
    assert response.status_code == 200, response.text
    token = response.json()["accessToken"]
    test_client.headers["Authorization"] = f"Bearer {token}"
    return token


@pytest.fixture
def db_url(tmp_path):
    """這個測試專用的資料庫網址（暫存資料夾裡的 SQLite 檔，pytest 會自動清掉）。"""
    return f"sqlite:///{(tmp_path / 'test.db').as_posix()}"


@pytest.fixture
def app(db_url):
    return create_app(db_url)


@pytest.fixture
def anon_client(app):
    """未登入的 client。用 with 才會觸發 App 啟動（建資料表）與關閉（釋放連線）。"""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def token(anon_client):
    """註冊一個測試帳號並登入，回傳 access token。"""
    assert anon_client.post("/auth/register", json=TEST_USER).status_code == 201
    response = anon_client.post("/auth/login", json=TEST_USER)
    assert response.status_code == 200
    return response.json()["accessToken"]


@pytest.fixture
def client(anon_client, token):
    """已登入的 client：之後所有請求都會自動帶 Authorization: Bearer <token>。"""
    anon_client.headers["Authorization"] = f"Bearer {token}"
    return anon_client


@pytest.fixture
def db_session(client):
    """直接操作資料庫的 Session（資料表已建好）。寫入後記得 commit()。"""
    session = client.app.state.database.session()
    yield session
    session.close()
