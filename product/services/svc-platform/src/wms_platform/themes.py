"""Theme library: built-in presets plus themes an admin saves; one of them is the organisation's default.

Everyone signed in can list the themes (each user may pick one for themselves in the web app); only
admins change them. The default theme's tokens are copied into the branding record, so the public
bootstrap and the sign-in page keep reading a single row. Every write locks the branding row first.
"""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.auth import Principal
from wms_common.context import CurrentPrincipal, Session
from wms_common.errors import Conflict, NotFound
from wms_common.patching import IfMatch, check_version, set_etag

from .admin import AdminOnly, locked_branding, save_branding
from .branding import BrandingRecord, branding_for_tenant
from .theme import PRESETS, Theme

router = APIRouter(tags=["themes"])

MAX_THEMES = 50

ThemeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class ThemeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ThemeName
    theme: Theme


class DefaultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    theme_id: str = Field(min_length=1, max_length=64)


class ThemeOut(BaseModel):
    id: str
    name: str
    preset: bool
    theme: dict[str, Any]
    # saved themes only (sent as ETag on single-theme answers)
    version: int | None = None


class ThemeList(BaseModel):
    default_theme_id: str
    items: list[ThemeOut]


def _preset(key: str) -> ThemeOut:
    name, theme = PRESETS[key]
    return ThemeOut(id=key, name=name, preset=True, theme=theme.to_json())


def _saved(row: Any) -> ThemeOut:
    theme = Theme.model_validate(row["theme_json"])
    return ThemeOut(
        id=str(row["id"]), name=row["name"], preset=False, theme=theme.to_json(), version=row["version"]
    )


def _uuid(theme_id: str) -> UUID:
    try:
        return UUID(theme_id)
    except ValueError:
        raise _not_found() from None


def _not_found() -> NotFound:
    return NotFound("Theme not found", code="THEME_NOT_FOUND")


def _read_only() -> Conflict:
    return Conflict("Built-in themes cannot be changed; save a copy instead", code="PRESET_READ_ONLY")


async def _branding(session: AsyncSession, principal: Principal) -> BrandingRecord:
    record = await branding_for_tenant(session, principal.tenant_id)
    if record is None:
        raise NotFound("This tenant has not been provisioned yet", code="TENANT_NOT_PROVISIONED")
    return record


async def _row(session: AsyncSession, tenant_id: UUID, theme_id: UUID, *, lock: bool = False) -> Any:
    statement = "SELECT * FROM platform.themes WHERE tenant_id = :t AND id = :id"
    if lock:
        statement += " FOR UPDATE"
    row = (await session.execute(text(statement), {"t": tenant_id, "id": theme_id})).mappings().first()
    if row is None:
        raise _not_found()
    return row


async def _require_unique_name(session: AsyncSession, tenant_id: UUID, name: str, own: UUID | None) -> None:
    clash = await session.execute(
        text(
            "SELECT 1 FROM platform.themes WHERE tenant_id = :t AND lower(btrim(name)) = lower(:n) "
            "AND (CAST(:own AS uuid) IS NULL OR id <> CAST(:own AS uuid))"
        ),
        {"t": tenant_id, "n": name, "own": own},
    )
    if clash.first() is not None:
        raise Conflict("A theme with this name already exists", code="DUPLICATE_NAME")


async def _list(session: AsyncSession, principal: Principal, record: BrandingRecord) -> ThemeList:
    rows = await session.execute(
        text("SELECT * FROM platform.themes WHERE tenant_id = :t ORDER BY lower(name), id"),
        {"t": principal.tenant_id},
    )
    items = [_preset(key) for key in PRESETS] + [_saved(r) for r in rows.mappings()]
    return ThemeList(default_theme_id=record.default_theme_id, items=items)


@router.get("/themes", summary="Built-in and saved themes, and which one is the organisation's default")
async def list_themes(principal: CurrentPrincipal, session: Session) -> ThemeList:
    return await _list(session, principal, await _branding(session, principal))


