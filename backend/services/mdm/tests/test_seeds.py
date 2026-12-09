"""mdm 默认组织数据种子（07B `02_07`）：根部门一条，写本产品租户库。

**断言面**：入口签名符合基座分支处理器范式（`async def entry(session, args) -> None`）；
按自然键（`code`）幂等；已存在且名称不同 → 抛 `ParamError`（不静默覆盖）；
`expected_rows()` 为纯函数（供平台编排器事务前冲突预检）；写入的根部门形态（无上级 / 祖先路径 `/`）。
"""

from pathlib import Path
from typing import cast

import pytest
from bms_core.core.concurrent import ConcurrentStableDict, ConcurrentStableFrozenDict, ConcurrentStableFrozenList
from bms_core.core.exceptions import ParamError
from bms_core.models.base import Base
from bms_core.tenant.seed.contract import ExpectedRow
from sqlalchemy import Table, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from mdm.models.dept import ROOT_ANCESTORS, MdmDept
from mdm.seeds import seed_default_org
from mdm.seeds.org import ROOT_DEPT_CODE, ROOT_DEPT_NAME, expected_rows

pytestmark = [
    pytest.mark.kiwi_id(3517),
    pytest.mark.no_shared_db,
    pytest.mark.own_db(
        "被测对象是**组织种子编排本身**（`seed_default_org` 首次写入 / 幂等重跑 / 期望行覆盖校验），"
        "需要在空库上比对「新增 / 跳过」计数；共享库恒已播种"
    ),
]

_TABLES: ConcurrentStableFrozenList[Table] = ConcurrentStableFrozenList((cast("Table", MdmDept.__table__),))
"""种子涉及的表（`mdm_dept`，归本产品租户库）。"""


async def _session(tmp_path: Path) -> tuple[AsyncSession, object]:
    """建临时库并返回会话与引擎。

    Args:
        tmp_path: 临时目录。

    Returns:
        tuple[AsyncSession, object]: （会话, 引擎）。
    """
    url = f"sqlite+aiosqlite:///{tmp_path / 'mdm.db'}"
    engine = create_async_engine(url)
    async with engine.begin() as connection:
        await connection.run_sync(lambda conn: Base.metadata.create_all(conn, tables=_TABLES))
    return async_sessionmaker(engine, expire_on_commit=False)(), engine


async def _count(session: AsyncSession) -> int:
    """统计 `mdm_dept` 行数。

    Args:
        session: 会话。

    Returns:
        int: 行数。
    """
    return len((await session.execute(select(cast("Table", MdmDept.__table__)))).all())


def test_expected_rows_is_pure_function() -> None:
    """`expected_rows()` 返回根部门期望行，连续两次调用一致（纯函数，不连库）。"""
    first = expected_rows()
    second = expected_rows()
    assert list(first) == list(second)
    assert len(first) == 1
    row: ExpectedRow = first[0]
    assert row.table == "mdm_dept"
    assert row.key == ConcurrentStableFrozenDict({"code": ROOT_DEPT_CODE})
    assert row.values == ConcurrentStableFrozenDict({"name": ROOT_DEPT_NAME})


async def test_seed_default_org_writes_root_dept(tmp_path: Path) -> None:
    """首次播种：写根部门一条（无上级、祖先路径 `/`）。"""
    session, engine = await _session(tmp_path)
    try:
        await seed_default_org(session, ConcurrentStableDict())
        await session.commit()
        assert await _count(session) == 1
        dept = (await session.execute(select(MdmDept))).scalar_one()
        assert dept.code == ROOT_DEPT_CODE
        assert dept.name == ROOT_DEPT_NAME
        assert dept.parent_id is None
        assert dept.ancestors == ROOT_ANCESTORS
        assert dept.status == "enabled"
    finally:
        await session.close()
        await engine.dispose()  # type: ignore[attr-defined]


async def test_seed_default_org_is_idempotent(tmp_path: Path) -> None:
    """重复执行幂等：不重复写入、不报错。"""
    session, engine = await _session(tmp_path)
    try:
        await seed_default_org(session, ConcurrentStableDict())
        await session.commit()
        await seed_default_org(session, ConcurrentStableDict())
        await session.commit()
        assert await _count(session) == 1
    finally:
        await session.close()
        await engine.dispose()  # type: ignore[attr-defined]


async def test_seed_default_org_rejects_conflicting_name(tmp_path: Path) -> None:
    """根部门编码已存在且名称不同 → `ParamError`（声明与库中数据不一致，不静默覆盖）。"""
    session, engine = await _session(tmp_path)
    try:
        session.add(
            MdmDept(
                form_key="mdm_dept",
                code=ROOT_DEPT_CODE,
                parent_id=None,
                ancestors=ROOT_ANCESTORS,
                name="被改过的名字",
                sort=0,
                status="enabled",
            )
        )
        await session.commit()
        with pytest.raises(ParamError, match="已存在且名称不同"):
            await seed_default_org(session, ConcurrentStableDict())
    finally:
        await session.close()
        await engine.dispose()  # type: ignore[attr-defined]
