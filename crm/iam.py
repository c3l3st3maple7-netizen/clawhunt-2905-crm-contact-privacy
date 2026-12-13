"""IAM stub for S2-CRM-050 (the real identity ticket is S2-IAM; a stub is allowed).

A `Principal` is what the platform's verified token resolves to. Two facts travel on the
token: which roles the subject holds and whether the token is a *user* token or a *service*
token. The caller cannot choose either; that is why the WeChat binding endpoints read
`principal.token_kind` and not a request header.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

TokenKind = Literal["user", "service"]

# Role vocabulary of this ticket. The permission matrix in crm/permissions/matrix/contact.yaml
# decides what each role may do; this set only says which role names exist.
KNOWN_ROLES: frozenset[str] = frozenset(
    {"org_admin", "ops_manager", "account_manager", "sales", "finance", "viewer", "service"}
)


@dataclass(frozen=True)
class Principal:
    """Verified caller identity."""

    user_id: uuid.UUID
    org_id: uuid.UUID
    roles: frozenset[str] = field(default_factory=frozenset)
    site_ids: frozenset[uuid.UUID] = field(default_factory=frozenset)
    token_kind: TokenKind = "user"

    def __post_init__(self) -> None:
        if not self.roles:
            raise ValueError("principal needs at least one role")
        unknown = self.roles - KNOWN_ROLES
        if unknown:
            raise ValueError(f"unknown roles: {sorted(unknown)}")
        if self.token_kind not in ("user", "service"):
            raise ValueError(f"invalid token_kind: {self.token_kind}")
        # A role that only a backend integration may hold can never arrive on a user token.
        if ("service" in self.roles) != (self.token_kind == "service"):
            raise ValueError("the service role and a service token must travel together")

    @property
    def is_service(self) -> bool:
        return self.token_kind == "service"

    @property
    def unrestricted_sites(self) -> bool:
        return "org_admin" in self.roles


class StubDirectory:
    """Maps an opaque stub token to a principal.

    Production replaces this with the S2-IAM middleware, which verifies a signed JWT and puts
    the principal on `request.state.principal`. The stub deliberately lives behind this one
    class so the swap touches a single import.
    """

    def __init__(self, users: Mapping[str, Principal]) -> None:
        self._users = dict(users)

    def resolve(self, token: str | None) -> Principal | None:
        if not token:
            return None
        return self._users.get(token)
