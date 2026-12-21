"""所有測試共用的 fixture：每個測試都有自己的暫存 SQLite 資料庫，互不污染。

在任何 tests/test_*.py 裡直接把參數名稱寫上就能用，不用 import：

    def test_something(client):           # 打 API
        client.get("/health")

    def test_db(db_session):               # 直接操作資料庫
        db_session.execute(...)

不會碰到你本機的 paymeback.db，也不受環境變數 DATABASE_URL 影響。
"""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def db_url(tmp_path):
    """這個測試專用的資料庫網址（暫存資料夾裡的 SQLite 檔，pytest 會自動清掉）。"""
    return f"sqlite:///{(tmp_path / 'test.db').as_posix()}"


@pytest.fixture
def app(db_url):
    return create_app(db_url)


@pytest.fixture
def client(app):
    # 用 with 才會觸發 App 啟動（建資料表）與關閉（釋放連線）
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def db_session(client):
    """直接操作資料庫的 Session（資料表已建好）。寫入後記得 commit()。"""
    session = client.app.state.database.session()
    yield session
    session.close()
