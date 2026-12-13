"""Uniform error envelope: `{"detail": {"error": "<code>", ...}}`."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

UNAUTHENTICATED = "unauthenticated"
PERMISSION_DENIED = "permission_denied"
CONTACT_NOT_FOUND = "contact_not_found"
COMPANY_NOT_FOUND = "company_not_found"
COMPANY_NOT_ASSIGNED = "company_not_assigned"
SITE_OUT_OF_SCOPE = "site_out_of_scope"
SERVICE_CALLER_ONLY = "service_caller_only"
ALREADY_BOUND = "already_bound"
OPENID_ALREADY_BOUND = "openid_already_bound"
MERGE_SAME_CONTACT = "merge_same_contact"
MOBILE_OR_EMAIL_REQUIRED = "mobile_or_email_required"
EMPTY_PATCH = "empty_patch"


def api_error(status_code: int, error: str, **extra: Any) -> HTTPException:
    detail: dict[str, Any] = {"error": error}
    detail.update(extra)
    return HTTPException(status_code=status_code, detail=detail)
