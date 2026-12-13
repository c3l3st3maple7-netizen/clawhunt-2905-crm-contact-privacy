"""CRM contact endpoints: scope, PII visibility, write rules and the service-only WeChat binding.

Route order matters: the literal paths (`/duplicates`, `/merge`) are registered before
`/{contact_id}` so a non-UUID segment never reaches the UUID path parameter.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from crm import errors
from crm.api.deps import get_principal, require_permission
from crm.db import get_session
from crm.iam import Principal
from crm.models import Company, Contact, ContactHistory
from crm.permissions import (
    MATRIX,
    PERM_DELETE,
    PERM_MERGE,
    PERM_READ,
    PERM_WECHAT_BIND,
    PERM_WRITE,
    VIEW_DETAIL,
    VIEW_LIST,
    allowed,
    apply_contact_scope,
    can_write_contact,
    contact_view,
    mask_email,
    mask_mobile,
    site_allowed,
)

router = APIRouter(prefix="/api/crm/contacts", tags=["crm-contacts"])

NameStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
MobileStr = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=5, max_length=20, pattern=r"^[0-9+\-() ]+$")
]
EmailStr = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=3, max_length=128, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    ),
]
TitleStr = Annotated[str, StringConstraints(strip_whitespace=True, max_length=64)]
ReasonStr = Annotated[str, StringConstraints(strip_whitespace=True, max_length=255)]
OpenidStr = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=4, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
]

PageSize = Annotated[int, Query(ge=1, le=100)]
PageNumber = Annotated[int, Query(ge=1)]

_FORMATTING = re.compile(r"[^0-9]")


def normalise_mobile(value: str) -> str:
    """Store one canonical mobile form so duplicate detection compares like with like."""
    return _FORMATTING.sub("", value)


def normalise_email(value: str) -> str:
    """Mail addresses are matched case-insensitively, so they are stored lower-cased."""
    return value.strip().lower()


class ContactIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: NameStr
    mobile: MobileStr
    email: EmailStr
    title: TitleStr = ""
    company_id: uuid.UUID | None = None
    site_id: uuid.UUID


class ContactPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: NameStr | None = None
    mobile: MobileStr | None = None
    email: EmailStr | None = None
    title: TitleStr | None = None


class MergeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: uuid.UUID
    target_id: uuid.UUID
    reason: ReasonStr = ""


class BindingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    openid: OpenidStr
    reason: ReasonStr = ""


def _load(
    session: Session, principal: Principal, contact_id: uuid.UUID, *, for_update: bool = False
) -> tuple[Contact, Company | None]:
    """Load a contact inside the caller's scope, or answer with the matrix's out-of-scope status."""
    query = apply_contact_scope(select(Contact), principal).where(Contact.id == contact_id)
    if for_update:
        query = query.with_for_update()
    contact = session.execute(query).scalar_one_or_none()
    if contact is None:
        raise errors.api_error(MATRIX.out_of_scope_status, errors.CONTACT_NOT_FOUND)
    company = session.get(Company, contact.company_id) if contact.company_id else None
    return contact, company


def _guard_write(principal: Principal, company: Company | None) -> None:
    if not can_write_contact(principal, company):
        raise errors.api_error(403, errors.COMPANY_NOT_ASSIGNED)


def _record(
    session: Session,
    contact: Contact,
    action: str,
    principal: Principal,
    reason: str = "",
    changed: str | None = None,
) -> None:
    session.add(
        ContactHistory(
            org_id=contact.org_id,
            site_id=contact.site_id,
            created_by=principal.user_id,
            contact_id=contact.id,
            action=action,
            reason=reason or None,
            changed_fields=changed,
        )
    )


def _companies_for(session: Session, rows: list[Contact]) -> dict[uuid.UUID, Company]:
    ids = {row.company_id for row in rows if row.company_id is not None}
    if not ids:
        return {}
    return {company.id: company for company in session.execute(select(Company).where(Company.id.in_(ids))).scalars()}


@router.get("/duplicates")
def duplicates(
    principal: Principal = Depends(require_permission(PERM_READ)),
    session: Session = Depends(get_session),
    mobile: str | None = None,
    email: str | None = None,
) -> dict[str, Any]:
    """Duplicate candidates by contact value.

    The answer is a list shape, so it stays masked for every role: a search box must not
    become the way to pull plaintext mobile numbers in bulk.
    """
    clauses = []
    if mobile:
        clauses.append(Contact.mobile == normalise_mobile(mobile))
    if email:
        clauses.append(Contact.email == normalise_email(email))
    if not clauses:
        raise errors.api_error(422, errors.MOBILE_OR_EMAIL_REQUIRED)
    rows = list(
        session.execute(apply_contact_scope(select(Contact), principal).where(or_(*clauses))).scalars()
    )
    companies = _companies_for(session, rows)
    return {
        "items": [contact_view(principal, row, companies.get(row.company_id), mode=VIEW_LIST) for row in rows]
    }


@router.get("")
def list_contacts(
    principal: Principal = Depends(require_permission(PERM_READ)),
    session: Session = Depends(get_session),
    company_id: uuid.UUID | None = None,
    q: str | None = None,
    page: PageNumber = 1,
    page_size: PageSize = 20,
) -> dict[str, Any]:
    scoped = apply_contact_scope(select(Contact), principal)
    if company_id:
        scoped = scoped.where(Contact.company_id == company_id)
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        scoped = scoped.where(Contact.name.ilike(f"%{escaped}%", escape="\\"))
    total = session.scalar(select(func.count()).select_from(scoped.subquery())) or 0
    rows = list(
        session.execute(
            scoped.order_by(Contact.name, Contact.id).offset((page - 1) * page_size).limit(page_size)
        ).scalars()
    )
    companies = _companies_for(session, rows)
    return {
        "items": [contact_view(principal, row, companies.get(row.company_id), mode=VIEW_LIST) for row in rows],
        "total": int(total),
        "page": page,
        "page_size": page_size,
    }


@router.post("", status_code=201)
def create_contact(
    payload: ContactIn,
    principal: Principal = Depends(require_permission(PERM_WRITE)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    company = session.get(Company, payload.company_id) if payload.company_id else None
    if payload.company_id is not None and (company is None or company.org_id != principal.org_id):
        raise errors.api_error(404, errors.COMPANY_NOT_FOUND)
    _guard_write(principal, company)
    if not site_allowed(principal, payload.site_id):
        raise errors.api_error(403, errors.SITE_OUT_OF_SCOPE)
    contact = Contact(
        org_id=principal.org_id,
        site_id=payload.site_id,
        created_by=principal.user_id,
        company_id=payload.company_id,
        name=payload.name,
        mobile=normalise_mobile(payload.mobile),
        email=normalise_email(payload.email),
        title=payload.title,
    )
    session.add(contact)
    session.flush()
    _record(session, contact, "created", principal)
    session.commit()
    return contact_view(principal, contact, company, mode=VIEW_DETAIL)


@router.post("/merge")
def merge_contacts(
    payload: MergeIn,
    principal: Principal = Depends(require_permission(PERM_MERGE)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    if payload.source_id == payload.target_id:
        raise errors.api_error(422, errors.MERGE_SAME_CONTACT)
    source, _ = _load(session, principal, payload.source_id, for_update=True)
    target, target_company = _load(session, principal, payload.target_id, for_update=True)
    if target.wechat_openid is None and source.wechat_openid is not None:
        # The surviving contact inherits the binding; release it on the fragment first so the
        # per-org uniqueness of wechat_openid is never violated mid-transaction.
        inherited = source.wechat_openid
        source.wechat_openid = None
        session.flush()
        target.wechat_openid = inherited
    source.merged_into_id = target.id
    source.deleted_at = datetime.now(UTC)
    _record(session, source, "merged_out", principal, payload.reason, changed=f"merged_into:{target.id}")
    _record(session, target, "merged_in", principal, payload.reason, changed=f"absorbed:{source.id}")
    session.commit()
    return contact_view(principal, target, target_company, mode=VIEW_DETAIL)


@router.get("/{contact_id}")
def get_contact(
    contact_id: uuid.UUID,
    principal: Principal = Depends(require_permission(PERM_READ)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    contact, company = _load(session, principal, contact_id)
    return contact_view(principal, contact, company, mode=VIEW_DETAIL)


@router.patch("/{contact_id}")
def update_contact(
    contact_id: uuid.UUID,
    payload: ContactPatch,
    principal: Principal = Depends(require_permission(PERM_WRITE)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    changes = payload.model_dump(exclude_none=True)
    if not changes:
        raise errors.api_error(422, errors.EMPTY_PATCH)
    contact, company = _load(session, principal, contact_id)
    _guard_write(principal, company)
    for field, value in changes.items():
        if field == "mobile":
            value = normalise_mobile(value)
        elif field == "email":
            value = normalise_email(value)
        setattr(contact, field, value)
    _record(session, contact, "updated", principal, changed=",".join(sorted(changes)))
    session.commit()
    return contact_view(principal, contact, company, mode=VIEW_DETAIL)


@router.delete("/{contact_id}")
def delete_contact(
    contact_id: uuid.UUID,
    principal: Principal = Depends(require_permission(PERM_DELETE)),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    contact, _ = _load(session, principal, contact_id)
    contact.deleted_at = datetime.now(UTC)
    # A deleted member releases the WeChat identity so it can bind again later.
    contact.wechat_openid = None
    _record(session, contact, "deleted", principal)
    session.commit()
    return {"id": str(contact_id), "deleted": True}


@router.get("/{contact_id}/history")
def contact_history(
    contact_id: uuid.UUID,
    principal: Principal = Depends(require_permission(PERM_READ)),
    session: Session = Depends(get_session),
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    """Audit trail. It holds no PII: only actions, the actor and changed field names."""
    _load(session, principal, contact_id)
    rows = list(
        session.execute(
            select(ContactHistory)
            .where(ContactHistory.contact_id == contact_id)
            .order_by(ContactHistory.created_at, ContactHistory.id)
            .limit(limit)
        ).scalars()
    )
    return {
        "items": [
            {
                "action": row.action,
                "reason": row.reason,
                "actor": str(row.created_by) if row.created_by else None,
                "changed_fields": row.changed_fields.split(",") if row.changed_fields else [],
                "at": row.created_at.isoformat(),
            }
            for row in rows
        ]
    }


@router.get("/{contact_id}/masked")
def masked_contact(
    contact_id: uuid.UUID,
    principal: Principal = Depends(require_permission(PERM_READ)),
    session: Session = Depends(get_session),
) -> dict[str, str]:
    """Masking helper for search screens: always masked, with the caller's PII capability echoed."""
    contact, _ = _load(session, principal, contact_id)
    return {
        "mobile_masked": mask_mobile(contact.mobile),
        "email_masked": mask_email(contact.email),
        "pii_permission": str(allowed(principal, MATRIX.fields["mobile"].plaintext_permission)).lower(),
    }


