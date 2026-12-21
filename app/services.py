"""商業邏輯層（Service）：商業規則（BR-01 ~ BR-08）都在這裡檢查。"""

from typing import Dict, List, Tuple

from .errors import conflict, not_found, unprocessable
from .repository import Expense, Group, Member, Payment, SqlAlchemyRepository
from .schemas import MAX_MEMBERS, ExpenseIn, GroupCreate, PaymentIn, SplitType
from .settlement import SettlementResult, settle

CURRENCY = "TWD"  # BR-08：MVP 只支援單一幣別
MIN_MEMBERS_FOR_EXPENSE = 2  # BR-08：群組 2～30 人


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
    def __init__(self, repo: SqlAlchemyRepository) -> None:
        self.repo = repo

    # ---------- 群組 ----------

    def create_group(self, data: GroupCreate) -> Group:
        # 先檢查完全部成員才寫入，失敗時不會留下只建一半的群組
        if len(data.members) > MAX_MEMBERS:
            raise conflict("GROUP_FULL", f"每個群組最多 {MAX_MEMBERS} 人")
        seen = set()
        for name in data.members:
            if name in seen:
                raise conflict("DUPLICATE_MEMBER_NAME", f"群組裡已經有叫「{name}」的成員")
            seen.add(name)
        with self.repo.lock:
            return self.repo.create_group(data.name, CURRENCY, data.members)

    def get_group(self, group_id: str) -> Group:
        group = self.repo.get_group(group_id)
        if group is None:
            raise not_found("GROUP_NOT_FOUND", f"找不到群組 {group_id}")
        return group

    # ---------- 成員 ----------

    def add_member(self, group_id: str, name: str) -> Member:
        with self.repo.lock:
            group = self.get_group(group_id)
            if len(group.members) >= MAX_MEMBERS:
                raise conflict("GROUP_FULL", f"每個群組最多 {MAX_MEMBERS} 人")
            if any(member.name == name for member in group.members.values()):
                raise conflict("DUPLICATE_MEMBER_NAME", f"群組裡已經有叫「{name}」的成員")
            return self.repo.add_member(group_id, name)

    def remove_member(self, group_id: str, member_id: str) -> None:
        """BR-07：成員仍有相關支出或還款紀錄時，不可被移除。"""
        with self.repo.lock:
            group = self.get_group(group_id)
            if member_id not in group.members:
                raise not_found("MEMBER_NOT_FOUND", f"找不到成員 {member_id}")
            if self.repo.member_has_records(group_id, member_id):
                raise conflict("MEMBER_HAS_RECORDS", "這位成員還有相關的支出或還款紀錄，不能移除")
            self.repo.delete_member(group_id, member_id)

    # ---------- 支出 ----------

    def _build_shares(self, group: Group, data: ExpenseIn) -> Dict[str, int]:
        """檢查支出的商業規則，算出每位分攤者應付多少（依成員加入順序）。"""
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
            return split_equally(data.amount, ordered)

        share_inputs = data.shares or []
        self._check_members(group, [share.member_id for share in share_inputs])
        # BR-03：自訂金額時，各分攤金額加總必須等於支出金額
        total = sum(share.amount for share in share_inputs)
        if total != data.amount:
            raise unprocessable("SHARES_SUM_MISMATCH", f"分攤金額加總 {total} 不等於支出金額 {data.amount}")
        by_member = {share.member_id: share.amount for share in share_inputs}
        return {member_id: by_member[member_id] for member_id in join_order if member_id in by_member}

    @staticmethod
    def _check_members(group: Group, member_ids: List[str]) -> None:
        if len(set(member_ids)) != len(member_ids):
            raise unprocessable("DUPLICATE_PARTICIPANT", "分攤者不能重複")
        unknown = [member_id for member_id in member_ids if member_id not in group.members]
        if unknown:
            raise unprocessable("MEMBER_NOT_IN_GROUP", f"這些分攤者不是群組成員：{', '.join(unknown)}")

    @staticmethod
    def _expense_fields(data: ExpenseIn, shares: Dict[str, int]) -> dict:
        return {
            "description": data.description,
            "payer_id": data.payer_id,
            "amount": data.amount,
            "split_type": data.split_type.value,
            "shares": shares,
        }

    def create_expense(self, group_id: str, data: ExpenseIn) -> Expense:
        with self.repo.lock:
            group = self.get_group(group_id)
            # 先驗證成功才寫入（並配發 ID），避免失敗時浪費編號
            shares = self._build_shares(group, data)
            return self.repo.add_expense(group_id, **self._expense_fields(data, shares))

    def list_expenses(self, group_id: str) -> List[Expense]:
        self.get_group(group_id)
        return self.repo.list_expenses(group_id)

    def get_expense(self, group_id: str, expense_id: str) -> Expense:
        self.get_group(group_id)
        expense = self.repo.get_expense(group_id, expense_id)
        if expense is None:
            raise not_found("EXPENSE_NOT_FOUND", f"找不到支出 {expense_id}")
        return expense

    def update_expense(self, group_id: str, expense_id: str, data: ExpenseIn) -> Expense:
        with self.repo.lock:
            group = self.get_group(group_id)
            self.get_expense(group_id, expense_id)
            shares = self._build_shares(group, data)
            expense = self.repo.replace_expense(group_id, expense_id, **self._expense_fields(data, shares))
            if expense is None:
                raise not_found("EXPENSE_NOT_FOUND", f"找不到支出 {expense_id}")
            return expense

    def delete_expense(self, group_id: str, expense_id: str) -> None:
        with self.repo.lock:
            self.get_group(group_id)
            if not self.repo.delete_expense(group_id, expense_id):
                raise not_found("EXPENSE_NOT_FOUND", f"找不到支出 {expense_id}")

    # ---------- 還款 ----------

    def record_payment(self, group_id: str, data: PaymentIn) -> Payment:
        with self.repo.lock:
            group = self.get_group(group_id)
            for member_id in (data.from_member_id, data.to_member_id):
                if member_id not in group.members:
                    raise unprocessable("MEMBER_NOT_IN_GROUP", f"{member_id} 不是群組成員")
            if data.from_member_id == data.to_member_id:
                raise unprocessable("SAME_MEMBER", "不能自己還款給自己")
            return self.repo.add_payment(
                group_id,
                from_member_id=data.from_member_id,
                to_member_id=data.to_member_id,
                amount=data.amount,
                note=data.note,
            )

    def list_payments(self, group_id: str) -> List[Payment]:
        self.get_group(group_id)
        return self.repo.list_payments(group_id)

    # ---------- 淨額與結算 ----------

    def compute_balances(self, group_id: str) -> Tuple[Group, List[dict]]:
        """BR-05：淨額 = 已付支出 - 應付分攤 + 付出還款 - 收到還款。"""
        with self.repo.lock:
            group = self.get_group(group_id)
            rows = {
                member_id: {"member_id": member_id, "name": member.name, "paid": 0, "share": 0, "sent": 0, "received": 0}
                for member_id, member in group.members.items()
            }
            for expense in self.repo.list_expenses(group_id):
                rows[expense.payer_id]["paid"] += expense.amount
                for member_id, amount in expense.shares.items():
                    rows[member_id]["share"] += amount
            for payment in self.repo.list_payments(group_id):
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
