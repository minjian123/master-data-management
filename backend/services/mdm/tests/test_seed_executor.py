"""mdm 种子执行器（07B `02_07`）：基座默认登记 + 产品覆写扩展位。

**断言面**：默认实现按本产品声明登记入口（`mdm-default-org` 可解析）；
产品子类的 `prepare()` 拒绝「目标库不属于本服务」的声明；`before_entry` / `after_entry`
钩子在每次分支执行前后各触发一次（顺序固定）。
"""

from collections.abc import Awaitable, Callable
from typing import Any, cast

import pytest
from bms_core.core.concurrent import ConcurrentStableDict, ConcurrentStableFrozenList, ConcurrentStableList
from bms_core.services.module_registry import SeedRecord
from bms_core.transaction.base import BranchHandlerRegistry

from mdm.services.seed_executor import MdmSeedExecutor

pytestmark = [pytest.mark.kiwi_id(3518), pytest.mark.no_shared_db]

_Entry = Callable[[object, ConcurrentStableDict[str, object]], Awaitable[None]]


class _EmptyResult:
    """空结果集桩（台账读取恒为「未应用」）。"""

    def first(self) -> None:
        """无行。"""
        return None


class _NoLedgerSession:
    """无台账的会话桩：读恒空、写忽略（钩子时序用；真库台账路径由基座台账用例覆盖）。"""

    async def execute(self, statement: object) -> _EmptyResult:
        """执行语句（不落库）。

        Args:
            statement: SQLAlchemy 语句（未使用）。

        Returns:
            _EmptyResult: 空结果集。
        """
        del statement
        return _EmptyResult()


def _record(*, name: str = "mdm-probe", db_key: str = "tenant_demo") -> SeedRecord:
    """构造探针种子声明。

    Args:
        name: 种子名。
        db_key: 目标库键。

    Returns:
        SeedRecord: 种子记录。
    """
    return SeedRecord(
        name=name,
        module="mdm.seeds.org",
        entry="seed_default_org",
        service="mdm",
        db_key=db_key,
        op=name,
        after=ConcurrentStableFrozenList(),
        description="探针种子",
        status="enabled",
        source="mdm",
    )


class _ProbeExecutor(MdmSeedExecutor):
    """记录钩子顺序与入口调用的探针执行器（入口为桩，不碰库）。"""

    def __init__(self, record: SeedRecord) -> None:
        """初始化。

        Args:
            record: 唯一一条声明（覆写 `records()` 用）。
        """
        super().__init__(service_key="mdm")
        self._record = record
        self.events: ConcurrentStableList[str] = ConcurrentStableList()

    def records(self) -> ConcurrentStableList[SeedRecord]:
        """只返回构造时给的那条声明。"""
        return ConcurrentStableList((self._record,))

    def before_entry(self, record: SeedRecord) -> None:
        """记录前置钩子（**不调用父类**，避免探针声明被归属自检拦下）。"""
        self.events.add(f"before:{record.name}")

    def after_entry(self, record: SeedRecord) -> None:
        """记录后置钩子。"""
        self.events.add(f"after:{record.name}")

    def _handler_for(self, record: SeedRecord) -> _Entry:
        """返回记录型桩入口。"""

        async def _entry(session: object, args: ConcurrentStableDict[str, object]) -> None:
            del session, args
            self.events.add(f"entry:{record.name}")

        return cast("_Entry", _entry)


def test_default_register_from_declaration() -> None:
    """默认实现按本产品声明登记入口：`mdm-default-org` 可解析。"""
    registry = BranchHandlerRegistry()

    MdmSeedExecutor(service_key="mdm").register(registry)

    assert registry.resolve("mdm-default-org") is not None


def test_before_entry_accepts_owned_seed() -> None:
    """真实子类的 `before_entry`：目标库归属本服务即通过（并留痕）。"""
    MdmSeedExecutor(service_key="mdm").before_entry(_record(db_key="tenant_demo"))


def test_prepare_rejects_foreign_db_key() -> None:
    """声明把目标库写成他单元（平台库）→ `prepare()` 即拒。"""
    executor = _ProbeExecutor(_record(db_key="platform_platform"))

    with pytest.raises(ValueError, match="归属单元"):
        executor.prepare()


async def test_hooks_wrap_every_entry() -> None:
    """钩子在每次分支执行前后各触发一次（before → entry → after）。"""
    executor = _ProbeExecutor(_record())
    registry = BranchHandlerRegistry()
    executor.register(registry)
    handler = registry.resolve("mdm-probe")
    assert handler is not None

    await cast("Any", handler)(_NoLedgerSession(), ConcurrentStableDict())
    await cast("Any", handler)(_NoLedgerSession(), ConcurrentStableDict())

    assert list(executor.events) == [
        "before:mdm-probe",
        "entry:mdm-probe",
        "after:mdm-probe",
        "before:mdm-probe",
        "entry:mdm-probe",
        "after:mdm-probe",
    ]
