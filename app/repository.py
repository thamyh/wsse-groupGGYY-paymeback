"""資料存取層（Repository）：用 SQLAlchemy 把資料存進資料庫。

- 本機預設 SQLite（paymeback.db），正式環境設 DATABASE_URL 改用 PostgreSQL，見 app/database.py
- 資料表定義在 app/models.py，ERD 與介面說明在 docs/database.md

Repository 只負責「存」與「取」，商業規則（BR-01 ~ BR-08）由 Service 檢查。
對外只回傳下面這幾個 dataclass，不會把 SQLAlchemy 的物件漏到 Service／Router。
每個方法都是一個獨立的交易（transaction），成功就 commit，出錯就整個 rollback。
"""

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Union

from sqlalchemy import Engine, delete, exists, or_, select
from sqlalchemy.orm import Session

from .database import Database
from .models import ExpenseRow, ExpenseShareRow, GroupRow, MemberRow, PaymentRow


# ---------- Repository 對外回傳的資料物件 ----------


@dataclass
class Member:
    id: str
    name: str


@dataclass
class Group:
    id: str
    name: str
    currency: str
    created_at: datetime
    members: Dict[str, Member] = field(default_factory=dict)  # 依加入順序


@dataclass
class Expense:
    id: str
    description: str
    payer_id: str
    amount: int
    split_type: str
    shares: Dict[str, int]  # member_id -> 應分攤金額（依成員加入順序）
    created_at: datetime


@dataclass
class Payment:
    id: str
    from_member_id: str
    to_member_id: str
    amount: int
    note: Optional[str]
    created_at: datetime


class GroupNotFound(LookupError):
    """寫入時找不到群組。Service 應該先用 get_group() 檢查，正常不會遇到。"""


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------- Repository ----------


