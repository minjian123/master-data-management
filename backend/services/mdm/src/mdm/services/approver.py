"""组织审批人解析只读服务（`mdm.mdm.approver-resolve`）。

只依据本域组织表解析候选用户 ID：岗位 / 部门 / 角色（组织链）/ 部门负责人 / 发起人主管；
用户存在性与启用状态由消费方（工作流）经平台用户只读出口过滤，本服务不跨库读用户表。
"""

from __future__ import annotations

from bms_core.core.concurrent import ConcurrentStableList, ConcurrentStableSet
from bms_core.core.exceptions import ParamError
from bms_core.core.objects import BaseFrameworkObject

from mdm.models.dept import STATUS_ENABLED, MdmDept
from mdm.models.post import MdmPost
from mdm.repositories.dept import DeptRepository
from mdm.repositories.post import PostRepository
from mdm.repositories.role_dept import RoleDeptRepository
from mdm.repositories.role_post import RolePostRepository
from mdm.repositories.user_dept import UserDeptRepository
from mdm.repositories.user_post import UserPostRepository
from mdm.schemas.approver import APPROVER_KINDS

__all__ = ["ApproverResolveService"]

_INITIATOR_MODES: ConcurrentStableSet[str] = ConcurrentStableSet({"primary", "all"})
"""发起人主管解析策略集合。"""


