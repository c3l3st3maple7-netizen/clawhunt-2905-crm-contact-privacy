"""AC 4 and the data-scope rules: org, site, unaffiliated contacts, soft-deleted and merged rows."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from crm.models import Contact
from crm.permissions import MATRIX
from tests.support import K1, K3, K4, K5, K6, K7, K8, call


def test_ac4_viewer_out_of_site_is_404(client: TestClient) -> None:
    # viewer_s1 only holds site S1; K3 lives on S2.
    assert call(client, "get", f"/api/crm/contacts/{K3}", user="viewer_s1").status == 404
    assert call(client, "get", f"/api/crm/contacts/{K3}", user="viewer_s1").error == "contact_not_found"
    assert call(client, "get", f"/api/crm/contacts/{K1}", user="viewer_s1").status == 200


def test_ac4_scope_status_comes_from_the_matrix() -> None:
    assert MATRIX.out_of_scope_status == 404


def test_whole_org_is_out_of_scope(client: TestClient) -> None:
    for method in ("get", "patch", "delete"):
        kwargs = {"json": {"title": "x"}} if method == "patch" else {}
        outcome = call(client, method, f"/api/crm/contacts/{K6}", user="admin", **kwargs)
        assert outcome.status == 404, (method, outcome.status)
    merge = call(
        client,
        "post",
        "/api/crm/contacts/merge",
        user="admin",
        json={"source_id": str(K6), "target_id": str(K1)},
    )
    assert merge.status == 404


def test_org_admin_is_not_limited_by_site(client: TestClient) -> None:
    # K5 sits on S3, which is outside the admin's own site_ids, but the matrix exempts the role.
    assert call(client, "get", f"/api/crm/contacts/{K5}", user="admin").status == 200
    assert call(client, "get", f"/api/crm/contacts/{K5}", user="sales").status == 404
    assert call(client, "get", f"/api/crm/contacts/{K5}", user="viewer_s3").status == 200


def test_unaffiliated_contact_follows_its_own_site(client: TestClient) -> None:
    assert call(client, "get", f"/api/crm/contacts/{K4}", user="sales").status == 200
    assert call(client, "get", f"/api/crm/contacts/{K4}", user="viewer_s3").status == 404


def test_soft_deleted_and_merged_contacts_are_invisible(client: TestClient) -> None:
    assert call(client, "get", f"/api/crm/contacts/{K7}", user="admin").status == 404
    assert call(client, "get", f"/api/crm/contacts/{K8}", user="admin").status == 404


def test_deleted_row_still_exists_in_the_database(session: Session, client: TestClient) -> None:
    assert call(client, "delete", f"/api/crm/contacts/{K1}", user="admin").status == 200
    session.expire_all()
    row = session.get(Contact, K1)
    assert row is not None and row.deleted_at is not None


def test_list_only_returns_rows_inside_the_scope(client: TestClient) -> None:
    admin = call(client, "get", "/api/crm/contacts?page_size=100", user="admin").body
    assert admin["total"] == 5  # K1..K5 (K6 other org, K7 deleted, K8 merged)
    sales = call(client, "get", "/api/crm/contacts?page_size=100", user="sales").body
    assert sales["total"] == 4  # K1, K2, K3, K4 (sites S1 and S2)
    viewer_s3 = call(client, "get", "/api/crm/contacts?page_size=100", user="viewer_s3").body
    assert [item["id"] for item in viewer_s3["items"]] == [str(K5)]


def test_list_filters_do_not_widen_the_scope(client: TestClient) -> None:
    other_org = call(
        client, "get", "/api/crm/contacts?company_id=44000000-0000-4000-8000-000000000004", user="admin"
    )
    assert other_org.body["total"] == 0
    out_of_site = call(client, "get", "/api/crm/contacts?company_id=53000000-0000-4000-8000-000000000005", user="sales")
    assert out_of_site.body["total"] == 0
    assert out_of_site.status == 200


def test_duplicates_do_not_cross_org_or_scope(client: TestClient) -> None:
    outside = call(client, "get", "/api/crm/contacts/duplicates?mobile=13500005555", user="admin")
    assert outside.status == 200 and outside.body["items"] == []
    out_of_site = call(client, "get", "/api/crm/contacts/duplicates?mobile=13700003333", user="viewer_s3")
    assert out_of_site.status == 200 and out_of_site.body["items"] == []


def test_unknown_site_cannot_be_written_outside_scope(client: TestClient) -> None:
    random_site = uuid.UUID("59000000-0000-4000-8000-000000000009")
    outcome = call(
        client,
        "post",
        "/api/crm/contacts",
        user="sales",
        json={"name": "新", "mobile": "13111112222", "email": "n@example.com", "site_id": str(random_site)},
    )
    assert outcome.error == "permission_denied"  # sales has no write at all
    outcome = call(
        client,
        "post",
        "/api/crm/contacts",
        user="am",
        json={
            "name": "新",
            "mobile": "13111112222",
            "email": "n@example.com",
            "company_id": "c1000000-0000-4000-8000-000000000001",
            "site_id": str(random_site),
        },
    )
    assert outcome.status == 403 and outcome.error == "site_out_of_scope"


@pytest.mark.parametrize("user", ["admin", "ops", "am", "sales", "finance", "viewer"])
def test_every_contact_route_is_404_out_of_scope(client: TestClient, user: str) -> None:
    for path in (f"/api/crm/contacts/{K6}", f"/api/crm/contacts/{K6}/masked", f"/api/crm/contacts/{K6}/history"):
        assert call(client, "get", path, user=user).status == 404, (user, path)
