"""controls and scans: tenant workflow settings, partial fulfilment and reservation holds, QC audit trail,
scan confirmations and the scan log

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-06
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_QTY = "numeric(18, 6)"
_ISSUE_STATUSES = (
    "'draft', 'submitted', 'reserving', 'approved', 'fulfilling', 'fulfilled', 'releasing', 'cancelled'"
)
_ISSUE_STATUSES_NEW = _ISSUE_STATUSES + ", 'partially_fulfilled', 'closed', 'expired'"


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE workflow.settings (
            tenant_id              uuid        NOT NULL PRIMARY KEY,
            require_issue_approval boolean     NOT NULL DEFAULT true,
            allow_self_approval    boolean     NOT NULL DEFAULT false,
            qc_by_other_user       boolean     NOT NULL DEFAULT true,
            reservation_hold_days  integer     NOT NULL DEFAULT 7
                                   CHECK (reservation_hold_days BETWEEN 0 AND 365),
            version                integer     NOT NULL DEFAULT 1,
            updated_by             text,
            updated_at             timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    # --- issues: partial fulfilment, closing short, reservation holds ------------------------------------
    op.execute("ALTER TABLE workflow.issues DROP CONSTRAINT issues_status_check")
    op.execute(
        "ALTER TABLE workflow.issues ADD CONSTRAINT issues_status_check "
        f"CHECK (status IN ({_ISSUE_STATUSES_NEW}))"
    )
    op.execute("ALTER TABLE workflow.issues ADD COLUMN reserved_until timestamptz")
    op.execute("ALTER TABLE workflow.issues ADD COLUMN closed_at timestamptz")
    op.execute(
        "CREATE INDEX issues_hold_idx ON workflow.issues (reserved_until) "
        "WHERE status IN ('approved', 'partially_fulfilled') AND reserved_until IS NOT NULL"
    )
    op.execute(
        f"ALTER TABLE workflow.issue_reservations ADD COLUMN picked_quantity {_QTY} NOT NULL DEFAULT 0"
    )

    # --- inspections: who posted the stock, who decided, and every decision ever recorded ---------------
    op.execute("ALTER TABLE workflow.inspections ADD COLUMN source_actor text")
    op.execute("ALTER TABLE workflow.inspection_lines ADD COLUMN decided_by text")
    op.execute("ALTER TABLE workflow.inspection_lines ADD COLUMN decided_at timestamptz")
    op.execute(
        f"""
        CREATE TABLE workflow.inspection_decisions (
            tenant_id       uuid        NOT NULL,
            id              uuid        NOT NULL,
            inspection_id   uuid        NOT NULL,
            line_no         integer     NOT NULL,
            passed_quantity {_QTY}      NOT NULL,
            failed_quantity {_QTY}      NOT NULL,
            reason_code     text,
            notes           text,
            via             text        NOT NULL CHECK (via IN ('form', 'bulk', 'scan')),
            decided_by      text        NOT NULL,
            decided_at      timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, id),
            FOREIGN KEY (tenant_id, inspection_id) REFERENCES workflow.inspections (tenant_id, id)
        )
        """
    )
    op.execute(
        "CREATE INDEX inspection_decisions_idx ON workflow.inspection_decisions "
        "(tenant_id, inspection_id, line_no, decided_at)"
    )

    # --- transfers: arrival confirmed by scanning ----------------------------------------------------------
    op.execute("ALTER TABLE workflow.transfer_lines ADD COLUMN code text")  # scanned stock code
    op.execute("ALTER TABLE workflow.transfer_transit ADD COLUMN confirmed_by text")
    op.execute("ALTER TABLE workflow.transfer_transit ADD COLUMN confirmed_at timestamptz")

    # --- scans: idempotent replay (offline queues resend) and an audit of who scanned what --------------
    op.execute(
        """
        CREATE TABLE workflow.scan_log (
            tenant_id       uuid        NOT NULL,
            idempotency_key text        NOT NULL,
            action          text        NOT NULL,
            request_hash    text        NOT NULL,
            code            text        NOT NULL,
            actor           text        NOT NULL,
            document_type   text,
            document_id     uuid,
            response        jsonb       NOT NULL,
            scanned_at      timestamptz,
            created_at      timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (tenant_id, idempotency_key)
        )
        """
    )
    op.execute("CREATE INDEX scan_log_document_idx ON workflow.scan_log (tenant_id, document_id, created_at)")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS workflow.scan_log")
    op.execute("ALTER TABLE workflow.transfer_transit DROP COLUMN IF EXISTS confirmed_at")
    op.execute("ALTER TABLE workflow.transfer_transit DROP COLUMN IF EXISTS confirmed_by")
    op.execute("ALTER TABLE workflow.transfer_lines DROP COLUMN IF EXISTS code")
    op.execute("DROP TABLE IF EXISTS workflow.inspection_decisions")
    op.execute("ALTER TABLE workflow.inspection_lines DROP COLUMN IF EXISTS decided_at")
    op.execute("ALTER TABLE workflow.inspection_lines DROP COLUMN IF EXISTS decided_by")
    op.execute("ALTER TABLE workflow.inspections DROP COLUMN IF EXISTS source_actor")
    op.execute("ALTER TABLE workflow.issue_reservations DROP COLUMN IF EXISTS picked_quantity")
    op.execute("DROP INDEX IF EXISTS workflow.issues_hold_idx")
    op.execute("ALTER TABLE workflow.issues DROP COLUMN IF EXISTS closed_at")
    op.execute("ALTER TABLE workflow.issues DROP COLUMN IF EXISTS reserved_until")
    op.execute("ALTER TABLE workflow.issues DROP CONSTRAINT issues_status_check")
    op.execute(
        "ALTER TABLE workflow.issues ADD CONSTRAINT issues_status_check "
        f"CHECK (status IN ({_ISSUE_STATUSES})) NOT VALID"
    )
    op.execute("DROP TABLE IF EXISTS workflow.settings")