def _require_service_caller(principal: Principal) -> None:
    """WeChat binding is a backend integration, never a human session.

    The order is deliberate: caller-kind is checked before permission so an org_admin token
    answers `service_caller_only` (the ticket's AC) rather than `permission_denied`.
    """
    if not principal.is_service or not (principal.roles & MATRIX.binding_callers):
        raise errors.api_error(MATRIX.user_token_status, MATRIX.user_token_error)


@router.post("/{contact_id}/wechat-binding")
def bind_wechat(
    contact_id: uuid.UUID,
    payload: BindingIn,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _require_service_caller(principal)
    if not allowed(principal, PERM_WECHAT_BIND):
        raise errors.api_error(403, errors.PERMISSION_DENIED, permission=PERM_WECHAT_BIND)
    contact, company = _load(session, principal, contact_id, for_update=True)
    if contact.wechat_openid:
        raise errors.api_error(409, errors.ALREADY_BOUND)
    other = session.execute(
        select(Contact.id).where(
            Contact.org_id == principal.org_id,
            Contact.wechat_openid == payload.openid,
            Contact.id != contact.id,
        )
    ).scalar_one_or_none()
    if other is not None:
        raise errors.api_error(409, errors.OPENID_ALREADY_BOUND)
    contact.wechat_openid = payload.openid
    _record(session, contact, "wechat_bound", principal, payload.reason)
    try:
        session.commit()
    except IntegrityError:
        # Two service calls raced for the same openid; the unique constraint kept one winner.
        session.rollback()
        raise errors.api_error(409, errors.OPENID_ALREADY_BOUND) from None
    return {"id": str(contact.id), "wechat_bound": True, "company": company.name if company else None}


@router.delete("/{contact_id}/wechat-binding")
def unbind_wechat(
    contact_id: uuid.UUID,
    principal: Principal = Depends(get_principal),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    _require_service_caller(principal)
    if not allowed(principal, PERM_WECHAT_BIND):
        raise errors.api_error(403, errors.PERMISSION_DENIED, permission=PERM_WECHAT_BIND)
    contact, _ = _load(session, principal, contact_id, for_update=True)
    contact.wechat_openid = None
    _record(session, contact, "wechat_unbound", principal)
    session.commit()
    return {"id": str(contact.id), "wechat_bound": False}
