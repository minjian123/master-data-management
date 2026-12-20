"""组织主数据服务路由聚合：模块路由经服务级登记表统一挂到 `/api/v1`。

探针路由（`/healthz` `/readyz`）由共享应用基座统一挂载，不在此处登记。
01_02 登记部门 / 岗位 / 用户-岗位 / 角色-岗位 / 角色-部门五组管理面路由；
01_02 嵌套子任务 `02` 追加用户-部门分配路由（`/mdm/user-depts`，含主要部门置位）；
01_03 登记只读出口路由（组织数据源 / 名称回显 / 按用户解析角色，路径挂 `/mdm/data-source/*` 等）；
01_02 嵌套子任务 `03` 追加**内部写通道**（`/mdm/internal/*`，宿主编排用；07B `03_01` 起入站按
**能力分配**判定，不再按调用方白名单）。
"""

from bms_core.api.base import BaseRouter, mount_service_routers
from bms_core.core.concurrent import ConcurrentStableList
from bms_core.transaction.api import build_branch_router

from mdm.api import approver, dept, internal, open_read, post, role_dept, role_post, user_dept, user_post

api_router = mount_service_routers(
    ConcurrentStableList[BaseRouter](
        [
            dept.router,
            post.router,
            user_post.router,
            user_dept.router,
            role_post.router,
            role_dept.router,
            open_read.router,
            open_read.router_user_roles,
            approver.router,
            internal.router,
            # 跨服务事务参与端点（`/txn/branches*`；谁挂端点谁参与，嵌套子任务 `_03`）
            build_branch_router(),
        ]
    )
)
