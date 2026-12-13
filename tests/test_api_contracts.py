"""API contracts: authentication, pagination, filtering, validation and error envelopes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tests.support import C1, K1, K2, K3, PLAIN_EMAIL, call


def test_missing_identity_is_401(client: TestClient) -> None:
    outcome = call(client, "get", "/api/crm/contacts")
    assert outcome.status == 401 and outcome.error == "unauthenticated"


def test_unknown_identity_is_401(client: TestClient) -> None:
    outcome = call(client, "get", "/api/crm/contacts", user="nobody")
    assert outcome.status == 401 and outcome.error == "unauthenticated"


def test_an_app_without_the_iam_stub_answers_401(unauthenticated_client: TestClient) -> None:
    response = unauthenticated_client.get("/api/crm/contacts", headers={"X-User-Id": "admin"})
    assert response.status_code == 401


def test_healthz_and_openapi_are_public(client: TestClient) -> None:
    assert client.get("/healthz").json()["status"] == "ok"
    document = client.get("/openapi.json").json()
    assert "/api/crm/contacts/{contact_id}/wechat-binding" in document["paths"]


def test_pagination_slices_the_same_rows(client: TestClient) -> None:
    full = call(client, "get", "/api/crm/contacts?page_size=100", user="admin").body
    pages = [
        call(client, "get", f"/api/crm/contacts?page_size=2&page={page}", user="admin").body
        for page in (1, 2, 3)
    ]
    collected = [item["id"] for page in pages for item in page["items"]]
    assert collected == [item["id"] for item in full["items"]]
    assert all(page["total"] == full["total"] for page in pages)
    assert [len(page["items"]) for page in pages] == [2, 2, 1]


def test_pagination_bounds_are_validated(client: TestClient) -> None:
    assert call(client, "get", "/api/crm/contacts?page_size=101", user="admin").status == 422
    assert call(client, "get", "/api/crm/contacts?page_size=0", user="admin").status == 422
    assert call(client, "get", "/api/crm/contacts?page=0", user="admin").status == 422
    assert call(client, "get", "/api/crm/contacts?page=-1", user="admin").status == 422


def test_name_filter_matches_and_escapes_wildcards(client: TestClient) -> None:
    named = call(client, "get", "/api/crm/contacts?q=陈", user="admin").body
    assert [item["id"] for item in named["items"]] == [str(K1)]
    assert call(client, "get", "/api/crm/contacts?q=%25", user="admin").body["total"] == 0
    assert call(client, "get", "/api/crm/contacts?q=_", user="admin").body["total"] == 0
    created = call(
        client,
        "post",
        "/api/crm/contacts",
        user="admin",
        json={
            "name": "100%测试",
            "mobile": "13100001111",
            "email": "hundred@example.com",
            "site_id": "51000000-0000-4000-8000-000000000001",
        },
    )
    assert created.status == 201
    hits = call(client, "get", "/api/crm/contacts?q=100%25", user="admin").body
    assert [item["id"] for item in hits["items"]] == [created.body["id"]]


def test_company_filter(client: TestClient) -> None:
    body = call(client, "get", f"/api/crm/contacts?company_id={C1}", user="admin").body
    assert {item["id"] for item in body["items"]} == {str(K1)}


def test_duplicates_requires_a_search_value(client: TestClient) -> None:
    outcome = call(client, "get", "/api/crm/contacts/duplicates", user="admin")
    assert outcome.status == 422 and outcome.error == "mobile_or_email_required"


def test_duplicates_matches_mobile_and_email(client: TestClient) -> None:
    by_mobile = call(client, "get", "/api/crm/contacts/duplicates?mobile=13900002222", user="admin").body
    assert [item["id"] for item in by_mobile["items"]] == [str(K2)]
    by_email = call(client, "get", f"/api/crm/contacts/duplicates?email={PLAIN_EMAIL}", user="admin").body
    assert [item["id"] for item in by_email["items"]] == [str(K1)]


def test_detail_shape_is_stable(client: TestClient) -> None:
    body = call(client, "get", f"/api/crm/contacts/{K3}", user="sales").body
    assert set(body) == {
        "id",
        "name",
        "title",
        "company_id",
        "company_name",
        "site_id",
        "wechat_bound",
        "mobile_masked",
        "email_masked",
    }


def test_unknown_route_is_404(client: TestClient) -> None:
    assert call(client, "get", "/api/crm/unknown", user="admin").status == 404
    assert call(client, "get", "/api/crm/contacts/not-a-uuid", user="admin").status == 422


def test_unmerged_contact_keeps_its_identity(client: TestClient) -> None:
    detail = call(client, "get", f"/api/crm/contacts/{K1}", user="admin").body
    assert detail["company_name"] == "闻溪科技"


@pytest.mark.parametrize("method", ["put", "post"])
def test_detail_path_rejects_write_methods_it_does_not_offer(client: TestClient, method: str) -> None:
    outcome = call(client, method, f"/api/crm/contacts/{K1}", user="admin", json={"title": "x"})
    assert outcome.status == 405