class ApproverResolveService(BaseFrameworkObject):
    """组织审批人候选解析服务（只读，不写库）。"""

    def __init__(
        self,
        *,
        depts: DeptRepository,
        posts: PostRepository,
        user_posts: UserPostRepository,
        user_depts: UserDeptRepository,
        role_posts: RolePostRepository,
        role_depts: RoleDeptRepository,
    ) -> None:
        """初始化。

        Args:
            depts: 部门仓储。
            posts: 岗位仓储。
            user_posts: 用户-岗位关联仓储。
            user_depts: 用户-部门关联仓储。
            role_posts: 角色-岗位分配仓储。
            role_depts: 角色-部门分配仓储。
        """
        self._depts = depts
        self._posts = posts
        self._user_posts = user_posts
        self._user_depts = user_depts
        self._role_posts = role_posts
        self._role_depts = role_depts

    async def resolve(
        self,
        *,
        kind: str,
        key: str,
        include_children: bool = False,
        mode: str = "primary",
    ) -> ConcurrentStableList[int]:
        """按主体类型解析候选用户 ID（去重升序）。

        Args:
            kind: 主体类型（`post` / `dept` / `role` / `dept-manager` / `initiator-manager`）。
            key: 主体键（岗位 ID 或编码 / 部门 ID 或编码 / 角色 ID / 发起人用户 ID）。
            include_children: 仅 `kind=dept`：是否含启用后代部门成员。
            mode: 仅 `kind=initiator-manager`：`primary` / `all`。

        Returns:
            ConcurrentStableList[int]: 去重升序候选用户 ID（不存在 / 停用 / 无负责人为空）。

        Raises:
            ParamError: 主体类型、键值或策略非法（10001）。
        """
        if kind not in APPROVER_KINDS:
            raise ParamError(f"审批人解析主体类型非法：{kind!r}")
        if kind == "post":
            return await self._resolve_post(key)
        if kind == "dept":
            return await self._resolve_dept(key, include_children=include_children)
        if kind == "role":
            return await self._resolve_role(key)
        if kind == "dept-manager":
            return await self._resolve_dept_manager(key)
        return await self._resolve_initiator_manager(key, mode)

    async def _resolve_post(self, key: str) -> ConcurrentStableList[int]:
        """岗位（ID 或编码）下启用岗位的用户。"""
        post = await self._find_post(key)
        if post is None or post.status != STATUS_ENABLED:
            return ConcurrentStableList()
        return await self._users_of_posts(ConcurrentStableList([int(post.id)]))

    async def _resolve_dept(self, key: str, *, include_children: bool) -> ConcurrentStableList[int]:
        """部门（ID 或编码）直属成员 / 含启用后代成员。"""
        dept = await self._find_dept(key)
        if dept is None or dept.status != STATUS_ENABLED:
            return ConcurrentStableList()
        dept_ids = ConcurrentStableList([int(dept.id)])
        if include_children:
            descendants = await self._depts.list_subtree(prefix=_subtree_prefix(dept))
            for child in descendants:
                if child.status == STATUS_ENABLED:
                    dept_ids.add(int(child.id))
        return await self._users_of_depts(dept_ids)

    async def _resolve_role(self, key: str) -> ConcurrentStableList[int]:
        """角色（整数 ID）经启用岗位 / 启用部门组织链关联的用户并集。"""
        if not key.isdigit() or int(key) <= 0:
            raise ParamError(f"审批人解析角色标识非法：{key!r}")
        role_id = int(key)
        post_links = await self._role_posts.list_by_role(role_id)
        post_ids = ConcurrentStableList(link.post_id for link in post_links)
        active_posts = ConcurrentStableList(
            int(post.id) for post in await self._posts.list_by_ids(post_ids) if post.status == STATUS_ENABLED
        )
        dept_links = await self._role_depts.list_by_role(role_id)
        dept_ids = ConcurrentStableList(link.dept_id for link in dept_links)
        active_depts = ConcurrentStableList(
            int(dept.id) for dept in await self._depts.list_by_ids(dept_ids) if dept.status == STATUS_ENABLED
        )
        seen = ConcurrentStableSet[int]()
        for user_id in await self._users_of_posts(active_posts):
            seen.add(user_id)
        for user_id in await self._users_of_depts(active_depts):
            seen.add(user_id)
        return ConcurrentStableList(sorted(seen))

    async def _resolve_dept_manager(self, key: str) -> ConcurrentStableList[int]:
        """启用部门负责人。"""
        dept = await self._find_dept(key)
        if dept is None or dept.status != STATUS_ENABLED or dept.leader_id is None:
            return ConcurrentStableList()
        return ConcurrentStableList([int(dept.leader_id)])

    async def _resolve_initiator_manager(self, key: str, mode: str) -> ConcurrentStableList[int]:
        """发起人主管：`primary` 主要部门沿父链向上首个负责人 / `all` 全部已分配启用部门负责人。"""
        if not key.isdigit() or int(key) <= 0:
            raise ParamError(f"审批人解析发起人标识非法：{key!r}")
        if mode not in _INITIATOR_MODES:
            raise ParamError(f"审批人解析主管策略非法：{mode!r}")
        user_id = int(key)
        links = await self._user_depts.list_by_user(user_id)
        if not links:
            return ConcurrentStableList()
        if mode == "all":
            seen_depts = ConcurrentStableSet[int]()
            for link in links:
                seen_depts.add(int(link.dept_id))
            found = ConcurrentStableSet[int]()
            for dept in await self._depts.list_by_ids(ConcurrentStableList(sorted(seen_depts))):
                if dept.status == STATUS_ENABLED and dept.leader_id is not None:
                    found.add(int(dept.leader_id))
            return ConcurrentStableList(sorted(found))
        primary_dept_ids = ConcurrentStableList(int(link.dept_id) for link in links if link.is_primary)
        start_dept_id = min(primary_dept_ids) if primary_dept_ids else min(int(link.dept_id) for link in links)
        return await self._upward_manager(start_dept_id)

    async def _upward_manager(self, dept_id: int) -> ConcurrentStableList[int]:
        """从部门起沿父链向上找首个启用且有负责人的部门。"""
        visited = ConcurrentStableSet[int]()
        current_id: int | None = dept_id
        while current_id is not None and current_id not in visited:
            visited.add(current_id)
            dept = await self._depts.get(current_id)
            if dept is None:
                return ConcurrentStableList()
            if dept.status == STATUS_ENABLED and dept.leader_id is not None:
                return ConcurrentStableList([int(dept.leader_id)])
            current_id = dept.parent_id
        return ConcurrentStableList()

    async def _find_post(self, key: str) -> MdmPost | None:
        """按岗位 ID（全数字优先）或编码定位岗位。"""
        if key.isdigit():
            post = await self._posts.get(int(key))
            if post is not None:
                return post
        return await self._posts.get_by_code(key)

    async def _find_dept(self, key: str) -> MdmDept | None:
        """按部门 ID（全数字优先）或编码定位部门。"""
        if key.isdigit():
            dept = await self._depts.get(int(key))
            if dept is not None:
                return dept
        return await self._depts.get_by_code(key)

    async def _users_of_posts(self, post_ids: ConcurrentStableList[int]) -> ConcurrentStableList[int]:
        """取一组岗位下关联用户（去重升序）。"""
        if not post_ids:
            return ConcurrentStableList()
        links = await self._user_posts.list_by_posts(post_ids)
        seen = ConcurrentStableSet[int]()
        for link in links:
            seen.add(int(link.user_id))
        return ConcurrentStableList(sorted(seen))

    async def _users_of_depts(self, dept_ids: ConcurrentStableList[int]) -> ConcurrentStableList[int]:
        """取一组部门下关联用户（去重升序）。"""
        if not dept_ids:
            return ConcurrentStableList()
        links = await self._user_depts.list_by_depts(dept_ids)
        seen = ConcurrentStableSet[int]()
        for link in links:
            seen.add(int(link.user_id))
        return ConcurrentStableList(sorted(seen))


def _subtree_prefix(dept: MdmDept) -> str:
    """取部门子树前缀（`{ancestors}{id}/`）。"""
    return f"{dept.ancestors}{dept.id}/"
