"""Contact-side tables for S2-CRM-050.

Business tables follow the platform convention: id / org_id / site_id / created_at /
created_by / updated_at / deleted_at, soft delete only.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from crm.db import Base


class Common:
    """Columns every business table in this ticket carries."""

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Company(Common, Base):
    """Minimal stand-in for the company object owned by another ticket (S2-CRM-010)."""

    __tablename__ = "crm_stub_company"

    name: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, index=True)


class Contact(Common, Base):
    __tablename__ = "crm_contact"

    company_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("crm_stub_company.id", ondelete="SET NULL"), nullable=True, index=True
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    mobile: Mapped[str] = mapped_column(String(20), nullable=False)
    email: Mapped[str] = mapped_column(String(128), nullable=False)
    title: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    wechat_openid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)

    __table_args__ = (
        # One WeChat identity belongs to one member contact inside an org. The service caller
        # checks this before writing, and the constraint closes the race between two callers.
        UniqueConstraint("org_id", "wechat_openid", name="uq_crm_contact_org_wechat_openid"),
        # Scope queries always filter org_id + site_id together.
        Index("ix_crm_contact_org_site", "org_id", "site_id"),
    )


class ContactHistory(Common, Base):
    """Append-only audit trail. It records field *names* only, never PII values."""

    __tablename__ = "crm_contact_history"

    contact_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    changed_fields: Mapped[str | None] = mapped_column(String(128), nullable=True)
