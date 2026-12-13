"""AC 1: every cell of contact.yaml has a case, and every case answers as the matrix says."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from crm.permissions import MATRIX
from tests.support import (
    K1,
    K4,
    MATRIX_CASES,
    ROLE_USER,
    STATUS_GATED_PERMISSIONS,
    call,
    exercise_permission,
    matrix_grants,
    permission_granted,
)


def test_ac1_case_list_is_the_whole_matrix_table(client: TestClient) -> None:
    assert len(MATRIX_CASES) == len(MATRIX.permissions) * len(ROLE_USER) == 42
    assert set(MATRIX_CASES) == {
        (permission, role) for permission in MATRIX.permissions for role in ROLE_USER
    }
    assert {permission for permission, _ in MATRIX_CASES} == set(MATRIX.permissions)


@pytest.mark.parametrize(("permission", "role"), MATRIX_CASES)
def test_ac1_matrix_cell_answers_as_declared(
    client: TestClient, permission: str, role: str
) -> None:
    outcome = exercise_permission(client, permission, role)
    granted = matrix_grants(permission, role)
    assert permission_granted(permission, outcome) is granted, (
        f"{permission} / {role}: expected granted={granted}, "
        f"got status={outcome.status} body={outcome.text[:300]}"
    )
    if not granted and permission in STATUS_GATED_PERMISSIONS:
        expected_code = (
            MATRIX.user_token_error
            if permission == "crm.contact.wechat_bind"
            else "permission_denied"
        )
        assert outcome.status == 403
        assert outcome.error == expected_code


@pytest.mark.parametrize("role", [role for role in ROLE_USER if role in MATRIX.roles_for("crm.contact.write")])
def test_ac1_write_granted_roles_change_the_contact(client: TestClient, role: str) -> None:
    outcome = exercise_permission(client, "crm.contact.write", role)
    assert outcome.status == 200
    assert outcome.body["title"] == "采购负责人"
    detail = call(client, "get", f"/api/crm/contacts/{K1}", user="admin")
    assert detail.body["title"] == "采购负责人"


@pytest.mark.parametrize("role", sorted({"sales", "finance", "viewer"}))
def test_ac1_read_only_roles_cannot_mutate(client: TestClient, role: str) -> None:
    for permission in ("crm.contact.write", "crm.contact.delete", "crm.contact.merge"):
        outcome = exercise_permission(client, permission, role)
        assert outcome.status == 403, (role, permission, outcome.status)
        assert outcome.error == "permission_denied"
    detail = call(client, "get", f"/api/crm/contacts/{K1}", user="admin")
    assert detail.status == 200  # unchanged, still there
    assert call(client, "get", f"/api/crm/contacts/{K4}", user="admin").status == 200


@pytest.mark.parametrize("role", sorted(MATRIX.roles_for("crm.contact.delete")))
def test_ac1_delete_granted_roles_remove_the_contact(client: TestClient, role: str) -> None:
    assert exercise_permission(client, "crm.contact.delete", role).status == 200
    assert call(client, "get", f"/api/crm/contacts/{K1}", user="admin").status == 404


@pytest.mark.parametrize("role", sorted(MATRIX.roles_for("crm.contact.merge")))
def test_ac1_merge_granted_roles_move_the_fragment(client: TestClient, role: str) -> None:
    outcome = exercise_permission(client, "crm.contact.merge", role)
    assert outcome.status == 200
    assert outcome.body["id"] == str(K1)
    assert call(client, "get", f"/api/crm/contacts/{K4}", user="admin").status == 404
