"""商業邏輯層（Service）：商業規則（BR-01 ~ BR-08）都在這裡檢查。"""

import uuid
from datetime import datetime, timezone
from typing import Dict, List, Tuple

from .errors import conflict, not_found, unprocessable
from .repository import Expense, Group, InMemoryRepository, Member, Payment
from .schemas import MAX_MEMBERS, ExpenseIn, GroupCreate, PaymentIn, SplitType
from .settlement import SettlementResult, settle

CURRENCY = "TWD"  # BR-08：MVP 只支援單一幣別
MIN_MEMBERS_FOR_EXPENSE = 2  # BR-08：群組 2～30 人


def _now() -> datetime:
    return datetime.now(timezone.utc)


def split_equally(amount: int, member_ids_in_join_order: List[str]) -> Dict[str, int]:
    """BR-04：平分除不盡時，尾差依成員加入順序每人多分 1 元。

    例：100 元 3 人 → 34、33、33
    """
    count = len(member_ids_in_join_order)
    base, remainder = divmod(amount, count)
    return {
        member_id: base + (1 if index < remainder else 0)
        for index, member_id in enumerate(member_ids_in_join_order)
    }


class SplitService:
    def __init__(self, repo: InMemoryRepository) -> None:
        self.repo = repo

    # ---------- 群組 ----------

    def create_group(self, data: GroupCreate) -> Group:
        with self.repo.lock:
            group = Group(id=str(uuid.uuid4()), name=data.name, currency=CURRENCY, created_at=_now())
            for name in data.members:
                self._add_member_to(group, name)
            self.repo.add_group(group)
            return group

    def get_group(self, group_id: str) -> Group:
        group = self.repo.get_group(group_id)
        if group is None:
            raise not_found("GROUP_NOT_FOUND", f"找不到群組 {group_id}")
        return group

    # ---------- 成員 ----------

    def add_member(self, group_id: str, name: str) -> Member:
        with self.repo.lock:
            group = self.get_group(group_id)
            return self._add_member_to(group, name)

    def _add_member_to(self, group: Group, name: str) -> Member:
        if len(group.members) >= MAX_MEMBERS:
            raise conflict("GROUP_FULL", f"每個群組最多 {MAX_MEMBERS} 人")
        if any(member.name == name for member in group.members.values()):
            raise conflict("DUPLICATE_MEMBER_NAME", f"群組裡已經有叫「{name}」的成員")
        member = Member(id=group.new_member_id(), name=name)
        group.members[member.id] = member
        return member

    def remove_member(self, group_id: str, member_id: str) -> None:
        """BR-07：成員仍有相關支出或還款紀錄時，不可被移除。"""
        with self.repo.lock:
            group = self.get_group(group_id)
            if member_id not in group.members:
                raise not_found("MEMBER_NOT_FOUND", f"找不到成員 {member_id}")
            involved = any(
                expense.payer_id == member_id or member_id in expense.shares
                for expense in group.expenses.values()
            ) or any(
                member_id in (payment.from_member_id, payment.to_member_id)
                for payment in group.payments.values()
            )
            if involved:
                raise conflict("MEMBER_HAS_RECORDS", "這位成員還有相關的支出或還款紀錄，不能移除")
            del group.members[member_id]

    # ---------- 支出 ----------

    def _build_expense(self, group: Group, expense_id: str, data: ExpenseIn, created_at: datetime) -> Expense:
        if len(group.members) < MIN_MEMBERS_FOR_EXPENSE:
            raise unprocessable("NOT_ENOUGH_MEMBERS", "群組至少要有 2 位成員才能記帳")
        # BR-02：付款人與分攤者都必須是群組成員
        if data.payer_id not in group.members:
            raise unprocessable("MEMBER_NOT_IN_GROUP", f"付款人 {data.payer_id} 不是群組成員")

        join_order = list(group.members.keys())
        if data.split_type == SplitType.equal:
            participant_ids = data.participant_ids or []
            self._check_members(group, participant_ids)
            ordered = [member_id for member_id in join_order if member_id in set(participant_ids)]
            shares = split_equally(data.amount, ordered)
        else:
            share_inputs = data.shares or []
            self._check_members(group, [share.member_id for share in share_inputs])
            # BR-03：自訂金額時，各分攤金額加總必須等於支出金額
            total = sum(share.amount for share in share_inputs)
            if total != data.amount:
                raise unprocessable(
                    "SHARES_SUM_MISMATCH", f"分攤金額加總 {total} 不等於支出金額 {data.amount}"
                )
            by_member = {share.member_id: share.amount for share in share_inputs}
            shares = {member_id: by_member[member_id] for member_id in join_order if member_id in by_member}

        return Expense(
            id=expense_id,
            description=data.description,
            payer_id=data.payer_id,
            amount=data.amount,
            split_type=data.split_type.value,
            shares=shares,
            created_at=created_at,
        )

    @staticmethod
    def _check_members(group: Group, member_ids: List[str]) -> None:
        if len(set(member_ids)) != len(member_ids):
            raise unprocessable("DUPLICATE_PARTICIPANT", "分攤者不能重複")
        unknown = [member_id for member_id in member_ids if member_id not in group.members]
        if unknown:
            raise unprocessable("MEMBER_NOT_IN_GROUP", f"這些分攤者不是群組成員：{', '.join(unknown)}")

    def create_expense(self, group_id: str, data: ExpenseIn) -> Expense:
        with self.repo.lock:
            group = self.get_group(group_id)
            # 先驗證成功才配發 ID，避免失敗時浪費編號
            expense = self._build_expense(group, "", data, _now())
            expense.id = group.new_expense_id()
            group.expenses[expense.id] = expense
            return expense

    def list_expenses(self, group_id: str) -> List[Expense]:
        return list(self.get_group(group_id).expenses.values())

    def get_expense(self, group_id: str, expense_id: str) -> Expense:
        group = self.get_group(group_id)
        expense = group.expenses.get(expense_id)
        if expense is None:
            raise not_found("EXPENSE_NOT_FOUND", f"找不到支出 {expense_id}")
        return expense

    def update_expense(self, group_id: str, expense_id: str, data: ExpenseIn) -> Expense:
        with self.repo.lock:
            group = self.get_group(group_id)
            old = self.get_expense(group_id, expense_id)
            expense = self._build_expense(group, expense_id, data, old.created_at)
            group.expenses[expense_id] = expense
            return expense

    def delete_expense(self, group_id: str, expense_id: str) -> None:
        with self.repo.lock:
            group = self.get_group(group_id)
            self.get_expense(group_id, expense_id)
            del group.expenses[expense_id]

    # ---------- 還款 ----------

    def record_payment(self, group_id: str, data: PaymentIn) -> Payment:
        with self.repo.lock:
            group = self.get_group(group_id)
            for member_id in (data.from_member_id, data.to_member_id):
                if member_id not in group.members:
                    raise unprocessable("MEMBER_NOT_IN_GROUP", f"{member_id} 不是群組成員")
            if data.from_member_id == data.to_member_id:
                raise unprocessable("SAME_MEMBER", "不能自己還款給自己")
            payment = Payment(
                id=group.new_payment_id(),
                from_member_id=data.from_member_id,
                to_member_id=data.to_member_id,
                amount=data.amount,
                note=data.note,
                created_at=_now(),
            )
            group.payments[payment.id] = payment
            return payment

    def list_payments(self, group_id: str) -> List[Payment]:
        return list(self.get_group(group_id).payments.values())

    # ---------- 淨額與結算 ----------

    def compute_balances(self, group_id: str) -> Tuple[Group, List[dict]]:
        """BR-05：淨額 = 已付支出 - 應付分攤 + 付出還款 - 收到還款。"""
        with self.repo.lock:
            group = self.get_group(group_id)
            rows = {
                member_id: {"member_id": member_id, "name": member.name, "paid": 0, "share": 0, "sent": 0, "received": 0}
                for member_id, member in group.members.items()
            }
            for expense in group.expenses.values():
                rows[expense.payer_id]["paid"] += expense.amount
                for member_id, amount in expense.shares.items():
                    rows[member_id]["share"] += amount
            for payment in group.payments.values():
                rows[payment.from_member_id]["sent"] += payment.amount
                rows[payment.to_member_id]["received"] += payment.amount
            for row in rows.values():
                row["net"] = row["paid"] - row["share"] + row["sent"] - row["received"]

            total = sum(row["net"] for row in rows.values())
            if total != 0:  # 不變量：群組淨額總和恆為 0，若違反代表程式有 bug
                raise RuntimeError(f"淨額總和不為 0（{total}），資料可能有誤")
            return group, list(rows.values())

    def settlement(self, group_id: str) -> Tuple[Group, SettlementResult]:
        group, rows = self.compute_balances(group_id)
        result = settle({row["member_id"]: row["net"] for row in rows})
        return group, result
