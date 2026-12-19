"""Add block_status/block_reason/updated_at to credit_cards and support credit card action receipts.

Revision ID: 0003_credit_card_block_status
Revises: 0002_audit_escalation_reporting
Create Date: 2026-12-14
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0003_credit_card_block_status"
down_revision: str | None = "0002_audit_escalation_reporting"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL_UP = """
ALTER TABLE credit_cards
    ADD COLUMN IF NOT EXISTS block_status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE',
    ADD COLUMN IF NOT EXISTS block_reason VARCHAR(200),
    ADD COLUMN IF NOT EXISTS updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW();

ALTER TABLE credit_cards
    DROP CONSTRAINT IF EXISTS ck_cc_block_status;
ALTER TABLE credit_cards
    ADD CONSTRAINT ck_cc_block_status CHECK (block_status IN ('ACTIVE', 'TEMP_BLOCKED', 'PERM_BLOCKED'));

ALTER TABLE action_receipts
    ALTER COLUMN card_id DROP NOT NULL;

ALTER TABLE action_receipts
    ADD COLUMN IF NOT EXISTS credit_card_id UUID REFERENCES credit_cards(credit_card_id);

ALTER TABLE action_receipts
    DROP CONSTRAINT IF EXISTS ck_receipt_card_ref;
ALTER TABLE action_receipts
    ADD CONSTRAINT ck_receipt_card_ref CHECK (card_id IS NOT NULL OR credit_card_id IS NOT NULL);
"""


def upgrade() -> None:
    op.execute(DDL_UP)


def downgrade() -> None:
    op.execute("ALTER TABLE action_receipts DROP CONSTRAINT IF EXISTS ck_receipt_card_ref;")
    op.execute("ALTER TABLE action_receipts DROP COLUMN IF EXISTS credit_card_id;")
    op.execute("ALTER TABLE credit_cards DROP CONSTRAINT IF EXISTS ck_cc_block_status;")
    op.execute("ALTER TABLE credit_cards DROP COLUMN IF EXISTS updated_at;")
    op.execute("ALTER TABLE credit_cards DROP COLUMN IF EXISTS block_reason;")
    op.execute("ALTER TABLE credit_cards DROP COLUMN IF EXISTS block_status;")
