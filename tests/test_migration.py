"""The schema is built by the migration only, and the database enforces what it can."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from crm.db import get_engine
from tests.support import ORG_A, S1


def test_migration_is_at_head() -> None:
    with get_engine().connect() as connection:
        revision = connection.execute(text("select version_num from alembic_version")).scalar_one()
    assert revision == "0001"


def test_every_table_exists() -> None:
    tables = set(inspect(get_engine()).get_table_names())
    assert {"crm_contact", "crm_stub_company", "crm_contact_history", "alembic_version"} <= tables


def test_contact_columns_are_the_agreed_shape() -> None:
    columns = {column["name"] for column in inspect(get_engine()).get_columns("crm_contact")}
    assert {
        "id",
        "org_id",
        "site_id",
        "created_at",
        "created_by",
        "updated_at",
        "deleted_at",
        "company_id",
        "name",
        "mobile",
        "email",
        "title",
        "wechat_openid",
        "merged_into_id",
    } == columns


def test_updated_at_has_a_server_default() -> None:
    with get_engine().connect() as connection:
        default = connection.execute(
            text(
                "select column_default from information_schema.columns "
                "where table_name = 'crm_contact' and column_name = 'updated_at'"
            )
        ).scalar_one()
    assert default is not None and "now" in default


def test_wechat_openid_is_unique_per_org(session: Session) -> None:
    session.execute(
        text(
            "insert into crm_contact (id, org_id, site_id, name, mobile, email, title, wechat_openid) "
            "values (:id, :org, :site, 'a', '13100000001', 'a@example.com', '', 'openid-dup')"
        ),
        {"id": str(uuid.uuid4()), "org": str(ORG_A), "site": str(S1)},
    )
    with pytest.raises(IntegrityError):
        session.execute(
            text(
                "insert into crm_contact (id, org_id, site_id, name, mobile, email, title, wechat_openid) "
                "values (:id, :org, :site, 'b', '13100000002', 'b@example.com', '', 'openid-dup')"
            ),
            {"id": str(uuid.uuid4()), "org": str(ORG_A), "site": str(S1)},
        )
    session.rollback()


def test_contact_rows_may_share_a_null_openid(session: Session) -> None:
    count = session.execute(
        text("select count(*) from crm_contact where wechat_openid is null")
    ).scalar_one()
    assert count >= 5  # several unbound contacts coexist without a unique violation
