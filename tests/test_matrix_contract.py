"""The matrix file is the contract: its structure is validated, and its vocabulary is complete."""

from __future__ import annotations

import pathlib
from collections.abc import Callable
from typing import Any

import pytest
import yaml

from crm.iam import KNOWN_ROLES
from crm.permissions import MATRIX, MATRIX_PATH
from crm.permissions.loader import MatrixError, load_matrix
from tests.support import ALL_MATRIX_ROLES, MATRIX_CASES, ROLE_USER

MatrixMutator = Callable[[dict[str, Any]], None]


def _copy_file(tmp_path: pathlib.Path, mutate: MatrixMutator) -> pathlib.Path:
    document = yaml.safe_load(MATRIX_PATH.read_text(encoding="utf-8"))
    mutate(document)
    target = tmp_path / "contact.yaml"
    target.write_text(yaml.safe_dump(document, allow_unicode=True), encoding="utf-8")
    return target


def test_matrix_path_is_the_one_the_ticket_names() -> None:
    assert MATRIX_PATH.parts[-4:] == ("crm", "permissions", "matrix", "contact.yaml")
    assert MATRIX.obj == "contact"


def test_matrix_roles_are_the_iam_vocabulary() -> None:
    assert set(ALL_MATRIX_ROLES) == set(KNOWN_ROLES)
    assert set(ROLE_USER) == set(KNOWN_ROLES)


def test_every_declared_permission_is_a_contact_permission() -> None:
    assert set(MATRIX.permissions) == {
        "crm.contact.read",
        "crm.contact.write",
        "crm.contact.delete",
        "crm.contact.merge",
        "crm.contact.pii",
        "crm.contact.wechat_bind",
    }


def test_case_matrix_covers_every_declared_pair() -> None:
    assert len(MATRIX_CASES) == len(set(MATRIX_CASES))
    assert set(MATRIX_CASES) == {
        (permission, role) for permission in MATRIX.permissions for role in ALL_MATRIX_ROLES
    }
    granted = {(permission, role) for permission, role in MATRIX_CASES if role in MATRIX.permissions[permission]}
    assert granted == set(MATRIX.pairs)


def test_private_permissions_are_the_narrow_ones() -> None:
    # Guards against a well-meant widening that would hand PII or the binding to a user role.
    assert MATRIX.roles_for("crm.contact.wechat_bind") == frozenset({"service"})
    assert MATRIX.roles_for("crm.contact.delete") == frozenset({"org_admin", "ops_manager"})
    assert MATRIX.roles_for("crm.contact.merge") == frozenset({"org_admin", "ops_manager"})
    assert "service" not in MATRIX.roles_for("crm.contact.write")
    for field in MATRIX.fields.values():
        assert field.list_always_masked is True


def test_relational_invariants_of_the_matrix() -> None:
    assert MATRIX.pii_full_roles <= MATRIX.roles_for("crm.contact.pii")
    assert MATRIX.write_all_roles <= MATRIX.roles_for("crm.contact.write")
    assert MATRIX.write_owner_bound_roles <= MATRIX.roles_for("crm.contact.write")
    assert MATRIX.binding_callers <= MATRIX.roles_for("crm.contact.wechat_bind")
    assert MATRIX.site_bypass_roles <= MATRIX.roles_for("crm.contact.read")
    assert MATRIX.user_token_status == 403


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda doc: doc["permissions"]["crm.contact.read"].append("superuser"), "unknown roles"),
        (lambda doc: doc["permissions"].update({"crm.contact.export": ["org_admin"]}), "unsupported permission"),
        (lambda doc: doc["permissions"]["crm.contact.write"].append("sales"), None),  # valid: widening
        (lambda doc: doc["permissions"]["crm.contact.read"].append("viewer"), "lists a role twice"),
        (lambda doc: doc["field_rules"].pop("email"), "field_rules missing"),
        (lambda doc: doc["field_rules"]["mobile"].update({"plaintext_field": ""}), "plaintext_field"),
        (lambda doc: doc.pop("pii_scope"), "missing section"),
        (lambda doc: doc["pii_scope"].update({"account_manager_scope": "everyone"}), "account_manager_scope"),
        (lambda doc: doc["write_scope"].update({"all_roles": ["sales"]}), "write_scope grants a role"),
        (lambda doc: doc["wechat"].update({"binding_callers": ["org_admin"]}), "binding_callers"),
        (lambda doc: doc["wechat"].update({"user_token_status": 200}), "HTTP status code"),
        (lambda doc: doc["scope"].update({"bypass_roles": []}), "non-empty list"),
    ],
)
def test_loader_rejects_inconsistent_files(
    tmp_path: pathlib.Path, mutate: MatrixMutator, message: str | None
) -> None:
    path = _copy_file(tmp_path, mutate)
    if message is None:
        assert load_matrix(path).roles_for("crm.contact.write") == frozenset(
            {"org_admin", "ops_manager", "account_manager", "sales"}
        )
        return
    with pytest.raises(MatrixError, match=message):
        load_matrix(path)


def test_loader_reports_a_missing_file(tmp_path: pathlib.Path) -> None:
    with pytest.raises(MatrixError, match="not found"):
        load_matrix(tmp_path / "absent.yaml")


def test_loader_rejects_a_non_mapping_root(tmp_path: pathlib.Path) -> None:
    target = tmp_path / "list.yaml"
    target.write_text("- just\n- a list\n", encoding="utf-8")
    with pytest.raises(MatrixError, match="mapping"):
        load_matrix(target)


def test_packaged_file_is_the_loaded_one() -> None:
    assert load_matrix().permissions == MATRIX.permissions
