"""PATCH semantics and optimistic concurrency shared by the services' write APIs.

* ``provided``: only the fields the client sent are changed; ``null`` only where a field may be empty.
* ``If-Match`` is optional; when sent it must name the version the client edited (``412`` otherwise).
* Responses carry ``ETag: "<version>"``.
"""

from __future__ import annotations

import re
from collections.abc import Collection
from typing import Annotated, Any

from fastapi import Header, Response
from pydantic import BaseModel

from .errors import ProblemError

_ETAG = re.compile(r'^(?:W/)?"?(\d{1,9})"?$')

IfMatch = Annotated[str | None, Header(alias="If-Match")]


def provided(patch: BaseModel, *, nullable: Collection[str] = ()) -> dict[str, Any]:
    """The fields the client actually sent. Sending ``null`` is only valid for ``nullable`` fields."""
    values: dict[str, Any] = {}
    for name in patch.model_fields_set:
        value = getattr(patch, name)
        if value is None and name not in nullable:
            raise ProblemError(
                f"{name} cannot be null", status=422, code="NULL_NOT_ALLOWED", extras={"field": name}
            )
        values[name] = value
    return values


def check_version(if_match: str | None, current: int) -> None:
    if if_match is None or if_match.strip() == "*":
        return
    match = _ETAG.match(if_match.strip())
    if match is None:
        raise ProblemError(
            "If-Match must be an entity tag", status=400, code="INVALID_IF_MATCH", title="Bad request"
        )
    if int(match.group(1)) != current:
        raise ProblemError(
            "This record was changed by someone else; reload and try again",
            status=412,
            code="VERSION_MISMATCH",
            title="Precondition failed",
            extras={"current_version": current},
        )


def set_etag(response: Response, version: int) -> None:
    response.headers["ETag"] = f'"{version}"'
