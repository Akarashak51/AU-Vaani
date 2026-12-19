"""Postgres-native audit trail, escalation queue and reporting rollups (ADR-004).

Replaces the earlier DynamoDB / SQLite design. Audit events are append-only and hash-chained;
immutability and chain linkage are enforced by database triggers, not application code.

Revision ID: 0002_audit_escalation_reporting
Revises: 0001_initial_schema
Create Date: 2026-12-12
"""
from collections.abc import Sequence

from alembic import op

revision: str = "0002_audit_escalation_reporting"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DDL_UP = r"""
CREATE TABLE interactions (
    interaction_id   VARCHAR(32) PRIMARY KEY CHECK (interaction_id ~ '^AUV-[0-9]{8}-[0-9]{5}$'),
    started_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ended_at         TIMESTAMPTZ,
    language_primary VARCHAR(16),
    auth_outcome     VARCHAR(24) NOT NULL DEFAULT 'UNVERIFIED',
    cif_masked       VARCHAR(32),
    consent_granted  BOOLEAN NOT NULL DEFAULT FALSE,
    intents          JSONB NOT NULL DEFAULT '[]'::jsonb,
    outcome          VARCHAR(16) CHECK (outcome IN ('ANSWERED', 'ACTION_DONE', 'ESCALATED', 'ABANDONED')),
    escalated_dept   VARCHAR(24)
                     CHECK (escalated_dept IN ('CARDS_AND_FRAUD', 'LOANS_AND_EMI', 'CASA_OPS', 'WEALTH_INSURANCE_MF')),
    avg_ttfa_ms      INTEGER CHECK (avg_ttfa_ms >= 0),
    p95_ttfa_ms      INTEGER CHECK (p95_ttfa_ms >= 0),
    est_cost_inr     NUMERIC(8, 2) CHECK (est_cost_inr >= 0),
    tail_hash        CHAR(64),
    pii_redacted     BOOLEAN NOT NULL DEFAULT TRUE CHECK (pii_redacted)
);
CREATE INDEX idx_interactions_outcome_time ON interactions(outcome, started_at DESC);
CREATE INDEX idx_interactions_started ON interactions(started_at DESC);

CREATE TABLE audit_events (
    interaction_id VARCHAR(32) NOT NULL REFERENCES interactions(interaction_id),
    seq            INTEGER NOT NULL CHECK (seq >= 0),
    ts             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    event_type     VARCHAR(48) NOT NULL,
    turn_id        INTEGER,
    actor          VARCHAR(16) NOT NULL
                   CHECK (actor IN ('CALLER', 'AGENT', 'POLICY_GATEWAY', 'MOCK_BANK', 'SYSTEM')),
    payload_masked JSONB NOT NULL DEFAULT '{}'::jsonb,
    latency_ms     INTEGER CHECK (latency_ms >= 0),
    prev_hash      CHAR(64) NOT NULL,
    event_hash     CHAR(64) NOT NULL,
    PRIMARY KEY (interaction_id, seq)
);
CREATE INDEX idx_audit_events_type_ts ON audit_events(event_type, ts DESC);

-- Append-only: no UPDATE / DELETE / TRUNCATE on audit_events, for any role (including the app role).
CREATE FUNCTION audit_events_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only (% blocked)', TG_OP USING ERRCODE = 'integrity_constraint_violation';
END;
$$;
CREATE TRIGGER trg_audit_events_no_update_delete
    BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION audit_events_immutable();
CREATE TRIGGER trg_audit_events_no_truncate
    BEFORE TRUNCATE ON audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION audit_events_immutable();

-- Chain linkage enforced in the database: seq must be contiguous and prev_hash must equal the prior event_hash.
CREATE FUNCTION audit_events_chain_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    last_seq  INTEGER;
    last_hash CHAR(64);
BEGIN
    PERFORM pg_advisory_xact_lock(hashtext(NEW.interaction_id));
    SELECT seq, event_hash INTO last_seq, last_hash
      FROM audit_events WHERE interaction_id = NEW.interaction_id ORDER BY seq DESC LIMIT 1;
    IF last_seq IS NULL THEN
        IF NEW.seq <> 0 OR NEW.prev_hash <> repeat('0', 64) THEN
            RAISE EXCEPTION 'first audit event must have seq=0 and genesis prev_hash';
        END IF;
    ELSIF NEW.seq <> last_seq + 1 OR NEW.prev_hash <> last_hash THEN
        RAISE EXCEPTION 'audit chain break for % (expected seq %, prev_hash %)',
            NEW.interaction_id, last_seq + 1, last_hash;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER trg_audit_events_chain
    BEFORE INSERT ON audit_events
    FOR EACH ROW EXECUTE FUNCTION audit_events_chain_check();

CREATE TABLE escalations (
    escalation_id         BIGSERIAL PRIMARY KEY,
    interaction_id        VARCHAR(32) NOT NULL REFERENCES interactions(interaction_id),
    created_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at            TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    department            VARCHAR(24) NOT NULL
                          CHECK (department IN ('CARDS_AND_FRAUD', 'LOANS_AND_EMI', 'CASA_OPS', 'WEALTH_INSURANCE_MF')),
    status                VARCHAR(14) NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN', 'ACKNOWLEDGED', 'RESOLVED')),
    priority              VARCHAR(8) NOT NULL DEFAULT 'NORMAL' CHECK (priority IN ('LOW', 'NORMAL', 'HIGH')),
    trigger_reason        VARCHAR(64) NOT NULL,
    summary_bullets       JSONB NOT NULL DEFAULT '[]'::jsonb,
    actions_completed     JSONB NOT NULL DEFAULT '[]'::jsonb,
    recommended_next_step TEXT
);
CREATE INDEX idx_escalation_queue ON escalations(department, status, created_at);
CREATE INDEX idx_escalation_interaction ON escalations(interaction_id);

CREATE TABLE daily_metrics (
    day         DATE NOT NULL,
    metric_name VARCHAR(64) NOT NULL,
    value       BIGINT NOT NULL DEFAULT 0,
    PRIMARY KEY (day, metric_name)
);

-- Friction analytics: top unresolved intents / high-drop-off steps (FR-32).
CREATE VIEW v_friction_unresolved_intents AS
SELECT i.intent, COUNT(*) AS calls,
       COUNT(*) FILTER (WHERE it.outcome IN ('ESCALATED', 'ABANDONED')) AS unresolved
  FROM interactions it
  CROSS JOIN LATERAL jsonb_array_elements_text(it.intents) AS i(intent)
 GROUP BY i.intent;
"""


def upgrade() -> None:
    op.execute(DDL_UP)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_friction_unresolved_intents;")
    for tbl in ("daily_metrics", "escalations"):
        op.execute(f"DROP TABLE IF EXISTS {tbl} CASCADE;")
    # audit_events is protected by a TRUNCATE/DELETE trigger; dropping the table removes its triggers.
    op.execute("DROP TABLE IF EXISTS audit_events CASCADE;")
    op.execute("DROP FUNCTION IF EXISTS audit_events_chain_check();")
    op.execute("DROP FUNCTION IF EXISTS audit_events_immutable();")
    op.execute("DROP TABLE IF EXISTS interactions CASCADE;")
