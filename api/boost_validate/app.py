"""FastAPI application: POST /validate over the BOOST schemas.

Response contract (fixed; integrators build retry handling against it):

    200  {"status": "valid",   "errors": [], "boost_schema": "<pin>"}
    422  {"status": "invalid", "errors": [{entity, index, path, message, validator}, ...],
          "boost_schema": "<pin>"}
    401  bad or missing bearer token -> alert, do not retry
    5xx  service unavailable -> retry with backoff

Schema version: every /validate response names the pinned BOOST schema in
``boost_schema``. A caller may declare the version it was built against in
the optional ``X-BOOST-Schema`` request header; when that differs from the
pin the response also carries a ``notice`` string. The header is never
required and a mismatch never changes the status: the document is validated
against the pin either way.

Auth: ``Authorization: Bearer <token>``. Accepted tokens come from the
``VALIDATE_TOKENS`` environment variable, comma-separated, one per calling
environment. With no tokens configured every request is refused (fail closed).
"""

from __future__ import annotations

import json
import logging
import os
import secrets
from typing import Any

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse

from . import __version__
from .schemas import SchemaRegistry, schema_version

log = logging.getLogger("boost_validate")

TITLE = "BOOST validate"
DESCRIPTION = (
    "Stateless validation of BOOST entity documents against the pinned BOOST "
    "JSON Schemas. Send `{\"<entity>\": <object> | [<object>, ...], ...}` with a "
    "bearer token; receive `{\"status\": \"valid\"|\"invalid\", \"errors\": [...]}`."
)


def _tokens() -> list[str]:
    raw = os.environ.get("VALIDATE_TOKENS", "")
    return [t.strip() for t in raw.split(",") if t.strip()]


def _unauthorized(detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=401,
        content={"status": "unauthorized", "errors": [{"message": detail}]},
        headers={"WWW-Authenticate": "Bearer"},
    )


async def require_token(request: Request) -> None:
    header = request.headers.get("authorization", "")
    scheme, _, presented = header.partition(" ")
    if scheme.lower() != "bearer" or not presented.strip():
        raise _AuthFailure("missing bearer token")
    presented = presented.strip()
    for token in _tokens():
        if secrets.compare_digest(presented, token):
            return
    raise _AuthFailure("invalid bearer token")


class _AuthFailure(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


SCHEMA_HEADER = "x-boost-schema"


def _with_version(content: dict[str, Any], declared: str | None) -> dict[str, Any]:
    """Add the pin, and a notice when the caller declared a different version."""
    pin = schema_version()
    content["boost_schema"] = pin
    if declared and declared != pin:
        content["notice"] = (
            f"caller declared BOOST schema {declared}; this service validates against {pin}"
        )
    return content


def create_app(registry: SchemaRegistry | None = None) -> FastAPI:
    registry = registry or SchemaRegistry()
    if not _tokens():
        log.warning("VALIDATE_TOKENS is empty: every /validate request will be refused (401)")

    app = FastAPI(title=TITLE, description=DESCRIPTION, version=__version__)
    app.state.registry = registry

    @app.exception_handler(_AuthFailure)
    async def _auth_failure(_: Request, exc: _AuthFailure) -> JSONResponse:
        return _unauthorized(exc.detail)

    @app.get("/health", tags=["meta"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/version", tags=["meta"])
    async def version() -> dict[str, Any]:
        return {
            "service": __version__,
            "boost_schema": schema_version(),
            "entities": len(registry.entities),
        }

    @app.get("/entities", tags=["meta"])
    async def entities() -> dict[str, Any]:
        return {"boost_schema": schema_version(), "entities": registry.entities}

    @app.post(
        "/validate",
        tags=["validate"],
        dependencies=[Depends(require_token)],
        responses={
            200: {"description": "Every entity in the document validates."},
            401: {"description": "Bad or missing bearer token. Alert; do not retry."},
            422: {"description": "At least one entity fails validation. Fix; do not retry unchanged."},
        },
    )
    async def validate(request: Request) -> JSONResponse:
        raw = await request.body()
        declared = (request.headers.get(SCHEMA_HEADER) or "").strip()[:32] or None
        if declared:
            log.info("caller declared BOOST schema %s (pin %s)", declared, schema_version())
        try:
            document = json.loads(raw) if raw else None
        except json.JSONDecodeError as exc:
            return JSONResponse(
                status_code=422,
                content=_with_version(
                    {
                        "status": "invalid",
                        "errors": [
                            {
                                "entity": "<document>",
                                "index": None,
                                "path": "<root>",
                                "message": f"body is not valid JSON: {exc.msg} at line {exc.lineno} column {exc.colno}",
                                "validator": "json",
                            }
                        ],
                    },
                    declared,
                ),
            )
        errors = registry.validate_document(document)
        if errors:
            return JSONResponse(
                status_code=422,
                content=_with_version(
                    {"status": "invalid", "errors": [e.as_dict() for e in errors]}, declared
                ),
            )
        return JSONResponse(
            status_code=200, content=_with_version({"status": "valid", "errors": []}, declared)
        )

    return app


app = create_app()
