"""mdm 种子执行器（07B `02_07`）：覆写基座 `SeedExecutor` 的扩展位。

基座默认实现已覆盖 mdm 的全部种子（按本服务声明动态登记入口），本子类只演示**产品侧扩展**：

- `prepare()`：登记前自检——声明里每条种子的目标库都必须归属本服务（防御「装配连错服务」）；
- `before_entry()`：单个种子执行前做归属自检并留痕（日志带种子名与库键，便于排障定位）。

为什么放在产品仓：扩展内容（额外校验 / 埋点）属产品自己的运行范围，平台不感知差异；
基座只提供钩子，不写产品逻辑。
"""

from bms_core.core.logging import get_logger
from bms_core.services.module_registry import SeedRecord, seed_target_unit
from bms_core.tenant.seed.executor import SeedExecutor

__all__ = ["MdmSeedExecutor"]

_LOGGER = get_logger("mdm.seed")


class MdmSeedExecutor(SeedExecutor):
    """mdm 的种子执行器（在基座默认实现上加产品侧自检与留痕）。"""

    def prepare(self) -> None:
        """登记前自检：每条种子的目标库归属都必须等于本服务键。"""
        for record in self.records():
            self._assert_owned(record)

    def before_entry(self, record: SeedRecord) -> None:
        """执行前自检并留痕。

        Args:
            record: 即将执行的种子声明。
        """
        self._assert_owned(record)
        _LOGGER.info("mdm_seed_entry", seed=record.name, db_key=record.db_key)

    def _assert_owned(self, record: SeedRecord) -> None:
        """断言种子的目标库归属本服务（错配即拒，比等到引擎解析抛 10008 更早更直白）。

        Args:
            record: 种子声明。

        Raises:
            ValueError: 目标库归属不是本服务（声明被改错 / 装配连错服务）。
        """
        unit = seed_target_unit(record)
        if unit != self.service_key:
            raise ValueError(
                f"种子 {record.name}：目标库 {record.db_key} 归属单元 {unit}，不属于本服务 {self.service_key}"
            )
