"""Ribdigi House CRM and WhatsApp inbox; CRM origin and service levels on support tickets.

Revision ID: 20261206_0272
Revises: 20261205_0271
Create Date: 2026-12-06

Other unmerged branches also add migrations (portal 0253/0254, performance 0255, enterprise
0260-0263, error log 0280). Whichever merges second must re-point its down_revision so that
`alembic heads` shows one head.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261206_0272"
down_revision = "20261205_0271"
branch_labels = None
depends_on = None

TABLES = (
    "hc_quick_replies",
    "hc_webhook_events",
    "hc_whatsapp_numbers",
    "hc_contacts",
    "hc_conversations",
    "hc_messages",
)

TICKET_COLUMNS = (
    sa.Column("source", sa.String(20), nullable=False, server_default="erp"),
    sa.Column("contact_id", sa.String(36), nullable=True),
    sa.Column("conversation_id", sa.String(36), nullable=True),
    sa.Column("response_due_at", sa.DateTime(), nullable=True),
    sa.Column("resolution_due_at", sa.DateTime(), nullable=True),
    sa.Column("first_response_at", sa.DateTime(), nullable=True),
    sa.Column("escalated_at", sa.DateTime(), nullable=True),
    sa.Column("sla_alerted_at", sa.DateTime(), nullable=True),
    sa.Column("satisfaction_rating", sa.Integer(), nullable=True),
)


def _create_tables() -> None:
    op.create_table('hc_quick_replies',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('title', sa.String(length=80), nullable=False),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('created_by', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_hc_quick_replies_tenant_id'), 'hc_quick_replies', ['tenant_id'], unique=False)
    op.create_table('hc_webhook_events',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('body_sha256', sa.String(length=64), nullable=False),
    sa.Column('payload', sa.JSON(), nullable=False),
    sa.Column('status', sa.String(length=8), nullable=False),
    sa.Column('attempts', sa.Integer(), server_default='0', nullable=False),
    sa.Column('error', sa.String(length=500), nullable=True),
    sa.Column('received_at', sa.DateTime(), nullable=False),
    sa.Column('processed_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('body_sha256', name='uq_hc_webhook_events_body')
    )
    op.create_index(op.f('ix_hc_webhook_events_received_at'), 'hc_webhook_events', ['received_at'], unique=False)
    op.create_index(op.f('ix_hc_webhook_events_status'), 'hc_webhook_events', ['status'], unique=False)
    op.create_index(op.f('ix_hc_webhook_events_tenant_id'), 'hc_webhook_events', ['tenant_id'], unique=False)
    op.create_table('hc_whatsapp_numbers',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('label', sa.String(length=80), nullable=False),
    sa.Column('waba_id', sa.String(length=40), nullable=False),
    sa.Column('phone_number_id', sa.String(length=40), nullable=False),
    sa.Column('display_phone', sa.String(length=32), nullable=True),
    sa.Column('verified_name', sa.String(length=180), nullable=True),
    sa.Column('quality_rating', sa.String(length=20), nullable=True),
    sa.Column('access_token_enc', sa.Text(), nullable=True),
    sa.Column('token_hint', sa.String(length=20), nullable=True),
    sa.Column('is_primary', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('last_error', sa.String(length=500), nullable=True),
    sa.Column('last_checked_at', sa.DateTime(), nullable=True),
    sa.Column('last_webhook_at', sa.DateTime(), nullable=True),
    sa.Column('created_by', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('phone_number_id')
    )
    op.create_index(op.f('ix_hc_whatsapp_numbers_tenant_id'), 'hc_whatsapp_numbers', ['tenant_id'], unique=False)
    op.create_table('hc_contacts',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=180), nullable=False),
    sa.Column('business_name', sa.String(length=180), nullable=True),
    sa.Column('phone', sa.String(length=32), nullable=True),
    sa.Column('phone_key', sa.String(length=20), nullable=True),
    sa.Column('alt_phone', sa.String(length=32), nullable=True),
    sa.Column('email', sa.String(length=255), nullable=True),
    sa.Column('address', sa.String(length=400), nullable=True),
    sa.Column('location', sa.String(length=200), nullable=True),
    sa.Column('industry', sa.String(length=60), nullable=True),
    sa.Column('category', sa.String(length=20), nullable=False),
    sa.Column('source', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('linked_tenant_id', sa.String(length=36), nullable=True),
    sa.Column('linked_party_id', sa.String(length=36), nullable=True),
    sa.Column('linked_prospect_id', sa.String(length=36), nullable=True),
    sa.Column('sales_owner_id', sa.String(length=36), nullable=True),
    sa.Column('support_owner_id', sa.String(length=36), nullable=True),
    sa.Column('marketing_consent', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('consent_at', sa.DateTime(), nullable=True),
    sa.Column('opted_out_at', sa.DateTime(), nullable=True),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('tags', sa.JSON(), nullable=True),
    sa.Column('last_contact_at', sa.DateTime(), nullable=True),
    sa.Column('merged_into_id', sa.String(length=36), nullable=True),
    sa.Column('created_by', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['linked_party_id'], ['parties.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'phone_key', name='uq_hc_contacts_phone')
    )
    op.create_index(op.f('ix_hc_contacts_category'), 'hc_contacts', ['category'], unique=False)
    op.create_index(op.f('ix_hc_contacts_linked_prospect_id'), 'hc_contacts', ['linked_prospect_id'], unique=False)
    op.create_index(op.f('ix_hc_contacts_linked_tenant_id'), 'hc_contacts', ['linked_tenant_id'], unique=False)
    op.create_index('ix_hc_contacts_name', 'hc_contacts', ['tenant_id', 'name'], unique=False)
    op.create_index(op.f('ix_hc_contacts_status'), 'hc_contacts', ['status'], unique=False)
    op.create_index(op.f('ix_hc_contacts_tenant_id'), 'hc_contacts', ['tenant_id'], unique=False)
    op.create_table('hc_conversations',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('number_id', sa.String(length=36), nullable=False),
    sa.Column('contact_id', sa.String(length=36), nullable=False),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('assignee_id', sa.String(length=36), nullable=True),
    sa.Column('department', sa.String(length=12), nullable=False),
    sa.Column('topic', sa.String(length=12), nullable=False),
    sa.Column('priority', sa.String(length=10), nullable=False),
    sa.Column('unread_count', sa.Integer(), server_default='0', nullable=False),
    sa.Column('last_message_at', sa.DateTime(), nullable=True),
    sa.Column('last_inbound_at', sa.DateTime(), nullable=True),
    sa.Column('first_reply_at', sa.DateTime(), nullable=True),
    sa.Column('last_preview', sa.String(length=200), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['contact_id'], ['hc_contacts.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('number_id', 'contact_id', name='uq_hc_conversations_thread')
    )
    op.create_index(op.f('ix_hc_conversations_assignee_id'), 'hc_conversations', ['assignee_id'], unique=False)
    op.create_index('ix_hc_conversations_changed', 'hc_conversations', ['tenant_id', 'updated_at'], unique=False)
    op.create_index(op.f('ix_hc_conversations_contact_id'), 'hc_conversations', ['contact_id'], unique=False)
    op.create_index('ix_hc_conversations_list', 'hc_conversations', ['tenant_id', 'last_message_at'], unique=False)
    op.create_index(op.f('ix_hc_conversations_status'), 'hc_conversations', ['status'], unique=False)
    op.create_index(op.f('ix_hc_conversations_tenant_id'), 'hc_conversations', ['tenant_id'], unique=False)
    op.create_table('hc_messages',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('conversation_id', sa.String(length=36), nullable=False),
    sa.Column('direction', sa.String(length=4), nullable=False),
    sa.Column('kind', sa.String(length=14), nullable=False),
    sa.Column('body', sa.Text(), nullable=True),
    sa.Column('wa_message_id', sa.String(length=160), nullable=True),
    sa.Column('reply_to_wa_id', sa.String(length=160), nullable=True),
    sa.Column('status', sa.String(length=10), nullable=False),
    sa.Column('error', sa.String(length=500), nullable=True),
    sa.Column('media_id', sa.String(length=80), nullable=True),
    sa.Column('media_key', sa.String(length=300), nullable=True),
    sa.Column('media_mime', sa.String(length=100), nullable=True),
    sa.Column('media_name', sa.String(length=180), nullable=True),
    sa.Column('template_name', sa.String(length=120), nullable=True),
    sa.Column('client_ref', sa.String(length=64), nullable=True),
    sa.Column('sent_by', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('status_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['conversation_id'], ['hc_conversations.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'client_ref', name='uq_hc_messages_client_ref'),
    sa.UniqueConstraint('wa_message_id', name='uq_hc_messages_wa')
    )
    op.create_index(op.f('ix_hc_messages_tenant_id'), 'hc_messages', ['tenant_id'], unique=False)
    op.create_index('ix_hc_messages_thread', 'hc_messages', ['conversation_id', 'created_at'], unique=False)


def upgrade() -> None:
    _create_tables()
    insp = sa.inspect(op.get_bind())
    have = {c["name"] for c in insp.get_columns("support_tickets")}
    for column in TICKET_COLUMNS:
        if column.name not in have:
            op.add_column("support_tickets", column.copy())
    idx = {i["name"] for i in insp.get_indexes("support_tickets")}
    if "ix_support_tickets_contact_id" not in idx:
        op.create_index("ix_support_tickets_contact_id", "support_tickets", ["contact_id"])
    if "ix_support_tickets_conversation_id" not in idx:
        op.create_index("ix_support_tickets_conversation_id", "support_tickets", ["conversation_id"])


def downgrade() -> None:
    op.drop_index("ix_support_tickets_conversation_id", table_name="support_tickets")
    op.drop_index("ix_support_tickets_contact_id", table_name="support_tickets")
    for column in reversed(TICKET_COLUMNS):
        op.drop_column("support_tickets", column.name)
    for name in reversed(TABLES):
        op.drop_table(name)
