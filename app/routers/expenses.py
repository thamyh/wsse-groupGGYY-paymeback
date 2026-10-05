from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from ..schemas import ExpenseIn, ExpenseOut
from ..services import SplitService
from .common import GroupId, expense_out, get_service

router = APIRouter(prefix="/groups/{group_id}/expenses", tags=["支出 Expense"])


@router.post("", response_model=ExpenseOut, status_code=status.HTTP_201_CREATED, summary="新增支出（FR-03、FR-04）")
def create_expense(data: ExpenseIn, group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    return expense_out(service.create_expense(str(group_id), data))


@router.get("", response_model=List[ExpenseOut], summary="列出支出（FR-08）")
def list_expenses(group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    return [expense_out(e) for e in service.list_expenses(str(group_id))]


@router.get("/{expense_id}", response_model=ExpenseOut, summary="查詢單筆支出")
def get_expense(expense_id: str, group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    return expense_out(service.get_expense(str(group_id), expense_id))


@router.put("/{expense_id}", response_model=ExpenseOut, summary="修改支出（整筆取代）")
def update_expense(
    data: ExpenseIn, expense_id: str, group_id: UUID = GroupId, service: SplitService = Depends(get_service)
):
    return expense_out(service.update_expense(str(group_id), expense_id, data))


@router.delete("/{expense_id}", status_code=status.HTTP_204_NO_CONTENT, summary="刪除支出")
def delete_expense(expense_id: str, group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    service.delete_expense(str(group_id), expense_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
