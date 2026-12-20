"""mdm:tenant 链 0007：`mdm_dept` 增可空负责人列 `leader_id`。

Revision ID: 0007_dept_leader
Revises: 0006_outbox_trace_id
Create Date: 2026-12-20

- 归属链：`mdm:tenant`（组织服务 × 各租户的租户库）；
- 字段：`leader_id` 可空雪花 ID（逻辑外键 → bms `sys_user.id`，跨服务）；不建索引（按部门主键解析负责人）；
- 四库通用：`op.add_column` / `op.drop_column` 支持 SQLite / PostgreSQL / MySQL / 达梦可空列；
- 存量数据：既有部门负责人为空（表示未指定），不做回填。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from bms_core.models.base import SnowflakeId

from alembic import op

revision: str = "0007_dept_leader"
down_revision: str | None = "0006_outbox_trace_id"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

LEADER_COMMENT = "部门负责人用户 ID（逻辑外键 → sys_user.id，跨服务）"


def upgrade() -> None:
    """`mdm_dept` 增可空 `leader_id`。"""
    op.add_column(
        "mdm_dept",
        sa.Column("leader_id", SnowflakeId, nullable=True, comment=LEADER_COMMENT),
    )


def downgrade() -> None:
    """移除 `mdm_dept.leader_id`。"""
    op.drop_column("mdm_dept", "leader_id")