@router.post("/themes", status_code=201, summary="Save a new theme (admin)")
async def create_theme(body: ThemeIn, principal: AdminOnly, session: Session, response: Response) -> ThemeOut:
    await locked_branding(session, principal, None)
    count = (
        await session.execute(
            text("SELECT count(*) FROM platform.themes WHERE tenant_id = :t"), {"t": principal.tenant_id}
        )
    ).scalar_one()
    if count >= MAX_THEMES:
        raise Conflict(
            f"A tenant can keep at most {MAX_THEMES} themes", code="THEME_LIMIT", extras={"max": MAX_THEMES}
        )
    await _require_unique_name(session, principal.tenant_id, body.name, None)
    theme_id = uuid4()
    await session.execute(
        text(
            "INSERT INTO platform.themes (tenant_id, id, name, theme_json, created_by, updated_by) "
            "VALUES (:t, :id, :n, CAST(:j AS jsonb), :u, :u)"
        ),
        {
            "t": principal.tenant_id,
            "id": theme_id,
            "n": body.name,
            "j": body.theme.model_dump_json(by_alias=True),
            "u": principal.user_id,
        },
    )
    set_etag(response, 1)
    return _saved(await _row(session, principal.tenant_id, theme_id))


@router.put("/themes/default", summary="Make a theme the organisation's default (admin)")
async def set_default_theme(body: DefaultIn, principal: AdminOnly, session: Session) -> ThemeList:
    record = await locked_branding(session, principal, None)
    if body.theme_id in PRESETS:
        theme = PRESETS[body.theme_id][1]
    else:
        theme = Theme.model_validate(
            (await _row(session, principal.tenant_id, _uuid(body.theme_id)))["theme_json"]
        )
    if record.default_theme_id != body.theme_id:
        changes = {"theme_json": theme.model_dump_json(by_alias=True), "default_theme_id": body.theme_id}
        record = await save_branding(session, principal, record, changes, {}, ["theme"])
    return await _list(session, principal, record)


@router.put("/themes/{theme_id}", summary="Rename or change a saved theme (admin)")
async def update_theme(
    theme_id: str,
    body: ThemeIn,
    principal: AdminOnly,
    session: Session,
    response: Response,
    if_match: IfMatch = None,
) -> ThemeOut:
    if theme_id in PRESETS:
        raise _read_only()
    key = _uuid(theme_id)
    record = await locked_branding(session, principal, None)
    row = await _row(session, principal.tenant_id, key, lock=True)
    check_version(if_match, row["version"])
    await _require_unique_name(session, principal.tenant_id, body.name, key)
    tokens = body.theme.model_dump_json(by_alias=True)
    await session.execute(
        text(
            "UPDATE platform.themes SET name = :n, theme_json = CAST(:j AS jsonb), version = version + 1, "
            "updated_by = :u, updated_at = now() WHERE tenant_id = :t AND id = :id"
        ),
        {"t": principal.tenant_id, "id": key, "n": body.name, "j": tokens, "u": principal.user_id},
    )
    if record.default_theme_id == theme_id:
        await save_branding(session, principal, record, {"theme_json": tokens}, {}, ["theme"])
    saved = _saved(await _row(session, principal.tenant_id, key))
    set_etag(response, saved.version or 1)
    return saved


@router.delete(
    "/themes/{theme_id}", status_code=204, summary="Delete a saved theme that is not the default (admin)"
)
async def delete_theme(theme_id: str, principal: AdminOnly, session: Session) -> Response:
    if theme_id in PRESETS:
        raise _read_only()
    key = _uuid(theme_id)
    record = await locked_branding(session, principal, None)
    if record.default_theme_id == theme_id:
        raise Conflict("Choose another default theme before deleting this one", code="THEME_IS_DEFAULT")
    await _row(session, principal.tenant_id, key, lock=True)
    await session.execute(
        text("DELETE FROM platform.themes WHERE tenant_id = :t AND id = :id"),
        {"t": principal.tenant_id, "id": key},
    )
    return Response(status_code=204)
