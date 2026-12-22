"""组织审批人解析契约与部门负责人字段测试（Kiwi 3580）。

覆盖：能力声明与清单同值；部门负责人字段新建 / 修改 / 清空 / 树与只读出口回显；
统一只读解析服务五类 kind（岗位 / 部门 / 角色组织链 / 部门负责人 / 发起人主管）与过滤、
空结果、非法参数；路由鉴权（能力分配 + 业务域归属）与响应结构。
"""

# pyright: reportPrivateUsage=false, reportUnknownMemberType=false, reportUnknownArgumentType=false

from __future__ import annotations

import pytest
from bms_core.api.deps import get_uow
from bms_core.core.concurrent import (
    ConcurrentStableDict,
    ConcurrentStableFrozenList,
    ConcurrentStableList,
)
from bms_core.core.exceptions import AuthError, ParamError
from bms_core.oauth.token import TOKEN_AUDIENCE_SERVICE
from bms_core.oauth.verify import BaseTokenVerifier, VerifiedToken, get_token_verifier
from bms_core.registry.products import local_manifest_paths, parse_manifest_text
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from mdm.capabilities import CAPABILITY_MDM_APPROVER_RESOLVE, MDM_CAPABILITIES
from mdm.repositories.dept import DeptRepository
from mdm.repositories.post import PostRepository
from mdm.repositories.role_dept import RoleDeptRepository
from mdm.repositories.role_post import RolePostRepository
from mdm.repositories.user_dept import UserDeptRepository
from mdm.repositories.user_post import UserPostRepository
from mdm.services.approver import ApproverResolveService
from tests_support import mdm_env
from tests_support.grants import StaticGrantSource

pytestmark = pytest.mark.kiwi_id(3580)

_API = "/api/v1/mdm/approver-resolve"
"""审批人解析只读端点路径。"""


def _resolver(session: AsyncSession) -> ApproverResolveService:
    """按给定会话组装解析服务。

    Args:
        session: 请求级会话。

    Returns:
        ApproverResolveService: 解析服务实例。
    """
    return ApproverResolveService(
        depts=DeptRepository(session),
        posts=PostRepository(session),
        user_posts=UserPostRepository(session),
        user_depts=UserDeptRepository(session),
        role_posts=RolePostRepository(session),
        role_depts=RoleDeptRepository(session),
    )


async def _seed_org(session: AsyncSession) -> ConcurrentStableDict[str, int]:
    """造组织数据（部门 / 岗位 / 负责人 / 用户-部门 / 角色分配），返回关键主键。

    Args:
        session: 请求级会话。

    Returns:
        ConcurrentStableDict[str, int]: 关键主键集合。
    """
    key = await mdm_env.seed_mdm_tree(session)
    uow = mdm_env.make_uow(session)
    outbox = mdm_env.make_outbox()
    depts = mdm_env.make_dept_service(session, uow, outbox)
    await depts.update_dept(dept_id=key["root"], leader_id=7001, leader_provided=True)
    await mdm_env.commit(session)
    await depts.update_dept(dept_id=key["child"], leader_id=7002, leader_provided=True)
    await mdm_env.commit(session)
    await depts.update_dept(dept_id=key["other"], leader_id=7003, leader_provided=True)
    await mdm_env.commit(session)
    no_leader = await depts.create_dept(code="rd-noleader", name="无负责人组", parent_id=key["root"], sort=3)
    key.set("no_leader", int(no_leader.id))
    await mdm_env.commit(session)

    user_depts = mdm_env.make_user_dept_service(session, uow, outbox)
    await user_depts.assign_user_depts(user_id=2001, dept_ids=ConcurrentStableList([key["child"]]))
    await mdm_env.commit(session)
    await user_depts.assign_user_depts(user_id=2002, dept_ids=ConcurrentStableList([key["root"]]))
    await mdm_env.commit(session)
    await user_depts.assign_user_depts(user_id=3001, dept_ids=ConcurrentStableList([key["other"]]))
    await mdm_env.commit(session)
    await user_depts.assign_user_depts(user_id=4001, dept_ids=ConcurrentStableList([key["root"], key["other"]]))
    await mdm_env.commit(session)
    await user_depts.set_primary_dept(user_id=4001, dept_id=key["other"])
    await mdm_env.commit(session)
    await user_depts.assign_user_depts(user_id=5001, dept_ids=ConcurrentStableList([key["no_leader"]]))
    await mdm_env.commit(session)

    role_posts = mdm_env.make_role_post_service(session, uow, outbox)
    await role_posts.assign_role_posts(role_id=9001, post_ids=ConcurrentStableList([key["lead"], key["eng"]]))
    await mdm_env.commit(session)
    role_depts = mdm_env.make_role_dept_service(session, uow, outbox)
    await role_depts.assign_role_depts(role_id=9001, dept_ids=ConcurrentStableList([key["other"]]))
    await mdm_env.commit(session)
    return key


