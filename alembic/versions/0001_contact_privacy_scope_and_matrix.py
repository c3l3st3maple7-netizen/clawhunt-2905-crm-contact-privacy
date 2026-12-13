"""S2-CRM-050 initial schema: contact, its stub company and the contact audit trail.

Revision ID: 0001
Revises:
Create Date: 2026-12-14

The revision is the only way the schema is created: CI starts from an empty database, runs
`alembic upgrade head` and then `alembic check`, so the migrations and the models cannot drift.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COMMON = (
    sa.Column("id", sa.UUID(), nullable=False),
    sa.Column("org_id", sa.UUID(), nullable=False),
    sa.Column("site_id", sa.UUID(), nullable=True),
    sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    sa.Column("created_by", sa.UUID(), nullable=True),
    sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
)


def upgrade() -> None:
    op.create_table(
        "crm_stub_company",
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("owner_user_id", sa.UUID(), nullable=True),
        *_COMMON,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_crm_stub_company_org_id"), "crm_stub_company", ["org_id"], unique=False)
    op.create_index(
        op.f("ix_crm_stub_company_owner_user_id"), "crm_stub_company", ["owner_user_id"], unique=False
    )

    op.create_table(
        "crm_contact",
        sa.Column("company_id", sa.UUID(), nullable=True),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("mobile", sa.String(length=20), nullable=False),
        sa.Column("email", sa.String(length=128), nullable=False),
        sa.Column("title", sa.String(length=64), nullable=False),
        sa.Column("wechat_openid", sa.String(length=64), nullable=True),
        sa.Column("merged_into_id", sa.UUID(), nullable=True),
        *_COMMON,
        sa.ForeignKeyConstraint(["company_id"], ["crm_stub_company.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("org_id", "wechat_openid", name="uq_crm_contact_org_wechat_openid"),
    )
    op.create_index(op.f("ix_crm_contact_company_id"), "crm_contact", ["company_id"], unique=False)
    op.create_index(op.f("ix_crm_contact_org_id"), "crm_contact", ["org_id"], unique=False)
    op.create_index("ix_crm_contact_org_site", "crm_contact", ["org_id", "site_id"], unique=False)

    op.create_table(
        "crm_contact_history",
        sa.Column("contact_id", sa.UUID(), nullable=False),
        sa.Column("action", sa.String(length=24), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column("changed_fields", sa.String(length=128), nullable=True),
        *_COMMON,
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_crm_contact_history_contact_id"), "crm_contact_history", ["contact_id"], unique=False
    )
    op.create_index(
        op.f("ix_crm_contact_history_org_id"), "crm_contact_history", ["org_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_crm_contact_history_org_id"), table_name="crm_contact_history")
    op.drop_index(op.f("ix_crm_contact_history_contact_id"), table_name="crm_contact_history")
    op.drop_table("crm_contact_history")
    op.drop_index("ix_crm_contact_org_site", table_name="crm_contact")
    op.drop_index(op.f("ix_crm_contact_org_id"), table_name="crm_contact")
    op.drop_index(op.f("ix_crm_contact_company_id"), table_name="crm_contact")
    op.drop_table("crm_contact")
    op.drop_index(op.f("ix_crm_stub_company_owner_user_id"), table_name="crm_stub_company")
    op.drop_index(op.f("ix_crm_stub_company_org_id"), table_name="crm_stub_company")
    op.drop_table("crm_stub_company")
