"""帳號的資料存取層（auth 用）。資料表是 app/models.py 的 users。

只負責存取，不負責雜湊密碼、檢查密碼、發 token——那些是 auth 那層的工作。
和分帳的 SqlAlchemyRepository 共用同一個 Database（create_app 裡放在 app.state.user_repo）。
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .database import Database
from .models import UserRow


@dataclass
class User:
    id: int
    username: str
    password_hash: str
    created_at: datetime


class UsernameTaken(Exception):
    """username 已經被註冊過了（users.username 是唯一鍵）。"""


def _to_user(row: UserRow) -> User:
    return User(id=row.id, username=row.username, password_hash=row.password_hash, created_at=row.created_at)


class UserRepository:
    def __init__(self, database: Database) -> None:
        self.database = database

    def create_user(self, username: str, password_hash: str) -> User:
        """新增帳號。password_hash 請傳雜湊後的值；username 重複會丟 UsernameTaken。"""
        try:
            with self.database.SessionLocal.begin() as session:
                row = UserRow(username=username, password_hash=password_hash, created_at=datetime.now(timezone.utc))
                session.add(row)
                session.flush()  # 拿到資料庫配發的 id
                return _to_user(row)
        except IntegrityError as exc:
            raise UsernameTaken(username) from exc

    def get_user(self, user_id: int) -> Optional[User]:
        with self.database.session() as session:
            row = session.get(UserRow, user_id)
            return None if row is None else _to_user(row)

    def get_user_by_username(self, username: str) -> Optional[User]:
        with self.database.session() as session:
            row = session.scalar(select(UserRow).where(UserRow.username == username))
            return None if row is None else _to_user(row)
