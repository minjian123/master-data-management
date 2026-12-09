"""组织主数据服务入口：应用工厂 `ApplicationFactory`（共享基座 + 产品服务装配）。

产品服务装配（bms 12_03 / 12_04）只额外声明三处：① 覆写 `service_records()` 返回本产品服务清单
（与 `bms_core` 同口径 `ModuleRecord`）；② 覆写 `table_records()` 返回本产品表归属记录；
③ 覆写 `form_records()` 返回本产品表单标识记录（`form_key` 清单）。基座据此形成应用级视图
（平台清单 + 注入记录，**同键同值去重、异值即拒**）并做产品维度 fail-closed 校验。

启动钩子（07B `03_01`）：登记**远端授权视图来源**并预热本服务承载域（`mdm`）的 `provider` 视图——
本服务的内部写通道与 `/user-roles` 出口按能力分配判定，授权权威在平台库，只能经平台内部出口拉取；
**平台不可达即拒启**（07B「启动期失败一律拒启」口径，07C `02_02` 同步），不带病启动。
单测没有平台对端：由 `tests_support/fixtures.py` 的测试态跳过该钩子，授权视图改由
`tests_support/grants.py` 的静态来源提供；钩子本身（含拒启语义）由专项用例直接调用覆盖。

运行工作目录为 `backend/`（`services` 产品清单模块与 `alembic.ini` 均相对该根定位）。
"""

from bms_core.application import BaseServiceApplicationFactory, StartupHook
from bms_core.collaboration.bootstrap import bootstrap_remote_capability_grants
from bms_core.core.concurrent import ConcurrentStableList
from bms_core.core.config import Settings, get_settings
from bms_core.registry.forms import FormRecord
from bms_core.services.module_registry import ModuleRecord
from bms_core.services.table_registry import TableRecord
from fastapi import APIRouter, FastAPI

from mdm import CONTRACT_VERSION, SERVICE_NAME, SERVICE_TITLE, __version__
from mdm.api.router import api_router
from mdm.events import register_product_event_contracts
from mdm.services.branch_handlers import build_branch_handlers
from mdm.services.seed_executor import MdmSeedExecutor
from services.form_registry import form_records
from services.module_registry import MDM_SERVICE_RECORDS
from services.table_registry import MDM_TABLE_RECORDS

PRODUCT_KEY = "mdm"
"""产品标识（mdm 主数据管理；与应用工厂声明、平台侧登记行一致）。"""


# 事件契约登记（进程级默认注册表；幂等）：启动期事件契约校验与契约快照共用
# （`[event].contract_mode` 缺省 enforce，未登记契约拒发 10010）
register_product_event_contracts()


