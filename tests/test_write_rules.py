"""Write rules: who may create, update, delete and merge, and which company boundary applies."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from crm.models import Company, Contact, ContactHistory
from crm.permissions import MATRIX
from tests.support import C1, C2, K1, K2, K4, ORG_A, S1, call


def _new_contact(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": "新联系人",
        "mobile": "13100009999",
        "email": "new@example.com",
        "title": "总监",
        "site_id": str(S1),
        "company_id": str(C1),
    }
    payload.update(overrides)
    return payload


def test_account_manager_writes_own_company_but_not_another(client: TestClient) -> None:
    own = call(client, "patch", f"/api/crm/contacts/{K1}", user="am", json={"title": "采购负责人"})
    assert own.status == 200
    foreign = call(client, "patch", f"/api/crm/contacts/{K2}", user="am", json={"title": "x"})
    assert foreign.status == 403 and foreign.error == "company_not_assigned"


def test_account_manager_cannot_write_a_contact_without_company(client: TestClient) -> None:
    outcome = call(client, "patch", f"/api/crm/contacts/{K4}", user="am", json={"title": "x"})
    assert outcome.status == 403 and outcome.error == "company_not_assigned"


def test_account_manager_creates_only_inside_own_company(client: TestClient) -> None:
    assert call(client, "post", "/api/crm/contacts", user="am", json=_new_contact()).status == 201
    foreign = call(client, "post", "/api/crm/contacts", user="am", json=_new_contact(company_id=str(C2)))
    assert foreign.status == 403 and foreign.error == "company_not_assigned"
    without_company = call(
        client, "post", "/api/crm/contacts", user="am", json=_new_contact(company_id=None)
    )
    assert without_company.status == 403 and without_company.error == "company_not_assigned"


def test_company_from_another_org_is_not_found(client: TestClient) -> None:
    outcome = call(
        client,
        "post",
        "/api/crm/contacts",
        user="am",
        json=_new_contact(company_id="c4000000-0000-4000-8000-000000000004"),
    )
    assert outcome.status == 404 and outcome.error == "company_not_found"


def test_ops_manager_writes_any_company_in_the_org(client: TestClient, session: Session) -> None:
    assert call(client, "patch", f"/api/crm/contacts/{K1}", user="ops", json={"title": "x"}).status == 200
    assert call(client, "post", "/api/crm/contacts", user="ops", json=_new_contact()).status == 201
    assert call(client, "delete", f"/api/crm/contacts/{K2}", user="ops").status == 200
    session.expire_all()
    assert session.get(Contact, K2).deleted_at is not None  # type: ignore[union-attr]


def test_org_admin_writes_outside_own_site_list(client: TestClient) -> None:
    outcome = call(
        client,
        "post",
        "/api/crm/contacts",
        user="admin",
        json=_new_contact(company_id=None, site_id="53000000-0000-4000-8000-000000000003"),
    )
    assert outcome.status == 201


@pytest.mark.parametrize("role", ["sales", "finance", "viewer"])
def test_read_only_roles_get_permission_denied(client: TestClient, role: str) -> None:
    for method, path, body in (
        ("post", "/api/crm/contacts", _new_contact()),
        ("patch", f"/api/crm/contacts/{K1}", {"title": "x"}),
        ("delete", f"/api/crm/contacts/{K1}", None),
        ("post", "/api/crm/contacts/merge", {"source_id": str(K4), "target_id": str(K1)}),
    ):
        outcome = call(client, method, path, user=role, json=body)
        assert outcome.status == 403, (role, method, path)
        assert outcome.error == "permission_denied"


def test_patch_without_fields_is_rejected(client: TestClient) -> None:
    outcome = call(client, "patch", f"/api/crm/contacts/{K1}", user="admin", json={})
    assert outcome.status == 422 and outcome.error == "empty_patch"


def test_patch_rejects_unknown_fields(client: TestClient) -> None:
    outcome = call(
        client, "patch", f"/api/crm/contacts/{K1}", user="admin", json={"org_id": str(ORG_A)}
    )
    assert outcome.status == 422


def test_create_validates_input(client: TestClient) -> None:
    bad_mobile = call(client, "post", "/api/crm/contacts", user="admin", json=_new_contact(mobile="12"))
    assert bad_mobile.status == 422
    bad_email = call(client, "post", "/api/crm/contacts", user="admin", json=_new_contact(email="nope"))
    assert bad_email.status == 422
    blank_name = call(client, "post", "/api/crm/contacts", user="admin", json=_new_contact(name="   "))
    assert blank_name.status == 422
    missing_site = call(client, "post", "/api/crm/contacts", user="admin", json={"name": "a", "mobile": "13100009999", "email": "a@b.co"})
    assert missing_site.status == 422


def test_create_records_who_created_it(client: TestClient, session: Session) -> None:
    created = call(client, "post", "/api/crm/contacts", user="ops", json=_new_contact())
    row = session.execute(select(Contact).where(Contact.id == created.body["id"])).scalar_one()
    assert row.org_id == ORG_A
    assert row.created_by is not None


def test_merge_same_contact_is_rejected(client: TestClient) -> None:
    outcome = call(
        client,
        "post",
        "/api/crm/contacts/merge",
        user="admin",
        json={"source_id": str(K1), "target_id": str(K1)},
    )
    assert outcome.status == 422 and outcome.error == "merge_same_contact"


def test_merge_marks_the_fragment_and_keeps_audit(client: TestClient, session: Session) -> None:
    outcome = call(
        client,
        "post",
        "/api/crm/contacts/merge",
        user="admin",
        json={"source_id": str(K4), "target_id": str(K1), "reason": "same person"},
    )
    assert outcome.status == 200
    session.expire_all()
    fragment = session.get(Contact, K4)
    assert fragment is not None
    assert fragment.merged_into_id == K1 and fragment.deleted_at is not None
    actions = [
        row.action
        for row in session.execute(
            select(ContactHistory).where(ContactHistory.contact_id == K4)
        ).scalars()
    ]
    assert actions == ["merged_out"]


def test_update_does_not_touch_scope_columns(client: TestClient) -> None:
    outcome = call(
        client,
        "patch",
        f"/api/crm/contacts/{K1}",
        user="admin",
        json={"title": "x", "site_id": "53000000-0000-4000-8000-000000000003"},
    )
    assert outcome.status == 422  # site_id is not a writable field
    assert call(client, "get", f"/api/crm/contacts/{K1}", user="admin").body["site_id"] == str(S1)


def test_write_scope_boundaries_match_the_matrix() -> None:
    write_roles = MATRIX.roles_for("crm.contact.write")
    assert MATRIX.write_all_roles <= write_roles
    assert MATRIX.write_owner_bound_roles <= write_roles
    assert {"sales", "finance", "viewer"}.isdisjoint(write_roles)


def test_company_owner_field_is_the_one_from_the_matrix(session: Session) -> None:
    company = session.get(Company, C1)
    assert company is not None and getattr(company, MATRIX.pii_owner_field) is not None
    assert session.scalar(select(func.count()).select_from(Company)) == 5