def test_capability_declared_and_manifest_matches() -> None:
    """能力常量纳入 MDM_CAPABILITIES；清单声明 kind/path/消费方与常量同值。"""
    assert CAPABILITY_MDM_APPROVER_RESOLVE in MDM_CAPABILITIES
    paths = local_manifest_paths()
    assert paths
    collaboration_by_name = {
        record.name: record
        for path in paths
        for record in parse_manifest_text(path.read_text(encoding="utf-8"), source=str(path)).collaborations
    }
    declared = collaboration_by_name[CAPABILITY_MDM_APPROVER_RESOLVE]
    assert declared.kind == "read"
    assert declared.path == _API
    assert "workflow" in declared.default_consumers


async def test_department_leader_field_lifecycle() -> None:
    """部门负责人：新建设置、未传不改、显式设置 / 清空、树与只读端口回显。"""
    session, engine = await mdm_env.make_session()
    try:
        uow = mdm_env.make_uow(session)
        outbox = mdm_env.make_outbox()
        depts = mdm_env.make_dept_service(session, uow, outbox)
        created = await depts.create_dept(code="rd", name="研发中心", parent_id=None, sort=1, leader_id=6001)
        dept_id = int(created.id)
        assert created.leader_id == 6001
        await mdm_env.commit(session)

        kept = await depts.update_dept(dept_id=dept_id, name="研发中心2")
        assert kept.leader_id == 6001
        await mdm_env.commit(session)

        changed = await depts.update_dept(dept_id=dept_id, leader_id=6002, leader_provided=True)
        assert changed.leader_id == 6002
        await mdm_env.commit(session)

        tree = await depts.list_tree()
        assert tree[0].leader_id == 6002
        source = mdm_env.make_data_source(session)
        read_tree = await source.dept_tree()
        assert read_tree[0].leader_id == 6002
        await mdm_env.commit(session)

        cleared = await depts.update_dept(dept_id=dept_id, leader_id=None, leader_provided=True)
        assert cleared.leader_id is None
        await mdm_env.commit(session)
    finally:
        await engine.dispose()


async def test_approver_resolve_post_dept_and_managers() -> None:
    """岗位 / 部门（直属与子树）/ 部门负责人 / 发起人主管（primary 父链回落与 all 并集）。"""
    session, engine = await mdm_env.make_session()
    try:
        key = await _seed_org(session)
        service = _resolver(session)
        assert list(await service.resolve(kind="post", key="999999999")) == []
        assert list(await service.resolve(kind="dept", key="999999999")) == []
        assert list(await service._upward_manager(999999999)) == []
        await mdm_env.commit(session)
        uow = mdm_env.make_uow(session)
        outbox = mdm_env.make_outbox()
        depts = mdm_env.make_dept_service(session, uow, outbox)
        orphan = await depts.create_dept(code="rd-alone", name="无负责人顶层", parent_id=None, sort=2)
        assert list(await service._upward_manager(int(orphan.id))) == []
        await mdm_env.commit(session)

        assert list(await service.resolve(kind="post", key=str(key["lead"]))) == [2001]
        assert list(await service.resolve(kind="post", key="dev")) == [2002]
        assert list(await service.resolve(kind="post", key="not-exist")) == []
        await mdm_env.commit(session)

        assert list(await service.resolve(kind="dept", key=str(key["root"]))) == [2002, 4001]
        assert list(await service.resolve(kind="dept", key="rd", include_children=True)) == [2001, 2002, 4001, 5001]
        assert list(await service.resolve(kind="dept", key="rd", include_children=False)) == [2002, 4001]
        assert list(await service.resolve(kind="dept", key="missing")) == []
        await mdm_env.commit(session)

        assert list(await service.resolve(kind="dept-manager", key=str(key["root"]))) == [7001]
        assert list(await service.resolve(kind="dept-manager", key="rd-platform")) == [7002]
        assert list(await service.resolve(kind="dept-manager", key=str(key["no_leader"]))) == []
        assert list(await service.resolve(kind="dept-manager", key="missing")) == []
        await mdm_env.commit(session)

        assert list(await service.resolve(kind="initiator-manager", key="4001", mode="primary")) == [7003]
        assert list(await service.resolve(kind="initiator-manager", key="4001", mode="all")) == [7001, 7003]
        assert list(await service.resolve(kind="initiator-manager", key="5001", mode="primary")) == [7001]
        assert list(await service.resolve(kind="initiator-manager", key="5001", mode="all")) == []
        assert list(await service.resolve(kind="initiator-manager", key="2001", mode="primary")) == [7002]
        assert list(await service.resolve(kind="initiator-manager", key="2002", mode="primary")) == [7001]
        assert list(await service.resolve(kind="initiator-manager", key="3001", mode="all")) == [7003]
        assert list(await service.resolve(kind="initiator-manager", key="9999", mode="primary")) == []
        await mdm_env.commit(session)
    finally:
        await engine.dispose()


