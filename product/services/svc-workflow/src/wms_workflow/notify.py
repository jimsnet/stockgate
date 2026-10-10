"""Which status changes e-mail whom. Workflow decides; the notification service finds the addresses.

Each case queues one ``notification.notify`` command (topic ``wms.notification.commands``) naming an audience:
roles that may act, or the people concerned, always limited to those who can see the document's facility.

- Waiting for approval (a stock issue or correction submitted, a transfer whose route needs approval): the
  approvers, never the author unless the tenant allows approving one's own documents.
- Stock waiting for QC (an inspection opened): inspectors and supervisors, without the person who posted the
  stock when QC must be decided by someone else.
- The outcome (approved, rejected, cancelled by someone else): the author.
- QC rejected some stock: the person who posted it.

The tenant switches each kind off in the workflow settings. People acting as ``system:…`` get no mail.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wms_common.outbox import enqueue_event

from . import tenant_settings
from .common import Row

COMMANDS_TOPIC = "wms.notification.commands"
NOTIFY = "notification.notify"

_PAGES = {
    "stock_issue": "/app/consumption/",
    "transfer": "/app/transfers/",
    "stock_correction": "/app/corrections/",
    "quality_inspection": "/app/qc/",
}
APPROVERS = ["supervisor", "tenant_admin"]
INSPECTORS = ["quality_inspector", "supervisor"]


def _human(user_id: str | None) -> bool:
    return bool(user_id) and not str(user_id).startswith("system:")


async def _facilities(session: AsyncSession, tenant_id: Any, ids: list[Any]) -> list[Row]:
    rows = await session.execute(
        text("SELECT id, code, name, path FROM workflow.facilities WHERE tenant_id = :t AND id = ANY(:ids)"),
        {"t": tenant_id, "ids": ids},
    )
    by_id = {r["id"]: r for r in rows.mappings()}
    return [by_id[i] for i in ids if i in by_id]


async def _name(session: AsyncSession, tenant_id: Any, user_id: str | None) -> str:
    if not user_id:
        return ""
    name = await session.scalar(
        text("SELECT name FROM workflow.people WHERE tenant_id = :t AND user_id = :u"),
        {"t": tenant_id, "u": user_id},
    )
    return str(name) if name else str(user_id)


async def _send(
    session: AsyncSession,
    document_type: str,
    row: Row,
    actor: str,
    template: str,
    audience: dict[str, Any],
    params: dict[str, str],
    facility_ids: list[Any],
) -> None:
    places = await _facilities(session, row["tenant_id"], facility_ids)
    if not places:
        return
    audience = {**audience, "facility_paths": [p["path"] for p in places]}
    await enqueue_event(
        session,
        domain="workflow",
        topic=COMMANDS_TOPIC,
        tenant_id=row["tenant_id"],
        event_type=NOTIFY,
        aggregate_type=document_type,
        aggregate_id=str(row["id"]),
        payload={
            "template": template,
            "audience": audience,
            "params": {
                "document_type": document_type,
                "number": str(row["number"]),
                "facility": " → ".join(f"{p['name']} ({p['code']})" for p in places),
                "path": f"{_PAGES[document_type]}{row['id']}",
                **params,
            },
        },
        actor=actor,
    )


def _places(document_type: str, row: Row) -> list[Any]:
    if document_type == "transfer":
        return [row["from_facility_id"], row["to_facility_id"]]
    return [row["facility_id"]]


async def approval_needed(session: AsyncSession, document_type: str, row: Row, actor: str) -> None:
    settings = await tenant_settings.load(session, row["tenant_id"])
    if not settings.email_approvals:
        return
    roles = APPROVERS
    if document_type == "transfer" and row["requires_approval_role"] == "tenant_admin":
        roles = ["tenant_admin"]
    author = row["created_by"]
    exclude = [] if settings.allow_self_approval else [author]
    await _send(
        session,
        document_type,
        row,
        actor,
        "approval_needed",
        {"roles": roles, "exclude": [a for a in exclude if a]},
        {"author": await _name(session, row["tenant_id"], author)},
        _places(document_type, row),
    )


async def _outcome(
    session: AsyncSession, document_type: str, row: Row, actor: str, decision: str, note: str | None = None
) -> None:
    author = row["created_by"]
    if not _human(author) or author == actor:
        return
    if not (await tenant_settings.load(session, row["tenant_id"])).email_outcomes:
        return
    await _send(
        session,
        document_type,
        row,
        actor,
        f"outcome_{decision}",
        {"users": [author]},
        {"actor": await _name(session, row["tenant_id"], actor), "note": note or ""},
        _places(document_type, row),
    )


async def _qc_waiting(session: AsyncSession, row: Row, actor: str) -> None:
    settings = await tenant_settings.load(session, row["tenant_id"])
    if not settings.email_qc:
        return
    lines = await session.scalar(
        text("SELECT count(*) FROM workflow.inspection_lines WHERE tenant_id = :t AND inspection_id = :i"),
        {"t": row["tenant_id"], "i": row["id"]},
    )
    poster = row["source_actor"]
    exclude = [poster] if settings.qc_by_other_user and poster else []
    await _send(
        session,
        "quality_inspection",
        row,
        actor,
        "qc_waiting",
        {"roles": INSPECTORS, "exclude": exclude},
        {"lines": str(lines or 0), "source_number": str(row["source_number"] or "")},
        [row["facility_id"]],
    )


async def _qc_failed(session: AsyncSession, row: Row, actor: str) -> None:
    poster = row["source_actor"]
    if not _human(poster):
        return
    counts = (
        (
            await session.execute(
                text(
                    "SELECT count(*) AS inspected, "
                    "count(*) FILTER (WHERE coalesce(failed_quantity, 0) > 0) AS failed "
                    "FROM workflow.inspection_lines WHERE tenant_id = :t AND inspection_id = :i"
                ),
                {"t": row["tenant_id"], "i": row["id"]},
            )
        )
        .mappings()
        .one()
    )
    if not counts["failed"]:
        return
    if not (await tenant_settings.load(session, row["tenant_id"])).email_qc_failures:
        return
    await _send(
        session,
        "quality_inspection",
        row,
        actor,
        "qc_failed",
        {"users": [poster]},
        {
            "failed": str(counts["failed"]),
            "inspected": str(counts["inspected"]),
            "source_number": str(row["source_number"] or ""),
        },
        [row["facility_id"]],
    )


async def on_status(
    session: AsyncSession, document_type: str, row: Row, actor: str, previous: str | None
) -> None:
    status = row["status"]
    change = (previous, status)
    if document_type == "stock_issue":
        if change == ("draft", "submitted"):
            await approval_needed(session, document_type, row, actor)
        elif change == ("reserving", "approved") and row["approved_by"]:
            await _outcome(session, document_type, row, row["approved_by"], "approved")
        elif change == ("submitted", "cancelled"):
            await _outcome(session, document_type, row, actor, "cancelled")
    elif document_type == "transfer":
        if change == (None, "draft") and row["requires_approval_role"]:
            await approval_needed(session, document_type, row, actor)
        elif change == ("draft", "approved"):
            await _outcome(session, document_type, row, actor, "approved")
        elif change == ("draft", "cancelled") and row["requires_approval_role"]:
            await _outcome(session, document_type, row, actor, "cancelled")
    elif document_type == "stock_correction":
        if change == ("draft", "submitted"):
            await approval_needed(session, document_type, row, actor)
        elif change == ("posting", "posted") and row["approved_by"]:
            await _outcome(session, document_type, row, row["approved_by"], "approved")
        elif change == ("submitted", "rejected"):
            await _outcome(session, document_type, row, actor, "rejected", row["review_note"])
        elif change == ("submitted", "cancelled"):
            await _outcome(session, document_type, row, actor, "cancelled")
    elif document_type == "quality_inspection":
        if change == (None, "open"):
            await _qc_waiting(session, row, actor)
        elif change == ("posting", "completed"):
            await _qc_failed(session, row, actor)
