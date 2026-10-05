from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, status

from ..schemas import PaymentIn, PaymentOut
from ..services import SplitService
from .common import GroupId, get_service, payment_out

router = APIRouter(prefix="/groups/{group_id}/payments", tags=["還款 Payment"])


@router.post("", response_model=PaymentOut, status_code=status.HTTP_201_CREATED, summary="記錄還款（FR-07）")
def record_payment(data: PaymentIn, group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    return payment_out(service.record_payment(str(group_id), data))


@router.get("", response_model=List[PaymentOut], summary="列出還款紀錄（FR-08）")
def list_payments(group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    return [payment_out(p) for p in service.list_payments(str(group_id))]