async def test_approver_resolve_role_and_disabled_filters() -> None:
    """角色解析组织链并集；停用岗位 / 停用部门 / 停用目标部门过滤为空。"""
    session, engine = await mdm_env.make_session()
    try:
        key = await _seed_org(session)
        service = _resolver(session)
        assert list(await service.resolve(kind="role", key="9001")) == [2001, 2002, 3001, 4001]
        assert list(await service.resolve(kind="role", key="9999")) == []
        await mdm_env.commit(session)

        uow = mdm_env.make_uow(session)
        outbox = mdm_env.make_outbox()
        posts = mdm_env.make_post_service(session, uow, outbox)
        await posts.update_post(post_id=key["eng"], status="disabled")
        await mdm_env.commit(session)
        await posts.update_post(post_id=key["lead"], status="disabled")
        await mdm_env.commit(session)
        assert list(await service.resolve(kind="role", key="9001")) == [3001, 4001]
        assert list(await service.resolve(kind="post", key=str(key["lead"]))) == []
        await mdm_env.commit(session)

        depts = mdm_env.make_dept_service(session, uow, outbox)
        await depts.update_dept(dept_id=key["other"], status="disabled")
        await mdm_env.commit(session)
        await depts.update_dept(dept_id=key["no_leader"], status="disabled")
        await mdm_env.commit(session)
        assert list(await service.resolve(kind="dept", key=str(key["root"]), include_children=True)) == [
            2001,
            2002,
            4001,
        ]
        await mdm_env.commit(session)
        await depts.update_dept(dept_id=key["root"], status="disabled")
        await mdm_env.commit(session)
        assert list(await service.resolve(kind="role", key="9001")) == []
        assert list(await service.resolve(kind="dept", key=str(key["root"]))) == []
        assert list(await service.resolve(kind="dept", key=str(key["root"]), include_children=True)) == []
        assert list(await service.resolve(kind="dept-manager", key=str(key["root"]))) == []
        assert list(await service.resolve(kind="dept-manager", key=str(key["other"]))) == []
        await mdm_env.commit(session)
    finally:
        await engine.dispose()


async def test_approver_resolve_invalid_arguments() -> None:
    """非法 kind / 角色键 / 发起人键 / 主管策略均参数错误（10001）。"""
    session, engine = await mdm_env.make_session()
    try:
        service = _resolver(session)
        for kind, key_value, mode in (
            ("unknown", "1", "primary"),
            ("role", "abc", "primary"),
            ("role", "0", "primary"),
            ("initiator-manager", "abc", "primary"),
            ("initiator-manager", "0", "primary"),
            ("initiator-manager", "1", "bad"),
        ):
            with pytest.raises(ParamError):
                await service.resolve(kind=kind, key=key_value, mode=mode)
    finally:
        await engine.dispose()


