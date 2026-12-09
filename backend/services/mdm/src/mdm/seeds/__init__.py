"""mdm 默认数据种子包（产品自持声明 `[[seeds]]` 的入口实现；07B `02_01` / `02_07`）。

对外暴露 `seed_default_org`（平台种子编排按清单声明的 `module` + `entry` 加载，装载期校验可解析）。
权限码等**写平台库**的数据不在本包：那类数据由平台通用种子按注册表声明落地（07B `02_07`）。
"""

from mdm.seeds.org import seed_default_org

__all__ = ["seed_default_org"]
