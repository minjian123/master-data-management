"""组织审批人解析只读路由（`/api/v1/mdm/approver-resolve`）。

- 单端点对应能力 `mdm.mdm.approver-resolve`（入站按能力分配 + 业务域归属判定，`require_capability`）；
- 仅返回候选用户 ID（去重升序），不含联系方式等敏感字段，故不接数据范围与脱敏上下文；
- 入参非法统一 `ParamError(10001)`；对象不存在 / 停用 / 无负责人返回空 `user_ids`。
"""

from typing import Annotated, cast

from bms_core.api.base import BaseRouter
from bms_core.api.capability import require_capability
from bms_core.api.deps import get_uow
from bms_core.db.session import DbSession
from bms_core.db.unit_of_work import UnitOfWork
from bms_core.schemas.common import ApiResponse
from fastapi import Depends, Query

from mdm.capabilities import CAPABILITY_MDM_APPROVER_RESOLVE
from mdm.repositories.dept import DeptRepository
from mdm.repositories.post import PostRepository
from mdm.repositories.role_dept import RoleDeptRepository
from mdm.repositories.role_post import RolePostRepository
from mdm.repositories.user_dept import UserDeptRepository
from mdm.repositories.user_post import UserPostRepository
from mdm.schemas.approver import ApproverResolveResult
from mdm.services.approver import ApproverResolveService

__all__ = ["router"]

router = BaseRouter(
    key="mdm_approver",
    prefix="/mdm",
    tags=["mdm-approver"],
    dependencies=[Depends(require_capability(CAPABILITY_MDM_APPROVER_RESOLVE))],
)
"""审批人解析只读路由组（能力分配鉴权）。"""

UowDep = Annotated[UnitOfWork, Depends(get_uow)]


def _service(uow: UnitOfWork) -> ApproverResolveService:
    """按请求级会话组装解析服务。"""
    session = cast("DbSession", uow.session)
    return ApproverResolveService(
        depts=DeptRepository(session),
        posts=PostRepository(session),
        user_posts=UserPostRepository(session),
        user_depts=UserDeptRepository(session),
        role_posts=RolePostRepository(session),
        role_depts=RoleDeptRepository(session),
    )


@router.get("/approver-resolve")
async def resolve_approvers(
    uow: UowDep,
    kind: Annotated[
        str,
        Query(
            min_length=1,
            max_length=32,
            description="主体类型（post/dept/role/dept-manager/initiator-manager）",
        ),
    ],
    key: Annotated[
        str,
        Query(
            min_length=1,
            max_length=255,
            description="主体键（岗位/部门 ID 或编码、角色 ID、发起人用户 ID）",
        ),
    ],
    include_children: Annotated[bool, Query(description="仅 dept：是否含启用后代部门成员")] = False,
    mode: Annotated[
        str,
        Query(min_length=1, max_length=16, description="仅 initiator-manager：primary / all"),
    ] = "primary",
) -> ApiResponse[ApproverResolveResult]:
    """解析组织主体候选用户 ID（去重升序）。

    Args:
        uow: 请求级工作单元。
        kind: 主体类型。
        key: 主体键。
        include_children: 仅 `dept` 生效。
        mode: 仅 `initiator-manager` 生效。

    Returns:
        ApiResponse[ApproverResolveResult]: 候选用户 ID 列表。
    """
    service = _service(uow)
    user_ids = await service.resolve(kind=kind, key=key, include_children=include_children, mode=mode)
    return ApiResponse.ok(ApproverResolveResult(user_ids=user_ids))