class _VerifierStub(BaseTokenVerifier):
    """令牌校验替身：按注入服务标识与业务域声明返回（其余受众拒绝）。"""

    plugin_name: str = "approver_resolve_verifier_stub"

    def __init__(
        self,
        *,
        service: str | None = None,
        domains: ConcurrentStableFrozenList[str] | None = None,
    ) -> None:
        self._service = service
        self._domains: ConcurrentStableFrozenList[str] = ConcurrentStableFrozenList() if domains is None else domains

    async def verify(self, token: str, *, audience: str) -> VerifiedToken:
        del token
        if audience == TOKEN_AUDIENCE_SERVICE and self._service is not None:
            return VerifiedToken(
                subject="workflow",
                service=self._service,
                audience=ConcurrentStableFrozenList((audience,)),
                domains=self._domains,
            )
        raise AuthError("用户令牌不可用（替身）")


async def test_verifier_stub_rejects_other_audience() -> None:
    """令牌校验替身仅放行服务令牌受众；用户令牌受众抛鉴权错误（覆盖替身失败分支）。"""
    with pytest.raises(AuthError):
        await _VerifierStub(service="workflow").verify("stub-token", audience="user")


async def _api_session(service_app: FastAPI, session: AsyncSession) -> None:
    """装配请求级会话依赖覆写。

    Args:
        service_app: 应用实例。
        session: 请求级会话。
    """
    service_app.dependency_overrides[get_uow] = lambda: mdm_env.make_uow(session)


async def test_approver_resolve_api_capability_contract(
    service_app: FastAPI, client: AsyncClient, grant_source: StaticGrantSource
) -> None:
    """API：能力分配 + 业务域声明放行；无令牌 401；无分配 / 网关 / 缺域 403；非法参数 10001。"""
    session, engine = await mdm_env.make_session()
    try:
        key = await _seed_org(session)
        await _api_session(service_app, session)
        grant_source.grant(CAPABILITY_MDM_APPROVER_RESOLVE, consumer="workflow")
        service_app.dependency_overrides[get_token_verifier] = lambda: _VerifierStub(
            service="workflow", domains=ConcurrentStableFrozenList(("mdm",))
        )
        headers = {"Authorization": "Bearer stub-token"}

        ok = await client.get(_API, params={"kind": "post", "key": str(key["lead"])}, headers=headers)
        assert ok.status_code == 200
        assert ok.json()["code"] == 0
        assert ok.json()["data"] == {"user_ids": [2001]}
        await mdm_env.commit(session)

        no_auth = await client.get(_API, params={"kind": "post", "key": "dev"})
        assert no_auth.status_code == 401 and no_auth.json()["code"] == 20001

        bad_param = await client.get(_API, params={"kind": "dept", "key": "missing"}, headers=headers)
        assert bad_param.status_code == 200 and bad_param.json()["data"] == {"user_ids": []}

        illegal = await client.get(_API, params={"kind": "unknown", "key": "x"}, headers=headers)
        assert illegal.status_code == 200 and illegal.json()["code"] == 10001

        grant_source.revoke(CAPABILITY_MDM_APPROVER_RESOLVE, consumer="workflow")
        denied = await client.get(_API, params={"kind": "post", "key": "dev"}, headers=headers)
        assert denied.status_code == 403 and denied.json()["code"] == 30001

        service_app.dependency_overrides[get_token_verifier] = lambda: _VerifierStub(
            service="gateway", domains=ConcurrentStableFrozenList(("mdm",))
        )
        gateway = await client.get(
            _API,
            params={"kind": "post", "key": "dev"},
            headers={"Authorization": "Bearer gateway-token"},
        )
        assert gateway.status_code == 403 and gateway.json()["code"] == 30001

        grant_source.grant(CAPABILITY_MDM_APPROVER_RESOLVE, consumer="workflow")
        service_app.dependency_overrides[get_token_verifier] = lambda: _VerifierStub(
            service="workflow", domains=ConcurrentStableFrozenList()
        )
        no_domain = await client.get(_API, params={"kind": "post", "key": "dev"}, headers=headers)
        assert no_domain.status_code == 403 and no_domain.json()["code"] == 30001

        service_app.dependency_overrides[get_token_verifier] = lambda: _VerifierStub(service="")
        no_service = await client.get(_API, params={"kind": "post", "key": "dev"}, headers=headers)
        assert no_service.status_code == 401 and no_service.json()["code"] == 20001
    finally:
        service_app.dependency_overrides.clear()
        await engine.dispose()
