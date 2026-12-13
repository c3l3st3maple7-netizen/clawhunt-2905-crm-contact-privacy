"""Contact access policy: permission matrix, row scope and PII field visibility.

Everything here reads `crm/permissions/matrix/contact.yaml` through `loader`. The endpoints
never re-implement a rule; they call these functions, so a rule change lands in exactly one
place and the parameterised tests follow it automatically.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import Select

from crm.iam import Principal
from crm.models import Company, Contact
from crm.permissions.loader import MATRIX_PATH, Matrix, MatrixError, load_matrix

MATRIX: Matrix = load_matrix()

PERM_READ = "crm.contact.read"
PERM_WRITE = "crm.contact.write"
PERM_DELETE = "crm.contact.delete"
PERM_MERGE = "crm.contact.merge"
PERM_PII = "crm.contact.pii"
PERM_WECHAT_BIND = "crm.contact.wechat_bind"

VIEW_DETAIL = "detail"
VIEW_LIST = "list"

__all__ = [
    "MATRIX",
    "MATRIX_PATH",
    "PERM_DELETE",
    "PERM_MERGE",
    "PERM_PII",
    "PERM_READ",
    "PERM_WECHAT_BIND",
    "PERM_WRITE",
    "VIEW_DETAIL",
    "VIEW_LIST",
    "Matrix",
    "MatrixError",
    "allowed",
    "apply_contact_scope",
    "can_read_pii",
    "can_write_contact",
    "contact_view",
    "mask_email",
    "mask_mobile",
    "roles_for",
    "site_allowed",
]


def roles_for(permission: str) -> frozenset[str]:
    return MATRIX.roles_for(permission)


def allowed(principal: Principal, permission: str) -> bool:
    return bool(principal.roles & roles_for(permission))


def apply_contact_scope(query: Select[Any], principal: Principal) -> Select[Any]:
    """Restrict a contact query to rows the principal may see.

    The rule from the ticket: rows of the caller's org that are not deleted or merged away,
    and inside the caller's `site_ids` unless the matrix exempts the caller's roles from site
    filtering. Contacts that belong to no company need no special case: their own `site_id` is
    the column that decides, which is what "未关联企业的联系人按其 site_id 判断" means.
    """
    scoped = query.where(
        Contact.org_id == principal.org_id,
        Contact.deleted_at.is_(None),
        Contact.merged_into_id.is_(None),
    )
    if not (principal.roles & MATRIX.site_bypass_roles):
        scoped = scoped.where(Contact.site_id.in_(principal.site_ids))
    return scoped


def site_allowed(principal: Principal, site_id: uuid.UUID | None) -> bool:
    """True when the principal may place a row on this site."""
    if principal.roles & MATRIX.site_bypass_roles:
        return True
    return site_id is not None and site_id in principal.site_ids


def can_write_contact(principal: Principal, company: Company | None) -> bool:
    """Write guard for create/update.

    `all_roles` may write anywhere inside their scope; `owner_bound_roles` only for contacts of
    a company they own, so a contact with no company is out of reach for them.
    """
    roles = principal.roles
    if roles & MATRIX.write_all_roles:
        return True
    if roles & MATRIX.write_owner_bound_roles:
        owner_field = MATRIX.pii_owner_field
        owner = getattr(company, owner_field, None) if company is not None else None
        return owner is not None and owner == principal.user_id
    return False


def can_read_pii(principal: Principal, company: Company | None) -> bool:
    """Decide plaintext visibility for one contact, using its company for the AM boundary."""
    if not allowed(principal, MATRIX.fields["mobile"].plaintext_permission):
        return False
    if principal.roles & MATRIX.pii_full_roles:
        return True
    if "account_manager" not in principal.roles:
        return False
    if MATRIX.pii_account_manager_scope == "all":
        return True
    owner_field = MATRIX.pii_owner_field
    owner = getattr(company, owner_field, None) if company is not None else None
    return owner is not None and owner == principal.user_id


def mask_mobile(mobile: str | None) -> str:
    """`138****1234`: three leading digits and the last four. Anything shorter is fully hidden."""
    if not mobile:
        return "***"
    digits = re.sub(r"\D", "", mobile)
    if len(digits) < 7:
        return "***"
    return f"{digits[:3]}****{digits[-4:]}"


def mask_email(email: str | None) -> str:
    """`r***@example.com`; a value without a local part and domain is fully hidden."""
    if not email:
        return "***"
    local, _, domain = email.partition("@")
    if not local or not domain:
        return "***"
    return f"{local[:1]}***@{domain}"


def contact_view(
    principal: Principal,
    contact: Contact,
    company: Company | None,
    *,
    mode: str = VIEW_DETAIL,
) -> dict[str, Any]:
    """The only place a contact leaves the API.

    Plaintext keys are added only for a detail view of a caller allowed to see them; every
    other shape carries the masked keys alone. This is why the response never contains
    `"mobile": null`: an absent permission removes the field, it does not blank it.
    """
    view: dict[str, Any] = {
        "id": str(contact.id),
        "name": contact.name,
        "title": contact.title,
        "company_id": str(contact.company_id) if contact.company_id else None,
        "company_name": company.name if company else None,
        "site_id": str(contact.site_id) if contact.site_id else None,
        "wechat_bound": bool(contact.wechat_openid),
    }
    plaintext = mode == VIEW_DETAIL and can_read_pii(principal, company)
    for name, rule in MATRIX.fields.items():
        raw = contact.mobile if name == "mobile" else contact.email
        masked = mask_mobile(raw) if name == "mobile" else mask_email(raw)
        view[rule.masked_field] = masked
        if plaintext and not (mode == VIEW_LIST and rule.list_always_masked):
            view[rule.plaintext_field] = raw
    return view
