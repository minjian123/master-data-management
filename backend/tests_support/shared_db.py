"""mdm 侧共享测试库准备集（本仓本地实现，适配当前 ``bms_core`` 测试基座）。

与基座新测试体系保持同一目标（每会话独占临时库、按当前模型建表），但不依赖平台
``deploy/initdata`` 数据文件与 ``bms_core.config.seed`` 导入期加载：

- **平台库**：登记本产品表归属 → 导入基座公共 / 基础模型与本产品模型 → 幂等建表；
- **租户库**：同上（本仓测试库用于组织域与基础设施表，不种平台系统参数；消费方默认值由代码兜底）。

函数签名保持 ``prepare_platform(url)`` / ``prepare_tenant(url)``，供 ``tests_support.fixtures``
的会话级临时库夹具调用；建表走基座 ``apply_metadata_schema``（与生产启动期同一建表出口）。
"""

from __future__ import annotations

from importlib import import_module

from bms_core.db.bootstrap import apply_metadata_schema
from bms_core.db.migration import BASE_MODEL_MODULES, COMMON_MODEL_MODULES
from bms_core.models.base import Base

from services.table_registry import register as register_tables

__all__ = ["SEED_TENANT_IDS", "prepare_platform", "prepare_tenant"]

SEED_TENANT_IDS: tuple[tuple[str, int], ...] = (("demo", 1001), ("acme", 2002))
"""兼容导出：种子租户编码 → 固定主键（与基座测试租户口径一致）。"""


def _import_models() -> None:
    """导入基座公共模型与本仓产品模型（登记 ``Base.metadata``）。"""
    for module in (*BASE_MODEL_MODULES, *COMMON_MODEL_MODULES):
        import_module(module)
    from mdm.models import MODEL_MODULES

    for module in MODEL_MODULES:
        import_module(module)


def _create_metadata(url: str, *, target: str) -> None:
    """按当前 ``Base.metadata`` 幂等建表（与基座建表出口同源）。"""
    apply_metadata_schema(url, Base.metadata, target=target)


def prepare_platform(url: str) -> None:
    """准备平台测试库：登记表归属 → 导入模型 → 建表（幂等）。

    Args:
        url: 共享平台库连接串。
    """
    register_tables()
    _import_models()
    _create_metadata(url, target="mdm-test-platform")


def prepare_tenant(url: str) -> None:
    """准备租户测试库：登记表归属 → 导入模型 → 建表（幂等）。

    Args:
        url: 共享租户库连接串。
    """
    register_tables()
    _import_models()
    _create_metadata(url, target="mdm-test-tenant")
