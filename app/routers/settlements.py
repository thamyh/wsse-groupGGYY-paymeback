from uuid import UUID

from fastapi import APIRouter, Depends

from ..schemas import BalanceOut, BalancesOut, CalculateIn, SettlementOut, TransferOut
from ..services import SplitService
from ..settlement import settle
from .common import GroupId, get_service

router = APIRouter()


@router.get(
    "/groups/{group_id}/balances",
    response_model=BalancesOut,
    tags=["淨額與結算 Balance & Settlement"],
    summary="每人淨額（FR-05）",
)
def get_balances(group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    group, rows = service.compute_balances(str(group_id))
    return BalancesOut(group_id=group.id, balances=[BalanceOut(**row) for row in rows])


@router.get(
    "/groups/{group_id}/settlement",
    response_model=SettlementOut,
    tags=["淨額與結算 Balance & Settlement"],
    summary="最少轉帳結算建議（FR-06）",
)
def get_settlement(group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    group, result = service.settlement(str(group_id))
    transfers = [
        TransferOut(
            from_=t.debtor,
            to=t.creditor,
            amount=t.amount,
            from_name=group.members[t.debtor].name,
            to_name=group.members[t.creditor].name,
        )
        for t in result.transfers
    ]
    return SettlementOut(
        group_id=group.id,
        algorithm=result.algorithm,
        transfer_count=len(transfers),
        transfers=transfers,
    )


@router.post(
    "/settlements/calculate",
    response_model=SettlementOut,
    response_model_exclude_none=True,
    tags=["淨額與結算 Balance & Settlement"],
    summary="直接輸入淨額計算結算，不儲存資料（FR-09）",
)
def calculate(data: CalculateIn):
    result = settle(dict(data.balances))
    transfers = [TransferOut(from_=t.debtor, to=t.creditor, amount=t.amount) for t in result.transfers]
    return SettlementOut(algorithm=result.algorithm, transfer_count=len(transfers), transfers=transfers)
