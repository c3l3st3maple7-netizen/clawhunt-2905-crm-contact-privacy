"""Edge cases found in adversarial review: identity shape, canonical values, odd boundaries."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from crm.iam import Principal
from crm.main import create_app
from crm.models import Contact
from tests.support import (
    C1,
    K1,
    K2,
    ORG_A,
    S1,
    U_AM,
    USERS,
    call,
    seed,
)


@pytest.fixture()
def custom_client(session: Session) -> Iterator[TestClient]:
    """A client covered by extra principals the shared fixtures do not need."""
    users = dict(USERS)
    users["no_site"] = Principal(uuid.uuid4(), ORG_A, frozenset({"viewer"}), frozenset())
    users["hybrid"] = Principal(U_AM, ORG_A, frozenset({"viewer", "account_manager"}), frozenset({S1}))
    with TestClient(create_app(users)) as test_client:
        yield test_client


def test_principal_rejects_an_unknown_role() -> None:
    with pytest.raises(ValueError, match="unknown roles"):
        Principal(uuid.uuid4(), ORG_A, frozenset({"superuser"}), frozenset({S1}))


def test_principal_rejects_no_roles() -> None:
    with pytest.raises(ValueError, match="at least one role"):
        Principal(uuid.uuid4(), ORG_A, frozenset(), frozenset({S1}))


def test_principal_rejects_a_user_token_with_the_service_role() -> None:
    with pytest.raises(ValueError, match="service role"):
        Principal(uuid.uuid4(), ORG_A, frozenset({"service"}), frozenset({S1}), token_kind="user")
    with pytest.raises(ValueError, match="service role"):
        Principal(uuid.uuid4(), ORG_A, frozenset({"viewer"}), frozenset({S1}), token_kind="service")


def test_a_principal_without_sites_sees_nothing(client: TestClient, custom_client: TestClient) -> None:
    listed = call(custom_client, "get", "/api/crm/contacts", user="no_site")
    assert listed.status == 200 and listed.body["total"] == 0
    assert call(custom_client, "get", f"/api/crm/contacts/{K1}", user="no_site").status == 404


def test_a_multi_role_principal_gets_the_union_of_permissions(custom_client: TestClient) -> None:
    own = call(custom_client, "get", f"/api/crm/contacts/{K1}", user="hybrid")
    assert own.body["mobile"] == "13800001234"
    foreign = call(custom_client, "get", f"/api/crm/contacts/{K2}", user="hybrid")
    assert "mobile" not in foreign.body
    assert call(custom_client, "patch", f"/api/crm/contacts/{K1}", user="hybrid", json={"title": "x"}).status == 200


def test_blank_identity_header_is_unauthenticated(client: TestClient) -> None:
    outcome = call(client, "get", "/api/crm/contacts", headers={"X-User-Id": ""})
    assert outcome.status == 401


def test_mobile_and_email_are_stored_canonically(client: TestClient) -> None:
    created = call(
        client,
        "post",
        "/api/crm/contacts",
        user="admin",
        json={
            "name": "规范化",
            "mobile": "138-0000-9999",
            "email": "  Mixed@Example.COM ",
            "site_id": str(S1),
            "company_id": str(C1),
        },
    )
    assert created.status == 201
    assert created.body["mobile"] == "13800009999"
    assert created.body["email"] == "mixed@example.com"
    assert call(client, "get", "/api/crm/contacts/duplicates?mobile=13800009999", user="admin").body["items"]
    assert call(client, "get", "/api/crm/contacts/duplicates?email=MIXED@example.com", user="admin").body["items"]


def test_patch_normalises_too(client: TestClient, session: Session) -> None:
    assert (
        call(client, "patch", f"/api/crm/contacts/{K1}", user="admin", json={"mobile": "138 0000 7777"}).status
        == 200
    )
    session.expire_all()
    assert session.get(Contact, K1).mobile == "13800007777"  # type: ignore[union-attr]


def test_updated_at_moves_on_patch(client: TestClient, session: Session) -> None:
    before = session.execute(select(Contact.updated_at).where(Contact.id == K1)).scalar_one()
    assert call(client, "patch", f"/api/crm/contacts/{K1}", user="admin", json={"title": "x"}).status == 200
    session.expire_all()
    after = session.execute(select(Contact.updated_at).where(Contact.id == K1)).scalar_one()
    assert after >= before


def test_title_is_trimmed(client: TestClient) -> None:
    body = call(client, "patch", f"/api/crm/contacts/{K1}", user="admin", json={"title": "  总监  "}).body
    assert body["title"] == "总监"


def test_merged_source_cannot_be_merged_again(client: TestClient) -> None:
    from tests.support import K8

    outcome = call(
        client,
        "post",
        "/api/crm/contacts/merge",
        user="admin",
        json={"source_id": str(K8), "target_id": str(K1)},
    )
    assert outcome.status == 404 and outcome.error == "contact_not_found"


def test_merged_or_deleted_contact_cannot_be_removed_again(client: TestClient) -> None:
    from tests.support import K7

    assert call(client, "delete", f"/api/crm/contacts/{K7}", user="admin").status == 404


def test_openid_shape_is_validated(client: TestClient) -> None:
    for openid in ("ab", "bad openid!", "x" * 65):
        outcome = call(
            client,
            "post",
            f"/api/crm/contacts/{K1}/wechat-binding",
            user="service",
            json={"openid": openid},
        )
        assert outcome.status == 422, openid


def test_reason_length_is_validated(client: TestClient) -> None:
    outcome = call(
        client,
        "post",
        "/api/crm/contacts/merge",
        user="admin",
        json={"source_id": "f4000000-0000-4000-8000-000000000004", "target_id": str(K1), "reason": "x" * 256},
    )
    assert outcome.status == 422


def test_page_size_boundaries(client: TestClient) -> None:
    assert call(client, "get", "/api/crm/contacts?page_size=1", user="admin").body["items"].__len__() == 1
    assert len(call(client, "get", "/api/crm/contacts?page_size=100", user="admin").body["items"]) == 5


def test_contact_without_company_is_writable_by_ops_and_admin(client: TestClient) -> None:
    from tests.support import K4

    for user in ("admin", "ops"):
        assert call(client, "patch", f"/api/crm/contacts/{K4}", user=user, json={"title": "y"}).status == 200


def test_seeded_rows_are_the_expected_ones(session: Session) -> None:
    seed(session)
    assert session.scalar(select(Contact).where(Contact.id == K1).with_only_columns(Contact.name)) == "陈瑞"


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    from crm import config

    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(config.ConfigurationError, match="DATABASE_URL is required"):
        config.database_url()
    monkeypatch.setenv("DATABASE_URL", "mysql://nope")
    with pytest.raises(config.ConfigurationError, match="PostgreSQL DSN"):
        config.database_url()


def test_token_kind_is_validated() -> None:
    with pytest.raises(ValueError, match="invalid token_kind"):
        Principal(uuid.uuid4(), ORG_A, frozenset({"viewer"}), frozenset({S1}), token_kind="root")  # type: ignore[arg-type]


def test_account_manager_scope_all_is_honoured(monkeypatch: pytest.MonkeyPatch) -> None:
    from dataclasses import replace

    from crm import permissions

    am = Principal(U_AM, ORG_A, frozenset({"account_manager"}), frozenset({S1}))
    assert permissions.can_read_pii(am, None) is False
    monkeypatch.setattr(permissions, "MATRIX", replace(permissions.MATRIX, pii_account_manager_scope="all"))
    assert permissions.can_read_pii(am, None) is True


def test_directory_returns_none_for_unknown_or_empty_tokens() -> None:
    from crm.iam import StubDirectory

    directory = StubDirectory(USERS)
    assert directory.resolve(None) is None
    assert directory.resolve("") is None
    assert directory.resolve("nobody") is None
    assert directory.resolve("admin") is not None
