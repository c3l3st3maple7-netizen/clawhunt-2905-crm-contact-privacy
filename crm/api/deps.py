"""Request dependencies: caller identity and permission gates."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import Depends, Header, Request

from crm import errors
from crm.iam import Principal, StubDirectory
from crm.permissions import allowed


def get_iam(request: Request) -> StubDirectory:
    directory: StubDirectory = request.app.state.iam
    return directory


def get_principal(
    request: Request,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
) -> Principal:
    """Resolve the verified caller.

    `X-User-Id` is the seam for the S2-IAM stub only. In production the S2-IAM middleware
    verifies the signed JWT, resolves roles and site_ids from the identity service, and sets
    `request.state.principal`; nothing a client sends is trusted.
    """
    principal = get_iam(request).resolve(x_user_id)
    if principal is None:
        raise errors.api_error(401, errors.UNAUTHENTICATED)
    return principal


def require_permission(permission: str) -> Callable[..., Principal]:
    """Dependency factory: 403 `permission_denied` unless the matrix grants the permission."""

    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if not allowed(principal, permission):
            raise errors.api_error(403, errors.PERMISSION_DENIED, permission=permission)
        return principal

    return dependency
