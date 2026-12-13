"""Shared fixtures data and helpers for the S2-CRM-050 test suite.

All names, numbers and e-mail addresses below are fictional test data.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from crm.iam import Principal
from crm.models import Company, Contact
from crm.permissions import MATRIX

ORG_A = uuid.UUID("a0000000-0000-4000-8000-000000000001")
ORG_B = uuid.UUID("b0000000-0000-4000-8000-000000000002")
S1 = uuid.UUID("51000000-0000-4000-8000-000000000001")
S2 = uuid.UUID("52000000-0000-4000-8000-000000000002")
S3 = uuid.UUID("53000000-0000-4000-8000-000000000003")
SB = uuid.UUID("5b000000-0000-4000-8000-000000000004")

U_ADMIN = uuid.UUID("e0000000-0000-4000-8000-000000000001")
U_OPS = uuid.UUID("e0000000-0000-4000-8000-000000000002")
U_AM = uuid.UUID("e0000000-0000-4000-8000-000000000003")
U_SALES = uuid.UUID("e0000000-0000-4000-8000-000000000004")
U_FIN = uuid.UUID("e0000000-0000-4000-8000-000000000005")
U_VIEWER = uuid.UUID("e0000000-0000-4000-8000-000000000006")
U_SERVICE = uuid.UUID("e0000000-0000-4000-8000-000000000007")
U_OTHER = uuid.UUID("e0000000-0000-4000-8000-000000000008")
U_VIEWER_S3 = uuid.UUID("e0000000-0000-4000-8000-000000000009")

C1 = uuid.UUID("c1000000-0000-4000-8000-000000000001")  # owned by the account manager
C2 = uuid.UUID("c2000000-0000-4000-8000-000000000002")  # owned by the ops manager
C3 = uuid.UUID("c3000000-0000-4000-8000-000000000003")  # owned by the org admin
C4 = uuid.UUID("c4000000-0000-4000-8000-000000000004")  # another org
C5 = uuid.UUID("c5000000-0000-4000-8000-000000000005")  # site S3

K1 = uuid.UUID("f1000000-0000-4000-8000-000000000001")  # S1 · C1
K2 = uuid.UUID("f2000000-0000-4000-8000-000000000002")  # S1 · C2
K3 = uuid.UUID("f3000000-0000-4000-8000-000000000003")  # S2 · C3
K4 = uuid.UUID("f4000000-0000-4000-8000-000000000004")  # S1 · no company
K5 = uuid.UUID("f5000000-0000-4000-8000-000000000005")  # S3 · C5
K6 = uuid.UUID("f6000000-0000-4000-8000-000000000006")  # another org
K7 = uuid.UUID("f7000000-0000-4000-8000-000000000007")  # soft-deleted
K8 = uuid.UUID("f8000000-0000-4000-8000-000000000008")  # merged into K1

PLAIN_MOBILE = "13800001234"
PLAIN_EMAIL = "rui.chen@example.com"
MASKED_MOBILE = "138****1234"
MASKED_EMAIL = "r***@example.com"

USERS: dict[str, Principal] = {
    "admin": Principal(U_ADMIN, ORG_A, frozenset({"org_admin"}), frozenset({S1, S2})),
    "ops": Principal(U_OPS, ORG_A, frozenset({"ops_manager"}), frozenset({S1, S2})),
    "am": Principal(U_AM, ORG_A, frozenset({"account_manager"}), frozenset({S1, S2})),
    "sales": Principal(U_SALES, ORG_A, frozenset({"sales"}), frozenset({S1, S2})),
    "finance": Principal(U_FIN, ORG_A, frozenset({"finance"}), frozenset({S1, S2})),
    "viewer": Principal(U_VIEWER, ORG_A, frozenset({"viewer"}), frozenset({S1, S2})),
    "viewer_s1": Principal(U_VIEWER, ORG_A, frozenset({"viewer"}), frozenset({S1})),
    "viewer_s3": Principal(U_VIEWER_S3, ORG_A, frozenset({"viewer"}), frozenset({S3})),
    "service": Principal(
        U_SERVICE, ORG_A, frozenset({"service"}), frozenset({S1, S2}), token_kind="service"
    ),
    "other": Principal(U_OTHER, ORG_B, frozenset({"viewer"}), frozenset({SB})),
}

# One fixture principal per role named in the matrix, so no role is untestable.
ROLE_USER: dict[str, str] = {
    "org_admin": "admin",
    "ops_manager": "ops",
    "account_manager": "am",
    "sales": "sales",
    "finance": "finance",
    "viewer": "viewer",
    "service": "service",
}

ALL_MATRIX_ROLES: tuple[str, ...] = tuple(sorted({role for roles in MATRIX.permissions.values() for role in roles}))

# The full cross product of declared permissions and known roles: every cell of the table has a
# case, so a permission that is granted too widely fails as loudly as one that is missing.
MATRIX_CASES: tuple[tuple[str, str], ...] = tuple(
    (permission, role) for permission in sorted(MATRIX.permissions) for role in ALL_MATRIX_ROLES
)

# Permissions whose denial is answered with a status code rather than by omitting a field.
STATUS_GATED_PERMISSIONS = frozenset(
    {
        "crm.contact.read",
        "crm.contact.write",
        "crm.contact.delete",
        "crm.contact.merge",
        "crm.contact.wechat_bind",
    }
)


def matrix_grants(permission: str, role: str) -> bool:
    return role in MATRIX.permissions[permission]


def seed(session: Session) -> None:
    session.execute(text("TRUNCATE crm_contact_history, crm_contact, crm_stub_company CASCADE"))
    now = datetime.now(UTC)
    session.add_all(
        [
            Company(id=C1, org_id=ORG_A, site_id=S1, name="闻溪科技", owner_user_id=U_AM),
            Company(id=C2, org_id=ORG_A, site_id=S1, name="岚图供应链", owner_user_id=U_OPS),
            Company(id=C3, org_id=ORG_A, site_id=S2, name="栖梧设计", owner_user_id=U_ADMIN),
            Company(id=C4, org_id=ORG_B, site_id=SB, name="外部企业", owner_user_id=U_OTHER),
            Company(id=C5, org_id=ORG_A, site_id=S3, name="沉舟咨询", owner_user_id=U_ADMIN),
        ]
    )
    session.flush()
    session.add_all(
        [
            Contact(
                id=K1, org_id=ORG_A, site_id=S1, company_id=C1, name="陈瑞",
                mobile=PLAIN_MOBILE, email=PLAIN_EMAIL, title="采购总监",
            ),
            Contact(
                id=K2, org_id=ORG_A, site_id=S1, company_id=C2, name="顾岚",
                mobile="13900002222", email="gu.lan@example.com", title="行政经理",
            ),
            Contact(
                id=K3, org_id=ORG_A, site_id=S2, company_id=C3, name="苏栖",
                mobile="13700003333", email="su.qi@example.com", title="创始人",
            ),
            Contact(
                id=K4, org_id=ORG_A, site_id=S1, company_id=None, name="未挂企业",
                mobile="13600004444", email="no.company@example.com", title="访客",
            ),
            Contact(
                id=K5, org_id=ORG_A, site_id=S3, company_id=C5, name="沈孤",
                mobile="13400006666", email="shen.gu@example.com", title="顾问",
            ),
            Contact(
                id=K6, org_id=ORG_B, site_id=SB, company_id=C4, name="外部队",
                mobile="13500005555", email="outside@example.com", title="联络人",
            ),
            Contact(
                id=K7, org_id=ORG_A, site_id=S1, company_id=C1, name="已删除",
                mobile="13100007777", email="deleted@example.com", title="",
                deleted_at=now,
            ),
            Contact(
                id=K8, org_id=ORG_A, site_id=S1, company_id=C1, name="重复",
                mobile="13200008888", email="merged@example.com", title="",
                merged_into_id=K1, deleted_at=now,
            ),
        ]
    )
    session.commit()


@dataclass(frozen=True)
class Outcome:
    """One HTTP answer, kept as the three things the assertions look at."""

    status: int
    body: Any
    text: str

    @property
    def error(self) -> str | None:
        detail = self.body.get("detail") if isinstance(self.body, dict) else None
        if isinstance(detail, dict):
            return detail.get("error")
        return None


def call(
    client: TestClient,
    method: str,
    path: str,
    *,
    user: str | None = None,
    json: Any | None = None,
    headers: dict[str, str] | None = None,
) -> Outcome:
    """Issue one request as `user` (the S2-IAM stub token)."""
    merged = dict(headers or {})
    if user is not None:
        merged["X-User-Id"] = user
    response = client.request(method.upper(), path, json=json, headers=merged)
    try:
        body: Any = response.json()
    except ValueError:  # pragma: no cover - every route answers JSON
        body = None
    return Outcome(status=response.status_code, body=body, text=response.text)


def exercise_permission(client: TestClient, permission: str, role: str) -> Outcome:
    """Perform the representative action for one matrix cell."""
    if role not in ROLE_USER:  # pragma: no cover - guarded by the contract test
        raise AssertionError(f"no fixture principal for role {role}")
    user = ROLE_USER[role]
    if permission == "crm.contact.read":
        return call(client, "get", f"/api/crm/contacts/{K1}", user=user)
    if permission == "crm.contact.write":
        return call(client, "patch", f"/api/crm/contacts/{K1}", user=user, json={"title": "采购负责人"})
    if permission == "crm.contact.delete":
        return call(client, "delete", f"/api/crm/contacts/{K1}", user=user)
    if permission == "crm.contact.merge":
        return call(
            client,
            "post",
            "/api/crm/contacts/merge",
            user=user,
            json={"source_id": str(K4), "target_id": str(K1), "reason": "dup"},
        )
    if permission == "crm.contact.pii":
        # K1 belongs to the company the account manager owns, so the plaintext answer is
        # exactly what the permission promises for every role that holds it.
        return call(client, "get", f"/api/crm/contacts/{K1}", user=user)
    if permission == "crm.contact.wechat_bind":
        return call(
            client,
            "post",
            f"/api/crm/contacts/{K1}/wechat-binding",
            user=user,
            json={"openid": "openid-case-cell"},
        )
    raise AssertionError(f"no action defined for permission {permission}")  # pragma: no cover


def permission_granted(permission: str, outcome: Outcome) -> bool:
    """Did the answer behave as if the permission were held?"""
    if permission == "crm.contact.pii":
        return isinstance(outcome.body, dict) and "mobile" in outcome.body
    return outcome.status < 400
