"""Audit trail: append-only, ordered, and free of PII values."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from crm.models import ContactHistory
from tests.support import K1, PLAIN_EMAIL, PLAIN_MOBILE, S1, U_OPS, call


def history(client: TestClient, contact: Any = K1, *, user: str = "admin") -> list[dict[str, Any]]:
    outcome = call(client, "get", f"/api/crm/contacts/{contact}/history", user=user)
    assert outcome.status == 200, outcome.text
    items: list[dict[str, Any]] = outcome.body["items"]
    return items


def test_create_update_delete_are_recorded_in_order(client: TestClient, session: Session) -> None:
    created = call(
        client,
        "post",
        "/api/crm/contacts",
        user="ops",
        json={"name": "新联系人", "mobile": "13100009999", "email": "x@example.com", "site_id": str(S1)},
    )
    contact_id = created.body["id"]
    assert call(client, "patch", f"/api/crm/contacts/{contact_id}", user="ops", json={"title": "总监"}).status == 200
    assert call(client, "delete", f"/api/crm/contacts/{contact_id}", user="ops").status == 200
    # The contact itself is out of scope after the soft delete, so the trail is read from the
    # audit table; the API path for a deleted contact answers 404 by design.
    assert call(client, "get", f"/api/crm/contacts/{contact_id}/history", user="ops").status == 404
    session.expire_all()
    rows = list(
        session.execute(
            select(ContactHistory)
            .where(ContactHistory.contact_id == uuid.UUID(contact_id))
            .order_by(ContactHistory.created_at, ContactHistory.id)
        ).scalars()
    )
    assert [row.action for row in rows] == ["created", "updated", "deleted"]


def test_update_records_field_names_but_not_values(client: TestClient, session: Session) -> None:
    payload = {"mobile": "13177778888", "email": "changed@example.com"}
    assert call(client, "patch", f"/api/crm/contacts/{K1}", user="admin", json=payload).status == 200
    row = session.execute(
        select(ContactHistory).where(ContactHistory.action == "updated")
    ).scalar_one()
    assert row.changed_fields == "email,mobile"
    stored = " ".join(
        str(value) for record in session.execute(select(ContactHistory)).scalars()
        for value in (record.reason, record.changed_fields)
    )
    assert "13177778888" not in stored and "changed@example.com" not in stored


def test_history_never_contains_pii(client: TestClient) -> None:
    assert call(client, "patch", f"/api/crm/contacts/{K1}", user="admin", json={"title": "x"}).status == 200
    response = call(client, "get", f"/api/crm/contacts/{K1}/history", user="admin")
    assert PLAIN_MOBILE not in response.text
    assert PLAIN_EMAIL not in response.text
    assert response.body["items"][0]["changed_fields"] == ["title"]


def test_history_is_scoped(client: TestClient) -> None:
    from tests.support import K6

    assert call(client, "get", f"/api/crm/contacts/{K6}/history", user="admin").status == 404
    assert call(client, "get", f"/api/crm/contacts/{K6}/history", user="viewer").status == 404


def test_history_of_a_deleted_contact_is_out_of_scope(client: TestClient) -> None:
    assert call(client, "delete", f"/api/crm/contacts/{K1}", user="admin").status == 200
    assert call(client, "get", f"/api/crm/contacts/{K1}/history", user="admin").status == 404


def test_history_limit_is_validated(client: TestClient) -> None:
    assert call(client, "get", f"/api/crm/contacts/{K1}/history?limit=0", user="admin").status == 422
    assert call(client, "get", f"/api/crm/contacts/{K1}/history?limit=500", user="admin").status == 422
    assert call(client, "get", f"/api/crm/contacts/{K1}/history?limit=1", user="admin").status == 200


def test_merge_records_both_sides(client: TestClient, session: Session) -> None:
    from tests.support import K4

    assert (
        call(
            client,
            "post",
            "/api/crm/contacts/merge",
            user="admin",
            json={"source_id": str(K4), "target_id": str(K1), "reason": "dup"},
        ).status
        == 200
    )
    rows = session.execute(select(ContactHistory).order_by(ContactHistory.created_at)).scalars().all()
    assert {(row.contact_id, row.action) for row in rows} == {(K4, "merged_out"), (K1, "merged_in")}
    assert all(row.reason == "dup" for row in rows)


def test_audit_row_carries_the_actor_and_company_context(client: TestClient, session: Session) -> None:
    assert call(client, "patch", f"/api/crm/contacts/{K1}", user="ops", json={"title": "y"}).status == 200
    row = session.execute(select(ContactHistory)).scalar_one()
    assert row.created_by is not None
    assert row.created_by == U_OPS
    assert row.org_id is not None


def test_unbind_is_recorded(client: TestClient) -> None:
    assert call(
        client, "post", f"/api/crm/contacts/{K1}/wechat-binding", user="service", json={"openid": "openid-a"}
    ).status == 200
    assert call(client, "delete", f"/api/crm/contacts/{K1}/wechat-binding", user="service").status == 200
    assert [row["action"] for row in history(client)] == ["wechat_bound", "wechat_unbound"]


@pytest.mark.parametrize("user", ["admin", "ops", "am", "sales", "finance", "viewer"])
def test_every_reader_role_can_read_history(client: TestClient, user: str) -> None:
    assert call(client, "get", f"/api/crm/contacts/{K1}/history", user=user).status == 200


def test_fresh_contact_has_empty_history(client: TestClient) -> None:
    rows = history(client)
    assert rows == []
