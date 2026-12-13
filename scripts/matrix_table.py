#!/usr/bin/env python3
"""Render the README permission table from contact.yaml, so docs cannot drift from the matrix.

    PYTHONPATH=. python3 scripts/matrix_table.py

It reads the YAML directly (no database, no engine), so it runs anywhere.
"""

from __future__ import annotations

from crm.iam import KNOWN_ROLES
from crm.permissions.loader import load_matrix

MATRIX = load_matrix()

ROLE_ORDER = ["org_admin", "ops_manager", "account_manager", "sales", "finance", "viewer", "service"]
PERMISSION_ORDER = [
    "crm.contact.read",
    "crm.contact.write",
    "crm.contact.delete",
    "crm.contact.merge",
    "crm.contact.pii",
    "crm.contact.wechat_bind",
]
NOTES = {
    ("crm.contact.write", "account_manager"): "限负责企业",
    ("crm.contact.pii", "account_manager"): "限负责企业",
}


def main() -> None:
    assert set(ROLE_ORDER) == set(KNOWN_ROLES)
    assert set(PERMISSION_ORDER) == set(MATRIX.permissions)
    print("| 权限 | " + " | ".join(ROLE_ORDER) + " |")
    print("| --- | " + " | ".join("---" for _ in ROLE_ORDER) + " |")
    for permission in PERMISSION_ORDER:
        cells = [
            NOTES.get((permission, role), "✔") if role in MATRIX.permissions[permission] else "—"
            for role in ROLE_ORDER
        ]
        print(f"| `{permission}` | " + " | ".join(cells) + " |")


if __name__ == "__main__":
    main()
