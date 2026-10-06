"""Validated field types and request/response base classes shared by the catalog resources."""

from __future__ import annotations

from typing import Annotated, Generic, Literal, TypeVar

from fastapi import Query
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints


def _upper(value: str) -> str:
    return value.strip().upper()


# Facility, store and department codes. No dots: facility paths are dotted lists of codes.
Code = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_-]{0,31}$")]
SkuCode = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9._/-]{0,63}$")]
UomCode = Annotated[str, AfterValidator(_upper), StringConstraints(pattern=r"^[A-Z0-9][A-Z0-9_./-]{0,15}$")]
# Store kinds are a vocabulary used in routing rules, so they are lower_snake identifiers.
KindCode = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,31}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
ShortName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Status = Annotated[str, StringConstraints(pattern=r"^(active|inactive)$")]


# List endpoints share the same paging and filter parameters.
StatusQuery = Annotated[Literal["active", "inactive"] | None, Query(description="Filter by status")]
TextQuery = Annotated[str | None, Query(max_length=100, description="Contains-match on code and name")]
LimitQuery = Annotated[int, Query(ge=1, le=200)]
OffsetQuery = Annotated[int, Query(ge=0)]


class Body(BaseModel):
    """Request bodies reject unknown fields (a typo or an immutable field must not be silently dropped)."""

    model_config = ConfigDict(extra="forbid")


T = TypeVar("T", bound=BaseModel)


# Classic Generic on purpose: the Nuitka-compiled image (ADR-017) breaks on PEP 695 class type parameters.
class Page(BaseModel, Generic[T]):  # noqa: UP046
    items: list[T]
    total: int
    limit: int
    offset: int
