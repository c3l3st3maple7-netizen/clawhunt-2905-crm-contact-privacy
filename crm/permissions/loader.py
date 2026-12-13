"""Load and structurally validate the contact permission matrix.

The YAML file is the single source of truth: no Python module keeps a second copy of the
role/permission table, so a rule cannot drift between documentation, code and tests.
Loading fails loudly on an inconsistent file instead of silently granting or denying less.
"""

from __future__ import annotations

import pathlib
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import yaml

from crm.iam import KNOWN_ROLES

MATRIX_PATH = pathlib.Path(__file__).resolve().parent / "matrix" / "contact.yaml"

FIELD_NAMES = ("mobile", "email")
ACCOUNT_MANAGER_SCOPES = ("own_company", "all")

# The permissions the endpoints gate on. The matrix decides who holds each one, but a typo in a
# permission name would silently gate nothing, so the vocabulary itself is checked here.
SUPPORTED_PERMISSIONS: frozenset[str] = frozenset(
    {
        "crm.contact.read",
        "crm.contact.write",
        "crm.contact.delete",
        "crm.contact.merge",
        "crm.contact.pii",
        "crm.contact.wechat_bind",
    }
)


class MatrixError(ValueError):
    """The matrix file is structurally invalid."""


@dataclass(frozen=True)
class FieldRule:
    name: str
    plaintext_permission: str
    plaintext_field: str
    masked_field: str
    list_always_masked: bool


@dataclass(frozen=True)
class Matrix:
    version: int
    obj: str
    permissions: Mapping[str, frozenset[str]]
    fields: Mapping[str, FieldRule]
    pii_full_roles: frozenset[str]
    pii_account_manager_scope: str
    pii_owner_field: str
    write_all_roles: frozenset[str]
    write_owner_bound_roles: frozenset[str]
    binding_callers: frozenset[str]
    user_token_status: int
    user_token_error: str
    site_bypass_roles: frozenset[str]
    site_column: str
    out_of_scope_status: int
    unaffiliated_follow_site: bool

    def roles_for(self, permission: str) -> frozenset[str]:
        return self.permissions.get(permission, frozenset())

    @property
    def pairs(self) -> frozenset[tuple[str, str]]:
        """Every (permission, role) combination the matrix declares."""
        return frozenset(
            (permission, role) for permission, roles in self.permissions.items() for role in roles
        )


def _roles(raw: Any, where: str) -> frozenset[str]:
    if not isinstance(raw, list) or not raw or not all(isinstance(item, str) for item in raw):
        raise MatrixError(f"{where} must be a non-empty list of role names")
    unknown = set(raw) - KNOWN_ROLES
    if unknown:
        raise MatrixError(f"{where} mentions unknown roles: {sorted(unknown)}")
    if len(set(raw)) != len(raw):
        raise MatrixError(f"{where} lists a role twice")
    return frozenset(raw)


def _section(document: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = document.get(key)
    if not isinstance(value, Mapping):
        raise MatrixError(f"missing section: {key}")
    return value


def _int(document: Mapping[str, Any], key: str, default: int) -> int:
    value = document.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or not 400 <= value <= 599:
        raise MatrixError(f"{key} must be an HTTP status code")
    return value


def load_matrix(path: pathlib.Path | None = None) -> Matrix:
    matrix_path = path or MATRIX_PATH
    try:
        document = yaml.safe_load(matrix_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:  # pragma: no cover - packaging guard
        raise MatrixError(f"matrix file not found: {matrix_path}") from exc
    if not isinstance(document, Mapping):
        raise MatrixError("matrix root must be a mapping")

    permissions_raw = _section(document, "permissions")
    permissions: dict[str, frozenset[str]] = {}
    for permission, roles_raw in permissions_raw.items():
        if not isinstance(permission, str) or permission not in SUPPORTED_PERMISSIONS:
            raise MatrixError(f"unsupported permission name: {permission!r}")
        permissions[permission] = _roles(roles_raw, f"permissions.{permission}")
    missing_permissions = SUPPORTED_PERMISSIONS - set(permissions)
    if missing_permissions:
        raise MatrixError(f"matrix does not declare: {sorted(missing_permissions)}")

    fields_raw = _section(document, "field_rules")
    fields: dict[str, FieldRule] = {}
    for name, rule_raw in fields_raw.items():
        if name not in FIELD_NAMES:
            raise MatrixError(f"unexpected privacy field: {name!r}")
        if not isinstance(rule_raw, Mapping):
            raise MatrixError(f"field_rules.{name} must be a mapping")
        plaintext_permission = rule_raw.get("plaintext_permission")
        if plaintext_permission not in permissions:
            raise MatrixError(
                f"field_rules.{name}.plaintext_permission must name a declared permission"
            )
        fields[name] = FieldRule(
            name=name,
            plaintext_permission=str(plaintext_permission),
            plaintext_field=str(rule_raw.get("plaintext_field", "")),
            masked_field=str(rule_raw.get("masked_field", "")),
            list_always_masked=bool(rule_raw.get("list_always_masked", True)),
        )
        if not fields[name].plaintext_field or not fields[name].masked_field:
            raise MatrixError(f"field_rules.{name} needs plaintext_field and masked_field")
    missing_fields = set(FIELD_NAMES) - set(fields)
    if missing_fields:  # pragma: no cover - guard for a half-edited file
        raise MatrixError(f"field_rules missing: {sorted(missing_fields)}")

    pii_scope = _section(document, "pii_scope")
    write_scope = _section(document, "write_scope")
    wechat = _section(document, "wechat")
    scope = _section(document, "scope")

    pii_account_manager_scope = str(pii_scope.get("account_manager_scope", "own_company"))
    if pii_account_manager_scope not in ACCOUNT_MANAGER_SCOPES:
        raise MatrixError(f"pii_scope.account_manager_scope invalid: {pii_account_manager_scope}")

    write_all_roles = _roles(write_scope.get("all_roles"), "write_scope.all_roles")
    write_owner_roles = _roles(write_scope.get("owner_bound_roles"), "write_scope.owner_bound_roles")
    if not (write_all_roles | write_owner_roles) <= permissions["crm.contact.write"]:
        raise MatrixError("write_scope grants a role that crm.contact.write does not list")

    binding_callers = _roles(wechat.get("binding_callers"), "wechat.binding_callers")
    if not binding_callers <= permissions["crm.contact.wechat_bind"]:
        raise MatrixError("wechat.binding_callers must be a subset of crm.contact.wechat_bind")

    return Matrix(
        version=int(document.get("version", 1)),
        obj=str(document.get("object", "contact")),
        permissions=permissions,
        fields=fields,
        pii_full_roles=_roles(pii_scope.get("full_roles"), "pii_scope.full_roles"),
        pii_account_manager_scope=pii_account_manager_scope,
        pii_owner_field=str(pii_scope.get("own_company_field", "owner_user_id")),
        write_all_roles=write_all_roles,
        write_owner_bound_roles=write_owner_roles,
        binding_callers=binding_callers,
        user_token_status=_int(wechat, "user_token_status", 403),
        user_token_error=str(wechat.get("user_token_error", "service_caller_only")),
        site_bypass_roles=_roles(scope.get("bypass_roles"), "scope.bypass_roles"),
        site_column=str(scope.get("site_column", "site_id")),
        out_of_scope_status=_int(scope, "out_of_scope_status", 404),
        unaffiliated_follow_site=bool(scope.get("unaffiliated_contacts_follow_site", True)),
    )
