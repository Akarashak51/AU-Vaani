import datetime as dt
import uuid
from decimal import Decimal

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class CardTierMapping(Base):
    __tablename__ = "card_tier_mappings"
    account_type: Mapped[str] = mapped_column(String(32), primary_key=True)
    debit_card_tier: Mapped[str] = mapped_column(String(64), nullable=False)
    card_network: Mapped[str | None] = mapped_column(String(32))


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint("customer_segment IN ('GENERAL', 'SENIOR_CITIZEN')", name="ck_customer_segment"),
    )
    cif_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    full_name: Mapped[str] = mapped_column(String(128), nullable=False)
    mobile_normalized: Mapped[str] = mapped_column(String(10), nullable=False, unique=True)
    mobile_last4: Mapped[str] = mapped_column(CHAR(4), nullable=False)
    customer_segment: Mapped[str] = mapped_column(String(20), nullable=False, default="GENERAL")
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SavingsAccount(Base):
    __tablename__ = "savings_accounts"
    __table_args__ = (
        CheckConstraint("account_slot_no BETWEEN 1 AND 3", name="ck_savings_slot"),
        CheckConstraint("balance_inr >= 0", name="ck_savings_balance"),
        UniqueConstraint("cif_id", "account_slot_no", name="uq_savings_cif_slot"),
    )
    account_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cif_id: Mapped[str] = mapped_column(ForeignKey("customers.cif_id", ondelete="CASCADE"), nullable=False, index=True)
    account_slot_no: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    account_number_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False, unique=True)
    account_last4: Mapped[str] = mapped_column(CHAR(4), nullable=False)
    account_type: Mapped[str] = mapped_column(ForeignKey("card_tier_mappings.account_type"), nullable=False)
    balance_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, default="INR")


class DebitCard(Base):
    __tablename__ = "debit_cards"
    __table_args__ = (
        CheckConstraint("block_status IN ('ACTIVE', 'TEMP_BLOCKED', 'PERM_BLOCKED')", name="ck_card_block"),
        UniqueConstraint("cif_id", "card_last4", name="uq_debit_cif_last4"),
    )
    card_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cif_id: Mapped[str] = mapped_column(ForeignKey("customers.cif_id", ondelete="CASCADE"), nullable=False, index=True)
    account_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("savings_accounts.account_id", ondelete="SET NULL"))
    card_last4: Mapped[str] = mapped_column(CHAR(4), nullable=False)
    card_tier: Mapped[str] = mapped_column(String(64), nullable=False)
    block_status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    block_reason: Mapped[str | None] = mapped_column(String(200))
    ecom_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    pos_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    atm_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class CreditCard(Base):
    __tablename__ = "credit_cards"
    __table_args__ = (
        CheckConstraint("outstanding_inr >= 0", name="ck_cc_outstanding"),
        CheckConstraint("credit_limit_inr >= 0", name="ck_cc_limit"),
        UniqueConstraint("cif_id", "card_last4", name="uq_cc_cif_last4"),
    )
    credit_card_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cif_id: Mapped[str] = mapped_column(ForeignKey("customers.cif_id", ondelete="CASCADE"), nullable=False, index=True)
    card_last4: Mapped[str] = mapped_column(CHAR(4), nullable=False)
    card_type: Mapped[str] = mapped_column(String(64), nullable=False)
    outstanding_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    credit_limit_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    bill_date: Mapped[str | None] = mapped_column(String(32))
    due_date: Mapped[str | None] = mapped_column(String(32))
    block_status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
    block_reason: Mapped[str | None] = mapped_column(String(200))
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class FixedDeposit(Base):
    __tablename__ = "fixed_deposits"
    __table_args__ = (
        CheckConstraint("principal_inr >= 0", name="ck_fd_principal"),
        CheckConstraint("interest_rate_pct >= 0", name="ck_fd_rate"),
    )
    fd_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cif_id: Mapped[str] = mapped_column(ForeignKey("customers.cif_id", ondelete="CASCADE"), nullable=False, index=True)
    fd_ref_last4: Mapped[str] = mapped_column(CHAR(4), nullable=False)
    principal_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    interest_rate_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2), nullable=False)
    start_date: Mapped[dt.date | None] = mapped_column(Date)
    maturity_date: Mapped[dt.date] = mapped_column(Date, nullable=False)


class Loan(Base):
    __tablename__ = "loans"
    __table_args__ = (
        CheckConstraint("outstanding_balance_inr >= 0", name="ck_loan_balance"),
        CheckConstraint("emi_amount_inr >= 0", name="ck_loan_emi"),
        CheckConstraint("emis_paid >= 0", name="ck_loan_paid"),
        CheckConstraint("emis_left >= 0", name="ck_loan_left"),
    )
    loan_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cif_id: Mapped[str] = mapped_column(ForeignKey("customers.cif_id", ondelete="CASCADE"), nullable=False, index=True)
    loan_type: Mapped[str] = mapped_column(String(64), nullable=False, default="RETAIL_LOAN")
    outstanding_balance_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    emi_amount_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    emis_paid: Mapped[int] = mapped_column(Integer, nullable=False)
    emis_left: Mapped[int] = mapped_column(Integer, nullable=False)
    emi_due_date: Mapped[str | None] = mapped_column(String(32))


