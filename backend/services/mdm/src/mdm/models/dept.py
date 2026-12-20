"""部门模型（`mdm_dept`）：组织架构树（`ancestors` 祖先路径 + 父子自引用）。"""

from bms_core.models.base import BaseModel, SnowflakeId
from sqlalchemy import Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

ROOT_ANCESTORS = "/"
"""根部门祖先路径（根部门 `parent_id` 为空、`ancestors` 取本值）。"""

DEPT_FORM_KEY = "mdm_dept"
"""部门表单标识（`form_key`；多表联合取数的表判别列，保存后不变）。"""

STATUS_ENABLED = "enabled"
"""启用状态。"""

STATUS_DISABLED = "disabled"
"""停用状态。"""


class MdmDept(BaseModel):
    """部门（`mdm_dept`）：父子树 + `ancestors` 路径（子树查询与 `@dept_subtree` 展开）；部门编码租户内唯一。

    部门编码 `code` 必填、租户内唯一、**创建后可修改**（格式受 `mdm.dept_code_pattern` 约束）。
    """

    __tablename__ = "mdm_dept"
    __table_args__ = (
        UniqueConstraint("form_key", "deleted_at", name="uq_mdm_dept_form_key_deleted_at"),
        UniqueConstraint("code", "deleted_at", name="uq_mdm_dept_code_deleted_at"),
        UniqueConstraint("parent_id", "name", "deleted_at", name="uq_mdm_dept_parent_name_deleted_at"),
        Index("idx_mdm_dept_parent_id", "parent_id"),
        Index("idx_mdm_dept_status", "status"),
        Index("idx_mdm_dept_ancestors", "ancestors"),
    )

    form_key: Mapped[str] = mapped_column(String(64), default=DEPT_FORM_KEY, comment="表单标识（全局唯一；保存后不变）")
    code: Mapped[str] = mapped_column(
        String(64), comment="部门编码（租户内唯一；格式受 mdm.dept_code_pattern 约束；可修改）"
    )
    parent_id: Mapped[int | None] = mapped_column(
        SnowflakeId, nullable=True, comment="父部门 id（逻辑外键 → 本表 id，同库）；根部门为空"
    )
    ancestors: Mapped[str] = mapped_column(
        String(512), default=ROOT_ANCESTORS, comment="祖先 id 路径（如 /1/5/9/），供子树查询"
    )
    name: Mapped[str] = mapped_column(String(128), comment="部门名称（同父唯一）")
    sort: Mapped[int] = mapped_column(Integer, default=0, comment="同级排序")
    status: Mapped[str] = mapped_column(String(16), default=STATUS_ENABLED, comment="状态（enabled / disabled）")
    leader_id: Mapped[int | None] = mapped_column(
        SnowflakeId, nullable=True, comment="部门负责人用户 ID（逻辑外键 → sys_user.id，跨服务）"
    )
