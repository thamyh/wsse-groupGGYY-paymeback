"""資料庫層測試：資料表、資料持久化（重啟後還在）、DATABASE_URL 切換、資料庫約束。

db_url、client fixture 在 tests/conftest.py。
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateTable

from app.database import Base, Database, normalize_database_url
from app.main import create_app
from app.repository import SqlAlchemyRepository
from tests.conftest import login

TABLES = {"groups", "members", "expenses", "expense_shares", "payments", "users"}


@pytest.fixture
def repo(db_url):
    repository = SqlAlchemyRepository(db_url)
    yield repository
    repository.close()


def test_creates_all_tables(repo):
    assert set(inspect(repo.engine).get_table_names()) == TABLES


def test_data_survives_restart(db_url):
    """模擬重開伺服器：第二個 App 連到同一個資料庫檔案，資料都還在。"""
    first = create_app(db_url)
    with TestClient(first) as client:
        token = login(client)
        gid = client.post("/groups", json={"name": "墾丁出遊", "members": ["小明", "小華", "小美"]}).json()["id"]
        client.post(
            f"/groups/{gid}/expenses",
            json={"description": "晚餐", "payerId": "m1", "amount": 900, "participantIds": ["m1", "m2", "m3"]},
        )
        client.post(f"/groups/{gid}/payments", json={"fromMemberId": "m2", "toMemberId": "m1", "amount": 300})
        balances_before = client.get(f"/groups/{gid}/balances").json()

    second = create_app(db_url)
    with TestClient(second) as client:
        # 不重新登入，直接沿用重啟前的 token：帳號存在資料庫裡、JWT 也不依賴伺服器記憶體
        client.headers["Authorization"] = f"Bearer {token}"
        assert [m["name"] for m in client.get(f"/groups/{gid}").json()["members"]] == ["小明", "小華", "小美"]
        assert client.get(f"/groups/{gid}/expenses").json()[0]["description"] == "晚餐"
        assert len(client.get(f"/groups/{gid}/payments").json()) == 1
        assert client.get(f"/groups/{gid}/balances").json() == balances_before
        # 編號接續，不會從頭開始
        assert client.post(f"/groups/{gid}/members", json={"name": "阿傑"}).json()["id"] == "m4"


def test_database_url_env_var(tmp_path, monkeypatch):
    db_file = tmp_path / "from_env.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    app = create_app()
    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["status"] == "ok"
        assert health["database"]["type"] == "sqlite"
        assert health["database"]["connected"] is True
        login(client)
        assert client.post("/groups", json={"name": "測試"}).status_code == 201
    assert db_file.exists()


def test_health_reports_503_when_database_is_down(client, monkeypatch):
    monkeypatch.setattr(client.app.state.database, "ping", lambda: False)
    response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "error"
    assert response.json()["database"]["connected"] is False


def test_get_db_dependency_gives_a_working_session(app):
    from fastapi import Depends
    from sqlalchemy import text
    from sqlalchemy.orm import Session

    from app.database import get_db

    @app.get("/_test_db")
    def probe(db: Session = Depends(get_db)):
        return {"one": db.execute(text("SELECT 1")).scalar()}

    with TestClient(app) as client:
        assert client.get("/_test_db").json() == {"one": 1}


def test_drop_tables_for_test_cleanup(db_url):
    database = Database(db_url)
    database.create_tables()
    database.drop_tables()
    assert inspect(database.engine).get_table_names() == []
    database.close()


@pytest.mark.parametrize(
    "url, expected",
    [
        # Neon 給的網址：換驅動，已經有 sslmode 就保留
        (
            "postgresql://u:p@ep-x.neon.tech/neondb?sslmode=require&channel_binding=require",
            "postgresql+psycopg://u:p@ep-x.neon.tech/neondb?sslmode=require&channel_binding=require",
        ),
        # 沒寫 sslmode 就補 require
        ("postgres://u:p@db:5432/app", "postgresql+psycopg://u:p@db:5432/app?sslmode=require"),
        ("postgresql://u:p@db:5432/app", "postgresql+psycopg://u:p@db:5432/app?sslmode=require"),
        ("postgresql+psycopg://u:p@db:5432/app", "postgresql+psycopg://u:p@db:5432/app?sslmode=require"),
        # 本機沒有 SSL 的 PostgreSQL：明寫 disable 就不會被改掉
        ("postgresql://u:p@localhost/app?sslmode=disable", "postgresql+psycopg://u:p@localhost/app?sslmode=disable"),
        ("sqlite:///./paymeback.db", "sqlite:///./paymeback.db"),
    ],
)
def test_normalize_database_url(url, expected):
    assert normalize_database_url(url) == expected


def test_tables_compile_for_postgresql():
    """沒有 PostgreSQL 也能檢查：每張表都能產生 PostgreSQL 的 CREATE TABLE。"""
    ddl = "\n".join(str(CreateTable(table).compile(dialect=postgresql.dialect())) for table in Base.metadata.sorted_tables)
    for table in TABLES:
        assert f"CREATE TABLE {table}" in ddl
    assert "TIMESTAMP WITH TIME ZONE" in ddl


def test_created_at_keeps_utc_timezone(repo):
    group = repo.create_group("時區", "TWD", ["小明"])
    loaded = repo.get_group(group.id)
    assert loaded.created_at.utcoffset().total_seconds() == 0


def test_database_rejects_payer_from_another_group(repo):
    """外鍵帶著 group_id：就算 Service 漏檢查，資料庫也不讓別的群組的成員當付款人（BR-02）。"""
    a = repo.create_group("A", "TWD", ["小明", "小華"])
    b = repo.create_group("B", "TWD", ["阿傑"])
    with pytest.raises(IntegrityError):
        repo.add_payment(b.id, from_member_id="m1", to_member_id="m2", amount=100)
    with pytest.raises(IntegrityError):
        repo.add_expense(
            a.id, description="x", payer_id="m9", amount=100, split_type="equal", shares={"m1": 100}
        )
    assert repo.list_expenses(a.id) == []  # 失敗的交易整筆 rollback


def test_database_rejects_non_positive_amount(repo):
    group = repo.create_group("A", "TWD", ["小明", "小華"])
    with pytest.raises(IntegrityError):
        repo.add_payment(group.id, from_member_id="m1", to_member_id="m2", amount=0)


def test_member_with_records_cannot_be_deleted_at_db_level(repo):
    group = repo.create_group("A", "TWD", ["小明", "小華"])
    repo.add_expense(
        group.id, description="x", payer_id="m1", amount=100, split_type="equal", shares={"m1": 50, "m2": 50}
    )
    assert repo.member_has_records(group.id, "m2")
    with pytest.raises(IntegrityError):
        repo.delete_member(group.id, "m2")


def test_delete_expense_removes_its_shares(repo):
    group = repo.create_group("A", "TWD", ["小明", "小華"])
    expense = repo.add_expense(
        group.id, description="x", payer_id="m1", amount=100, split_type="equal", shares={"m1": 50, "m2": 50}
    )
    assert repo.delete_expense(group.id, expense.id)
    assert not repo.member_has_records(group.id, "m2")
    assert repo.delete_member(group.id, "m2")


def test_failed_group_creation_leaves_nothing(repo):
    with pytest.raises(IntegrityError):
        repo.create_group("重複", "TWD", ["小明", "小明"])
    with repo.engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM groups").scalar() == 0