class Transaction(Base):
    __tablename__ = "transactions"
    __table_args__ = (
        CheckConstraint("txn_type IN ('CREDIT', 'DEBIT')", name="ck_txn_type"),
        CheckConstraint("amount_inr >= 0", name="ck_txn_amount"),
    )
    txn_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("savings_accounts.account_id", ondelete="CASCADE"), nullable=False)
    txn_date: Mapped[dt.date] = mapped_column(Date, nullable=False)
    description: Mapped[str] = mapped_column(String(256), nullable=False)
    txn_type: Mapped[str] = mapped_column(String(6), nullable=False)
    amount_inr: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    source_row_num: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)


class ActionReceipt(Base):
    __tablename__ = "action_receipts"
    receipt_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    interaction_id: Mapped[str] = mapped_column(String(32), nullable=False)
    cif_id: Mapped[str] = mapped_column(ForeignKey("customers.cif_id"), nullable=False)
    card_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("debit_cards.card_id"), nullable=True)
    credit_card_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("credit_cards.credit_card_id"), nullable=True)
    action_type: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_state: Mapped[dict] = mapped_column(JSONB, nullable=False)
    new_state: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OfficialRate(Base):
    __tablename__ = "official_rates"
    rate_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_type: Mapped[str] = mapped_column(String(32), nullable=False)
    product_subtype: Mapped[str | None] = mapped_column(String(64))
    customer_segment: Mapped[str] = mapped_column(String(20), nullable=False, default="GENERAL")
    slab_min_inr: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    slab_max_inr: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    tenure_min_days: Mapped[int | None] = mapped_column(Integer)
    tenure_max_days: Mapped[int | None] = mapped_column(Integer)
    rate_pct: Mapped[Decimal | None] = mapped_column(Numeric(6, 3))
    fee_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    notes: Mapped[str | None] = mapped_column(Text)
    effective_date: Mapped[dt.date] = mapped_column(Date, nullable=False, default=dt.date(2026, 4, 23))
    source_doc: Mapped[str] = mapped_column(String(128), nullable=False, default="Rates at a Glance (23 April 2026)")
    source_page: Mapped[int] = mapped_column(Integer, nullable=False)


class KBChunk(Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        CheckConstraint("product_category IN ('CASA_TD', 'ASSETS', 'MF_INS_3IN1', 'RATES')", name="ck_kb_cat"),
    )
    chunk_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    doc_name: Mapped[str] = mapped_column(String(128), nullable=False)
    product_category: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    section_title: Mapped[str | None] = mapped_column(String(256))
    page_number: Mapped[int | None] = mapped_column(Integer)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    requires_profile_disclaimer: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024))
    content_tsv: Mapped[str | None] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english', content)", persisted=True)
    )


DEPARTMENTS = ("CARDS_AND_FRAUD", "LOANS_AND_EMI", "CASA_OPS", "WEALTH_INSURANCE_MF")


class Interaction(Base):
    """One row per call (migration 0002). Mutable summary; the tamper-evident trail is `audit_events`."""

    __tablename__ = "interactions"
    interaction_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    ended_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    language_primary: Mapped[str | None] = mapped_column(String(16))
    auth_outcome: Mapped[str] = mapped_column(String(24), nullable=False, default="UNVERIFIED")
    cif_masked: Mapped[str | None] = mapped_column(String(32))
    consent_granted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    intents: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    outcome: Mapped[str | None] = mapped_column(String(16))
    escalated_dept: Mapped[str | None] = mapped_column(String(24))
    avg_ttfa_ms: Mapped[int | None] = mapped_column(Integer)
    p95_ttfa_ms: Mapped[int | None] = mapped_column(Integer)
    est_cost_inr: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    tail_hash: Mapped[str | None] = mapped_column(CHAR(64))
    pii_redacted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class AuditEvent(Base):
    """Append-only, hash-chained. UPDATE/DELETE/TRUNCATE and chain breaks are rejected by DB triggers."""

    __tablename__ = "audit_events"
    interaction_id: Mapped[str] = mapped_column(ForeignKey("interactions.interaction_id"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    turn_id: Mapped[int | None] = mapped_column(Integer)
    actor: Mapped[str] = mapped_column(String(16), nullable=False)
    payload_masked: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    prev_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    event_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)


class Escalation(Base):
    __tablename__ = "escalations"
    escalation_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    interaction_id: Mapped[str] = mapped_column(ForeignKey("interactions.interaction_id"), nullable=False, index=True)
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    department: Mapped[str] = mapped_column(String(24), nullable=False)
    status: Mapped[str] = mapped_column(String(14), nullable=False, default="OPEN")
    priority: Mapped[str] = mapped_column(String(8), nullable=False, default="NORMAL")
    trigger_reason: Mapped[str] = mapped_column(String(64), nullable=False)
    summary_bullets: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    actions_completed: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    recommended_next_step: Mapped[str | None] = mapped_column(Text)


class DailyMetric(Base):
    __tablename__ = "daily_metrics"
    day: Mapped[dt.date] = mapped_column(Date, primary_key=True)
    metric_name: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
