"""AC 2 and the privacy-field rules: plaintext only for a permitted detail view, never in lists."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from crm.permissions import MATRIX
from tests.support import (
    ALL_MATRIX_ROLES,
    K1,
    K2,
    K3,
    K4,
    K5,
    MASKED_EMAIL,
    MASKED_MOBILE,
    PLAIN_EMAIL,
    PLAIN_MOBILE,
    ROLE_USER,
    call,
)


def _expected_plaintext(role: str, *, owns_the_company: bool) -> bool:
    if role not in MATRIX.roles_for("crm.contact.pii"):
        return False
    if role in MATRIX.pii_full_roles:
        return True
    if role == "account_manager":
        return owns_the_company if MATRIX.pii_account_manager_scope == "own_company" else True
    return False


@pytest.mark.parametrize("role", ALL_MATRIX_ROLES)
def test_ac2_detail_plaintext_follows_pii_scope(client: TestClient, role: str) -> None:
    outcome = call(client, "get", f"/api/crm/contacts/{K1}", user=ROLE_USER[role])
    assert outcome.status == 200
    expected = _expected_plaintext(role, owns_the_company=True)  # C1 is owned by the AM
    assert ("mobile" in outcome.body) is expected, (role, outcome.body)
    assert ("email" in outcome.body) is expected
    assert outcome.body["mobile_masked"] == MASKED_MOBILE
    assert outcome.body["email_masked"] == MASKED_EMAIL
    if not expected:
        assert "mobile" not in outcome.body and "email" not in outcome.body
        assert PLAIN_MOBILE not in outcome.text
        assert PLAIN_EMAIL not in outcome.text


def test_ac2_account_manager_cannot_read_another_managers_contact(client: TestClient) -> None:
    outcome = call(client, "get", f"/api/crm/contacts/{K2}", user="am")  # C2 is owned by ops
    assert outcome.status == 200
    assert "mobile" not in outcome.body and "email" not in outcome.body
    assert outcome.body["mobile_masked"] == "139****2222"
    assert "13900002222" not in outcome.text
    assert "gu.lan@example.com" not in outcome.text


def test_ac2_account_manager_plaintext_for_own_company(client: TestClient) -> None:
    outcome = call(client, "get", f"/api/crm/contacts/{K1}", user="am")
    assert outcome.body["mobile"] == PLAIN_MOBILE
    assert outcome.body["email"] == PLAIN_EMAIL


def test_account_manager_gets_masked_for_a_contact_without_company(client: TestClient) -> None:
    outcome = call(client, "get", f"/api/crm/contacts/{K4}", user="am")
    assert outcome.status == 200
    assert "mobile" not in outcome.body and "email" not in outcome.body
    assert "13600004444" not in outcome.text


def test_ops_manager_and_org_admin_see_plaintext_everywhere(client: TestClient) -> None:
    for user in ("admin", "ops"):
        for contact, mobile in ((K1, PLAIN_MOBILE), (K2, "13900002222"), (K3, "13700003333")):
            body = call(client, "get", f"/api/crm/contacts/{contact}", user=user).body
            assert body["mobile"] == mobile, (user, contact)


def test_service_caller_reads_plaintext(client: TestClient) -> None:
    body = call(client, "get", f"/api/crm/contacts/{K1}", user="service").body
    assert body["mobile"] == PLAIN_MOBILE


@pytest.mark.parametrize("role", ALL_MATRIX_ROLES)
def test_list_is_masked_for_every_role(client: TestClient, role: str) -> None:
    outcome = call(client, "get", "/api/crm/contacts?page_size=100", user=ROLE_USER[role])
    assert outcome.status == 200
    assert outcome.body["items"], "the role should see at least one contact"
    for item in outcome.body["items"]:
        assert "mobile" not in item and "email" not in item
        assert re.fullmatch(r"\d{3}\*{4}\d{4}|\*\*\*", item["mobile_masked"])
    for plaintext in (PLAIN_MOBILE, PLAIN_EMAIL, "13900002222", "13700003333", "13600004444"):
        assert plaintext not in outcome.text


@pytest.mark.parametrize("role", ALL_MATRIX_ROLES)
def test_duplicate_candidates_are_masked_for_every_role(client: TestClient, role: str) -> None:
    outcome = call(
        client, "get", f"/api/crm/contacts/duplicates?mobile={PLAIN_MOBILE}", user=ROLE_USER[role]
    )
    assert outcome.status == 200
    assert outcome.body["items"]
    for item in outcome.body["items"]:
        assert "mobile" not in item and "email" not in item
    assert PLAIN_MOBILE not in outcome.text


@pytest.mark.parametrize("role", ALL_MATRIX_ROLES)
def test_masked_helper_never_returns_plaintext(client: TestClient, role: str) -> None:
    outcome = call(client, "get", f"/api/crm/contacts/{K1}/masked", user=ROLE_USER[role])
    assert outcome.status == 200
    assert set(outcome.body) == {"mobile_masked", "email_masked", "pii_permission"}
    assert outcome.body["mobile_masked"] == MASKED_MOBILE
    assert outcome.body["email_masked"] == MASKED_EMAIL
    expected_flag = str(_expected_plaintext(role, owns_the_company=True)).lower()
    assert outcome.body["pii_permission"] == expected_flag
    assert PLAIN_MOBILE not in outcome.text


def test_detail_of_a_site_s3_contact_stays_masked_for_a_non_pii_role(client: TestClient) -> None:
    body = call(client, "get", f"/api/crm/contacts/{K5}", user="viewer_s3").body
    assert body["mobile_masked"] == "134****6666"
    assert "mobile" not in body


@pytest.mark.parametrize(
    "path",
    [
        "/api/crm/contacts?page_size=100",
        f"/api/crm/contacts/duplicates?email={PLAIN_EMAIL}",
        f"/api/crm/contacts/{K1}/history",
        f"/api/crm/contacts/{K1}/masked",
    ],
)
def test_no_plaintext_leaks_through_the_list_shaped_endpoints(
    client: TestClient, path: str
) -> None:
    outcome = call(client, "get", path, user="admin")
    assert outcome.status == 200
    assert PLAIN_MOBILE not in outcome.text
    assert PLAIN_EMAIL not in outcome.text
