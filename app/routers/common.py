"""Router 共用：取得 Service、把資料物件轉成 API 輸出格式。"""

from fastapi import Path, Request

from ..repository import Expense, Group, Member, Payment
from ..schemas import ExpenseOut, GroupOut, MemberOut, PaymentOut, ShareOut
from ..services import SplitService

# 群組 ID 必須是 UUID（NFR：安全性，避免被猜到）
GroupId = Path(description="群組 ID（UUID）")


def get_service(request: Request) -> SplitService:
    return request.app.state.service


def member_out(member: Member) -> MemberOut:
    return MemberOut(id=member.id, name=member.name)


def group_out(group: Group) -> GroupOut:
    return GroupOut(
        id=group.id,
        name=group.name,
        currency=group.currency,
        members=[member_out(m) for m in group.members.values()],
        created_at=group.created_at,
    )


def expense_out(expense: Expense) -> ExpenseOut:
    return ExpenseOut(
        id=expense.id,
        description=expense.description,
        payer_id=expense.payer_id,
        amount=expense.amount,
        split_type=expense.split_type,
        shares=[ShareOut(member_id=k, amount=v) for k, v in expense.shares.items()],
        created_at=expense.created_at,
    )


def payment_out(payment: Payment) -> PaymentOut:
    return PaymentOut(
        id=payment.id,
        from_member_id=payment.from_member_id,
        to_member_id=payment.to_member_id,
        amount=payment.amount,
        note=payment.note,
        created_at=payment.created_at,
    )
