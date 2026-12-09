"""mdm 默认组织数据种子（07B `02_07`）：在产品自己的进程与库里写**本产品数据**。

- **执行归属**：种子声明 `service = "mdm"`、`db_key = "tenant_{tenant}"`——库键归属单元就是 mdm
  自己，故在 mdm 进程内由 XA 分支执行（写平台库的种子不归产品，改由平台通用种子按声明落地）。
- **入口契约**：沿用基座分支处理器范式 `async def entry(session, args) -> None`——会话由执行器传入
  且**已绑定 XA 分支连接**，写入自动并入分支事务，本模块**不自行 commit**。
- **写入内容**：根部门一条（`mdm_dept`：`code=ROOT` / `name=总部` / 无上级 / `ancestors=/`），
  为组织树提供根节点（子部门与岗位归属都需要它）。
- **幂等**：按 `code` 判存——存在且同值跳过，存在且异值抛 `ParamError`（由编排器事务前预检提前拦截）。
"""

from bms_core.core.concurrent import ConcurrentStableDict, ConcurrentStableFrozenDict, ConcurrentStableList
from bms_core.core.exceptions import ParamError
from bms_core.db.session import DbSession
from bms_core.tenant.seed.contract import ExpectedRow
from sqlalchemy import select

from mdm.models.dept import DEPT_FORM_KEY, ROOT_ANCESTORS, STATUS_ENABLED, MdmDept

__all__ = ["ROOT_DEPT_CODE", "ROOT_DEPT_NAME", "expected_rows", "seed_default_org"]

ROOT_DEPT_CODE = "ROOT"
"""根部门编码（租户内唯一）。"""

ROOT_DEPT_NAME = "总部"
"""根部门名称。"""


def expected_rows() -> ConcurrentStableList[ExpectedRow]:
    """根部门的期望行（冲突预检用；纯函数，只读模块常量）。

    Returns:
        ConcurrentStableList[ExpectedRow]: 期望行（根部门一条）。
    """
    return ConcurrentStableList(
        (
            ExpectedRow(
                table="mdm_dept",
                key=ConcurrentStableFrozenDict({"code": ROOT_DEPT_CODE}),
                values=ConcurrentStableFrozenDict({"name": ROOT_DEPT_NAME}),
            ),
        )
    )


async def seed_default_org(session: DbSession, args: ConcurrentStableDict[str, object]) -> None:
    """默认组织数据种子（在 XA 分支事务内执行）。

    Args:
        session: 已绑定 XA 分支连接的会话（写入自动并入分支事务）。
        args: 分支参数（本种子不消费）。

    Raises:
        ParamError: 根部门编码已存在且名称不同（声明与库中数据不一致）。
    """
    del args
    dept = (
        await session.execute(select(MdmDept).where(MdmDept.code == ROOT_DEPT_CODE, MdmDept.deleted_at.is_(None)))
    ).scalar_one_or_none()
    if dept is None:
        session.add(
            MdmDept(
                form_key=DEPT_FORM_KEY,
                code=ROOT_DEPT_CODE,
                parent_id=None,
                ancestors=ROOT_ANCESTORS,
                name=ROOT_DEPT_NAME,
                sort=0,
                status=STATUS_ENABLED,
            )
        )
        await session.flush()
    elif dept.name != ROOT_DEPT_NAME:
        raise ParamError(f"根部门 {ROOT_DEPT_CODE} 已存在且名称不同（现有 {dept.name!r} / 期望 {ROOT_DEPT_NAME!r}）")
