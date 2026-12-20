"""组织审批人解析只读响应契约（`mdm.mdm.approver-resolve`）。"""

from typing import Annotated

from bms_core.core.concurrent import ConcurrentStableList
from bms_core.schemas.base import CONTRACT_COLLECTION, CONTRACT_STABLE_LIST, BaseSchema
from pydantic import Field

__all__ = ["APPROVER_KINDS", "ApproverResolveResult"]

APPROVER_KINDS: ConcurrentStableList[str] = ConcurrentStableList(
    ("post", "dept", "role", "dept-manager", "initiator-manager")
)
"""审批人解析主体类型集合（与工作流审批人来源取值映射对齐）。"""


class ApproverResolveResult(BaseSchema):
    """审批人候选用户解析结果（去重、按用户 ID 升序；不含联系方式等敏感字段）。"""

    user_ids: Annotated[ConcurrentStableList[int], CONTRACT_COLLECTION] = Field(
        default_factory=CONTRACT_STABLE_LIST,
        description="候选用户 ID 列表（去重升序）",
    )