class ApplicationFactory(BaseServiceApplicationFactory):
    """应用工厂：mdm 组织主数据服务（通用装配由共享基座承载）。"""

    key: str = "application_factory"
    service_name: str = SERVICE_NAME
    service_title: str = SERVICE_TITLE
    version: str = __version__
    contract_version: str = CONTRACT_VERSION
    # 产品标识：基座声明为 `str | None`（`None` = 平台服务、非空 = 产品服务）——此处保持基类类型宽度
    # 并赋本产品标识（值非空即进入产品维度 fail-closed 校验）。
    product_key: str | None = PRODUCT_KEY

    def service_records(self) -> ConcurrentStableList[ModuleRecord]:
        """本产品服务清单（产品自持；与 bms 平台侧 `SERVICE_CATALOG` 同 `module_key` 行逐字段同值）。

        基座把本清单与平台清单拼接为**应用级视图**（`app.state.module_registry`），启动离线校验 /
        接库对账 / 事件契约域一律以该视图为准；两侧同值由 `merge_service_records()` 去重，
        任一字段差异即以 `module_key` 重复被拒（fail-closed）。

        Returns:
            ConcurrentStableList[ModuleRecord]: mdm 产品服务登记记录（插入序）。
        """
        return ConcurrentStableList(MDM_SERVICE_RECORDS)

    def table_records(self) -> ConcurrentStableList[TableRecord]:
        """本产品表归属记录（产品自持；基座装配期登记并置**合并视图**）。

        基座把本清单注册进表归属注册表（`register_table_records`），迁移链派生
        （`chain_tables`）、开发库自动建表与归属校验一律取「平台清单 + 注入记录」的合并视图
        （同 `table_name` 同值去重、异值即拒；bms 12_04）。

        Returns:
            ConcurrentStableList[TableRecord]: mdm 组织域表归属记录（插入序）。
        """
        return ConcurrentStableList(MDM_TABLE_RECORDS)

    def form_records(self) -> ConcurrentStableList[FormRecord]:
        """本产品表单标识清单（产品自持；基座装配期拼为**应用级视图** `app.state.form_registry`）。

        口径（mdm `01_02/_04`）：`form_key` 与表名同名（`mdm_dept` / `mdm_post`），
        `data_source_key` 同名闭合；关联表不登记。基座不改 `FORM_CATALOG` 常量、无进程级注册表。

        Returns:
            ConcurrentStableList[FormRecord]: mdm 组织域表单标识记录（插入序）。
        """
        return form_records()

    def service_routers(self) -> ConcurrentStableList[APIRouter]:
        """业务路由（探针路由由基座统一挂载）。

        Returns:
            ConcurrentStableList[APIRouter]: 业务聚合路由。
        """
        return ConcurrentStableList([api_router])

    def startup_hooks(self) -> ConcurrentStableList[StartupHook]:
        """启动钩子：登记远端授权视图来源并预热 `mdm` 域的 `provider` 视图。

        与平台侧「本库直读」来源相对：本服务是 `mdm.mdm.*` 能力的**提供方**，授权记录只在平台库，
        故经平台内部出口 `/api/v1/platform/internal/capability-grants` 拉取并缓存（TTL 由基座控制）。
        **预热失败即拒启**（平台没就绪属部署顺序问题，不带病启动）；被收编端点在视图缺失时同样
        抛 `CatalogError`（fail-closed，不留越权口子）。

        单测没有平台对端（07B「无对端」环境配置，不是容错降级）：测试态返回空清单，授权视图改由
        `tests_support/grants.py` 的静态来源提供；钩子本身与拒启语义由专项用例直接调用覆盖。

        Returns:
            ConcurrentStableList[StartupHook]: 启动钩子（插入序）。
        """
        if get_settings().app.env == "test":
            return ConcurrentStableList()
        return ConcurrentStableList([bootstrap_remote_capability_grants])

    def configure_service(self, app: FastAPI, settings: Settings) -> None:
        """注入组织域专属 state：**XA 分支处理器登记表**（参与方能力）与**种子执行器**。

        四组分配 `op`（`mdm.{user-posts,user-depts,role-posts,role-depts}.assign`）映射到本域
        **已有服务层方法**（不复制业务逻辑）；`[transaction_manager].provider` 缺省为空 ⇒ 参与方为
        占位实现，分支协议动作**明确拒绝**（`10013` / 503），不静默降级。
        种子执行器换成 mdm 子类（07B `02_07`）：基座默认实现照旧登记本服务种子，子类只加
        「目标库归属自检 + 留痕」，装配末尾统一登记（故此处只落 state，不重复登记）。

        Args:
            app: 应用实例。
            settings: 应用配置（取本服务标识）。
        """
        app.state.branch_handlers = build_branch_handlers(app)
        # 种子执行器（07B `02_07`）：先用 mdm 子类登记（覆写目标库归属自检与留痕），
        # 基座装配末尾的默认 `SeedExecutor` 遇到已登记的 `op` 会幂等跳过——两者同一时序、不重复登记。
        MdmSeedExecutor(service_key=str(settings.app.service or SERVICE_NAME)).register(app.state.branch_handlers)