class SqlAlchemyRepository:
    def __init__(self, database: Union[Database, str, None] = None, *, create_tables: bool = True) -> None:
        """可以傳 Database 物件（和其他 Repository 共用連線），或資料庫網址。

        都不給就讀環境變數 DATABASE_URL，再沒有就用本機 SQLite。
        """
        self.database = database if isinstance(database, Database) else Database(database)
        self.engine: Engine = self.database.engine
        self._session = self.database.SessionLocal
        # Service 做「先檢查再寫入」時要上鎖，避免同一個 process 裡兩個請求同時通過檢查。
        # 部署成多個 process 時，資料庫的唯一鍵與外鍵是最後一道防線。
        self.lock = threading.RLock()
        if create_tables:
            self.create_tables()

    def create_tables(self) -> None:
        """建立還不存在的資料表（已存在的不會動，資料不會被清掉）。"""
        self.database.create_tables()

    def close(self) -> None:
        self.database.close()

    # ---------- 群組 ----------

    def create_group(self, name: str, currency: str, member_names: Iterable[str] = ()) -> Group:
        """建立群組，並依序加入成員（m1、m2…）。全部成功才存，任何一步失敗都不會留下資料。"""
        with self._session.begin() as session:
            row = GroupRow(
                id=str(uuid.uuid4()),
                name=name,
                currency=currency,
                created_at=_now(),
                next_member_no=1,
                next_expense_no=1,
                next_payment_no=1,
            )
            session.add(row)
            for member_name in member_names:
                self._insert_member(session, row, member_name)
            session.flush()
            return self._load_group(session, row)

    def get_group(self, group_id: str) -> Optional[Group]:
        """查群組與成員（成員依加入順序）。找不到回傳 None。"""
        with self._session() as session:
            row = session.get(GroupRow, group_id)
            return None if row is None else self._load_group(session, row)

    # ---------- 成員 ----------

    def add_member(self, group_id: str, name: str) -> Member:
        """新增成員，配發下一個 ID（刪掉的 ID 不會重複使用）。"""
        with self._session.begin() as session:
            group = self._lock_group(session, group_id)
            return self._insert_member(session, group, name)

    def delete_member(self, group_id: str, member_id: str) -> bool:
        """刪除成員，回傳是否真的有刪到。有支出或還款紀錄的成員會被外鍵擋下（IntegrityError）。"""
        with self._session.begin() as session:
            result = session.execute(
                delete(MemberRow).where(MemberRow.group_id == group_id, MemberRow.id == member_id)
            )
            return result.rowcount > 0

    def member_has_records(self, group_id: str, member_id: str) -> bool:
        """成員是否當過付款人、分攤者，或出現在還款紀錄裡（BR-07 用）。"""
        paid = exists().where(ExpenseRow.group_id == group_id, ExpenseRow.payer_id == member_id)
        shared = exists().where(ExpenseShareRow.group_id == group_id, ExpenseShareRow.member_id == member_id)
        in_payment = exists().where(
            PaymentRow.group_id == group_id,
            or_(PaymentRow.from_member_id == member_id, PaymentRow.to_member_id == member_id),
        )
        with self._session() as session:
            return bool(session.scalar(select(or_(paid, shared, in_payment))))

    # ---------- 支出 ----------

    def add_expense(
        self,
        group_id: str,
        *,
        description: str,
        payer_id: str,
        amount: int,
        split_type: str,
        shares: Dict[str, int],
    ) -> Expense:
        """新增支出與分攤明細，配發下一個 ID（e1、e2…）。shares 由 Service 算好傳進來。"""
        with self._session.begin() as session:
            group = self._lock_group(session, group_id)
            seq = group.next_expense_no
            group.next_expense_no += 1
            row = ExpenseRow(
                group_id=group_id,
                id=f"e{seq}",
                seq=seq,
                description=description,
                payer_id=payer_id,
                amount=amount,
                split_type=split_type,
                created_at=_now(),
            )
            session.add(row)
            session.flush()  # 先寫入支出，分攤明細的外鍵才找得到它
            self._insert_shares(session, group_id, row.id, shares)
            session.flush()
            return self._load_expenses(session, group_id, expense_id=row.id)[0]

    def get_expense(self, group_id: str, expense_id: str) -> Optional[Expense]:
        with self._session() as session:
            found = self._load_expenses(session, group_id, expense_id=expense_id)
            return found[0] if found else None

    def list_expenses(self, group_id: str) -> List[Expense]:
        """群組的所有支出，依建立順序。"""
        with self._session() as session:
            return self._load_expenses(session, group_id)

    def replace_expense(
        self,
        group_id: str,
        expense_id: str,
        *,
        description: str,
        payer_id: str,
        amount: int,
        split_type: str,
        shares: Dict[str, int],
    ) -> Optional[Expense]:
        """整筆取代支出內容與分攤明細（ID 與建立時間不變）。找不到回傳 None。"""
        with self._session.begin() as session:
            row = session.get(ExpenseRow, (group_id, expense_id), with_for_update=True)
            if row is None:
                return None
            row.description = description
            row.payer_id = payer_id
            row.amount = amount
            row.split_type = split_type
            session.execute(
                delete(ExpenseShareRow).where(
                    ExpenseShareRow.group_id == group_id, ExpenseShareRow.expense_id == expense_id
                )
            )
            self._insert_shares(session, group_id, expense_id, shares)
            session.flush()
            return self._load_expenses(session, group_id, expense_id=expense_id)[0]

    def delete_expense(self, group_id: str, expense_id: str) -> bool:
        """刪除支出（分攤明細會一起刪掉），回傳是否真的有刪到。"""
        with self._session.begin() as session:
            session.execute(
                delete(ExpenseShareRow).where(
                    ExpenseShareRow.group_id == group_id, ExpenseShareRow.expense_id == expense_id
                )
            )
            result = session.execute(
                delete(ExpenseRow).where(ExpenseRow.group_id == group_id, ExpenseRow.id == expense_id)
            )
            return result.rowcount > 0

    # ---------- 還款 ----------

    def add_payment(
        self, group_id: str, *, from_member_id: str, to_member_id: str, amount: int, note: Optional[str] = None
    ) -> Payment:
        """記錄一筆還款，配發下一個 ID（p1、p2…）。"""
        with self._session.begin() as session:
            group = self._lock_group(session, group_id)
            seq = group.next_payment_no
            group.next_payment_no += 1
            row = PaymentRow(
                group_id=group_id,
                id=f"p{seq}",
                seq=seq,
                from_member_id=from_member_id,
                to_member_id=to_member_id,
                amount=amount,
                note=note,
                created_at=_now(),
            )
            session.add(row)
            session.flush()
            return _to_payment(row)

    def list_payments(self, group_id: str) -> List[Payment]:
        """群組的所有還款紀錄，依建立順序。"""
        with self._session() as session:
            rows = session.scalars(
                select(PaymentRow).where(PaymentRow.group_id == group_id).order_by(PaymentRow.seq)
            )
            return [_to_payment(row) for row in rows]

    # ---------- 內部工具 ----------

    @staticmethod
    def _lock_group(session: Session, group_id: str) -> GroupRow:
        """讀群組並鎖住那一列（PostgreSQL 用 SELECT ... FOR UPDATE），避免兩個請求拿到同一個編號。"""
        group = session.get(GroupRow, group_id, with_for_update=True)
        if group is None:
            raise GroupNotFound(group_id)
        return group

    @staticmethod
    def _insert_member(session: Session, group: GroupRow, name: str) -> Member:
        seq = group.next_member_no
        group.next_member_no += 1
        row = MemberRow(group_id=group.id, id=f"m{seq}", seq=seq, name=name)
        session.add(row)
        session.flush()
        return Member(id=row.id, name=row.name)

    @staticmethod
    def _insert_shares(session: Session, group_id: str, expense_id: str, shares: Dict[str, int]) -> None:
        session.add_all(
            ExpenseShareRow(group_id=group_id, expense_id=expense_id, member_id=member_id, amount=amount)
            for member_id, amount in shares.items()
        )

    @staticmethod
    def _load_group(session: Session, row: GroupRow) -> Group:
        members = session.scalars(
            select(MemberRow).where(MemberRow.group_id == row.id).order_by(MemberRow.seq)
        )
        return Group(
            id=row.id,
            name=row.name,
            currency=row.currency,
            created_at=row.created_at,
            members={m.id: Member(id=m.id, name=m.name) for m in members},
        )

    @staticmethod
    def _load_expenses(session: Session, group_id: str, expense_id: Optional[str] = None) -> List[Expense]:
        """讀支出與分攤明細，只用兩次查詢（不會每筆支出各查一次）。"""
        expense_query = select(ExpenseRow).where(ExpenseRow.group_id == group_id).order_by(ExpenseRow.seq)
        share_query = (
            select(ExpenseShareRow.expense_id, ExpenseShareRow.member_id, ExpenseShareRow.amount)
            .join(
                MemberRow,
                (MemberRow.group_id == ExpenseShareRow.group_id) & (MemberRow.id == ExpenseShareRow.member_id),
            )
            .where(ExpenseShareRow.group_id == group_id)
            .order_by(MemberRow.seq)  # 分攤明細依成員加入順序
        )
        if expense_id is not None:
            expense_query = expense_query.where(ExpenseRow.id == expense_id)
            share_query = share_query.where(ExpenseShareRow.expense_id == expense_id)

        shares_by_expense: Dict[str, Dict[str, int]] = {}
        for share_expense_id, member_id, amount in session.execute(share_query):
            shares_by_expense.setdefault(share_expense_id, {})[member_id] = amount

        return [
            Expense(
                id=row.id,
                description=row.description,
                payer_id=row.payer_id,
                amount=row.amount,
                split_type=row.split_type,
                shares=shares_by_expense.get(row.id, {}),
                created_at=row.created_at,
            )
            for row in session.scalars(expense_query)
        ]


def _to_payment(row: PaymentRow) -> Payment:
    return Payment(
        id=row.id,
        from_member_id=row.from_member_id,
        to_member_id=row.to_member_id,
        amount=row.amount,
        note=row.note,
        created_at=row.created_at,
    )
