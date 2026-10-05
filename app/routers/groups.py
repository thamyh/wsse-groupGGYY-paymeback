from typing import List
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status

from ..schemas import GroupCreate, GroupOut, MemberCreate, MemberOut
from ..services import SplitService
from .common import GroupId, get_service, group_out, member_out

router = APIRouter(prefix="/groups")


@router.post("", response_model=GroupOut, status_code=status.HTTP_201_CREATED, tags=["群組 Group"], summary="建立群組（FR-01）")
def create_group(data: GroupCreate, service: SplitService = Depends(get_service)):
    return group_out(service.create_group(data))


@router.get("/{group_id}", response_model=GroupOut, tags=["群組 Group"], summary="查詢群組與成員")
def get_group(group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    return group_out(service.get_group(str(group_id)))


@router.get("/{group_id}/members", response_model=List[MemberOut], tags=["成員 Member"], summary="列出成員（FR-02）")
def list_members(group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    group = service.get_group(str(group_id))
    return [member_out(m) for m in group.members.values()]


@router.post(
    "/{group_id}/members",
    response_model=MemberOut,
    status_code=status.HTTP_201_CREATED,
    tags=["成員 Member"],
    summary="新增成員（FR-02）",
)
def add_member(data: MemberCreate, group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    return member_out(service.add_member(str(group_id), data.name))


@router.delete(
    "/{group_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["成員 Member"],
    summary="移除成員（BR-07：有紀錄的成員不可移除）",
)
def remove_member(member_id: str, group_id: UUID = GroupId, service: SplitService = Depends(get_service)):
    service.remove_member(str(group_id), member_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
