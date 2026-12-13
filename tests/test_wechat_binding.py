"""AC 3 and the WeChat binding rules: the service caller only, uniqueness, and concurrency."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from crm.main import create_app
from crm.models import Contact, ContactHistory
from crm.permissions import MATRIX
from tests.support import K1, K2, K6, PLAIN_MOBILE, USERS, call


def bind(client: TestClient, contact: Any, openid: str, *, user: str = "service") -> Any:
    return call(
        client,
        "post",
        f"/api/crm/contacts/{contact}/wechat-binding",
        user=user,
        json={"openid": openid, "reason": "member binding"},
    )


def test_ac3_org_admin_user_token_is_rejected(client: TestClient) -> None:
    outcome = bind(client, K1, "openid-admin", user="admin")
    assert outcome.status == 403
    assert outcome.error == MATRIX.user_token_error == "service_caller_only"


@pytest.mark.parametrize("role", ["ops_manager", "account_manager", "sales", "finance", "viewer"])
def test_every_non_service_role_is_rejected(client: TestClient, role: str) -> None:
    from tests.support import ROLE_USER

    outcome = bind(client, K1, "openid-role", user=ROLE_USER[role])
    assert outcome.status == 403
    assert outcome.error == MATRIX.user_token_error


def test_a_spoofed_client_kind_header_grants_nothing(client: TestClient) -> None:
    outcome = call(
        client,
        "post",
        f"/api/crm/contacts/{K1}/wechat-binding",
        user="admin",
        json={"openid": "openid-spoof"},
        headers={"X-Client-Kind": "service", "X-Role": "service"},
    )
    assert outcome.status == 403 and outcome.error == "service_caller_only"


def test_ac3_service_caller_binds_and_the_detail_reflects_it(client: TestClient) -> None:
    outcome = bind(client, K1, "openid-member-1")
    assert outcome.status == 200
    assert outcome.body == {"id": str(K1), "wechat_bound": True, "company": "闻溪科技"}
    detail = call(client, "get", f"/api/crm/contacts/{K1}", user="admin").body
    assert detail["wechat_bound"] is True
    assert "openid-member-1" not in call(client, "get", f"/api/crm/contacts/{K1}", user="admin").text


def test_binding_twice_is_a_conflict(client: TestClient) -> None:
    assert bind(client, K1, "openid-member-1").status == 200
    again = bind(client, K1, "openid-member-2")
    assert again.status == 409 and again.error == "already_bound"


def test_the_same_openid_cannot_bind_two_contacts(client: TestClient) -> None:
    assert bind(client, K1, "openid-shared").status == 200
    second = bind(client, K2, "openid-shared")
    assert second.status == 409 and second.error == "openid_already_bound"


def test_binding_out_of_scope_contact_is_404(client: TestClient) -> None:
    assert bind(client, K6, "openid-other-org").status == 404


def test_binding_unknown_contact_is_404(client: TestClient) -> None:
    assert bind(client, "ffffffff-0000-4000-8000-000000000000", "openid-none").status == 404


def test_unbind_is_idempotent(client: TestClient) -> None:
    assert bind(client, K1, "openid-member-1").status == 200
    first = call(client, "delete", f"/api/crm/contacts/{K1}/wechat-binding", user="service")
    second = call(client, "delete", f"/api/crm/contacts/{K1}/wechat-binding", user="service")
    assert first.status == 200 and second.status == 200
    assert first.body["wechat_bound"] is False
    assert call(client, "get", f"/api/crm/contacts/{K1}", user="admin").body["wechat_bound"] is False


def test_unbind_requires_the_service_caller_too(client: TestClient) -> None:
    outcome = call(client, "delete", f"/api/crm/contacts/{K1}/wechat-binding", user="admin")
    assert outcome.status == 403 and outcome.error == "service_caller_only"


def test_deleting_a_contact_releases_the_openid(client: TestClient) -> None:
    assert bind(client, K1, "openid-released").status == 200
    assert call(client, "delete", f"/api/crm/contacts/{K1}", user="admin").status == 200
    assert bind(client, K2, "openid-released").status == 200


def test_merge_moves_the_binding_to_the_surviving_contact(client: TestClient, session: Session) -> None:
    assert bind(client, K2, "openid-merge").status == 200
    merged = call(
        client,
        "post",
        "/api/crm/contacts/merge",
        user="admin",
        json={"source_id": str(K2), "target_id": str(K1)},
    )
    assert merged.status == 200
    session.expire_all()
    assert session.get(Contact, K2).wechat_openid is None  # type: ignore[union-attr]
    assert session.get(Contact, K1).wechat_openid == "openid-merge"  # type: ignore[union-attr]


def test_binding_writes_an_audit_row(client: TestClient, session: Session) -> None:
    assert bind(client, K1, "openid-audit").status == 200
    actions = [
        row.action
        for row in session.execute(
            select(ContactHistory).where(ContactHistory.contact_id == K1).order_by(ContactHistory.created_at)
        ).scalars()
    ]
    assert actions == ["wechat_bound"]
    assert "openid-audit" not in str([row.reason for row in session.execute(select(ContactHistory)).scalars()])


def test_concurrent_binds_for_one_openid_leave_exactly_one_binding(session: Session) -> None:
    app = create_app(USERS)
    with TestClient(app) as first, TestClient(app) as second, ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(bind, first, K1, "openid-race"),
            pool.submit(bind, second, K2, "openid-race"),
        ]
        statuses = sorted(future.result().status for future in futures)
    assert statuses == [200, 409]
    session.expire_all()
    bound = session.scalar(
        select(func.count()).select_from(Contact).where(Contact.wechat_openid == "openid-race")
    )
    assert bound == 1


def test_binding_does_not_leak_plaintext(client: TestClient) -> None:
    outcome = bind(client, K1, "openid-privacy")
    assert PLAIN_MOBILE not in outcome.text
