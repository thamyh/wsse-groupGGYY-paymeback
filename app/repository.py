"""資料存取層（Repository）——目前存在記憶體裡，伺服器重開資料就會清空。

之後到 Database 週次，只要換掉這一層（例如改成 SQLite / PostgreSQL），
Service 與 Router 不需要大改。
"""

import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Optional


@dataclass
class Member:
    id: str
    name: str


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


@dataclass
class Group:
    id: str
    name: str
    currency: str
    created_at: datetime
    members: Dict[str, Member] = field(default_factory=dict)  # dict 會保留加入順序
    expenses: Dict[str, Expense] = field(default_factory=dict)
    payments: Dict[str, Payment] = field(default_factory=dict)
    next_member_no: int = 1
    next_expense_no: int = 1
    next_payment_no: int = 1

    def new_member_id(self) -> str:
        member_id = f"m{self.next_member_no}"
        self.next_member_no += 1
        return member_id

    def new_expense_id(self) -> str:
        expense_id = f"e{self.next_expense_no}"
        self.next_expense_no += 1
        return expense_id

    def new_payment_id(self) -> str:
        payment_id = f"p{self.next_payment_no}"
        self.next_payment_no += 1
        return payment_id


class InMemoryRepository:
    def __init__(self) -> None:
        self._groups: Dict[str, Group] = {}
        # FastAPI 的同步端點會在多執行緒中執行，修改資料時要上鎖
        self.lock = threading.RLock()

    def add_group(self, group: Group) -> None:
        self._groups[group.id] = group

    def get_group(self, group_id: str) -> Optional[Group]:
        return self._groups.get(group_id)
