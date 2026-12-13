"""Application factory."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import FastAPI

from crm import __version__
from crm.api import contacts
from crm.iam import Principal, StubDirectory


def create_app(users: Mapping[str, Principal] | None = None) -> FastAPI:
    """Build the API.

    `users` wires the S2-IAM stub; production passes nothing and lets the S2-IAM middleware
    populate `app.state.iam`. Until then an unauthenticated instance answers 401 for every
    contact route, which is the safe default.
    """
    app = FastAPI(title="crm-contact-privacy", version=__version__)
    app.state.iam = StubDirectory(users or {})
    app.include_router(contacts.router)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, Any]:
        return {"status": "ok", "version": __version__}

    return app


app = create_app()
