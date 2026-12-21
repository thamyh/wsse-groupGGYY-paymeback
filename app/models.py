"""資料表定義（SQLAlchemy ORM）。ERD 與欄位說明見 docs/database.md。

設計重點：
- 成員、支出、還款的 ID（m1、e1、p1）只在同一個群組內唯一，
  所以主鍵是 (group_id, id) 的複合主鍵，API 看到的 ID 直接存進資料庫。
- 外鍵也帶著 group_id，例如 expenses.(group_id, payer_id) → members.(group_id, id)，
  資料庫層就保證「付款人一定是同一個群組的成員」（BR-02）。
- seq 是群組內的流水號，用來排序（成員的 seq 就是加入順序，BR-04 平分尾差要用）。
- groups.next_*_no 記錄下一個要配發的編號，刪掉的 ID 不會被重複使用。
- users（登入帳號）和 members（群組成員）是分開的兩張表，members 沒有密碼欄位。
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, ForeignKeyConstraint, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .database import Base, UTCDateTime

ID =String(10)  # m1、e12、p3 這類群組內 ID
GROUP_ID = String(36)  # UUID 字串


class GroupRow(Base):
    __tablename__ = "groups"

    id: Mapped[str] = mapped_column(GROUP_ID, primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    currency: Mapped[str] = mapped_column(String(3), default="TWD")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    next_member_no: Mapped[int] = mapped_column(Integer, default=1)
    next_expense_no: Mapped[int] = mapped_column(Integer, default=1)
    next_payment_no: Mapped[int] = mapped_column(Integer, default=1)


class MemberRow(Base):
    __tablename__ = "members"
    __table_args__ = (
        UniqueConstraint("group_id", "name"),  # 同群組不能同名
        UniqueConstraint("group_id", "seq"),
    )

    group_id: Mapped[str] = mapped_column(GROUP_ID, ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(ID, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer)  # 加入順序
    name: Mapped[str] = mapped_column(String(50))


class ExpenseRow(Base):
    __tablename__ = "expenses"
    __table_args__ = (
        ForeignKeyConstraint(["group_id", "payer_id"], ["members.group_id", "members.id"]),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("split_type IN ('equal', 'custom')", name="split_type_valid"),
        UniqueConstraint("group_id", "seq"),
    )

    group_id: Mapped[str] = mapped_column(GROUP_ID, ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(ID, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(100))
    payer_id: Mapped[str] = mapped_column(ID)
    amount: Mapped[int] = mapped_column(Integer)
    split_type: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class ExpenseShareRow(Base):
    """一筆支出裡，每個分攤者應付多少（支出與成員的多對多關聯表）。"""

    __tablename__ = "expense_shares"
    __table_args__ = (
        ForeignKeyConstraint(
            ["group_id", "expense_id"], ["expenses.group_id", "expenses.id"], ondelete="CASCADE"
        ),
        ForeignKeyConstraint(["group_id", "member_id"], ["members.group_id", "members.id"]),
        # 平分時可能分到 0 元（例如 1 元 3 人分 → 1、0、0），所以允許 0
        CheckConstraint("amount >= 0", name="amount_not_negative"),
    )

    group_id: Mapped[str] = mapped_column(GROUP_ID, primary_key=True)
    expense_id: Mapped[str] = mapped_column(ID, primary_key=True)
    member_id: Mapped[str] = mapped_column(ID, primary_key=True)
    amount: Mapped[int] = mapped_column(Integer)


class PaymentRow(Base):
    __tablename__ = "payments"
    __table_args__ = (
        ForeignKeyConstraint(["group_id", "from_member_id"], ["members.group_id", "members.id"]),
        ForeignKeyConstraint(["group_id", "to_member_id"], ["members.group_id", "members.id"]),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("from_member_id <> to_member_id", name="not_self"),
        UniqueConstraint("group_id", "seq"),
    )

    group_id: Mapped[str] = mapped_column(GROUP_ID, ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True)
    id: Mapped[str] = mapped_column(ID, primary_key=True)
    seq: Mapped[int] = mapped_column(Integer)
    from_member_id: Mapped[str] = mapped_column(ID)
    to_member_id: Mapped[str] = mapped_column(ID)
    amount: Mapped[int] = mapped_column(Integer)
    note: Mapped[Optional[str]] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)


class UserRow(Base):
    """登入帳號（auth 用）。和分帳的 members 完全分開，目前兩者沒有關聯。"""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))  # 只存雜湊，不存明碼
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
