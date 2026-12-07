"""Ribdigi House CRM: quotations, company support access, templates, campaigns and automation.

Revision ID: 20261207_0273
Revises: 20261206_0272
Create Date: 2026-12-07
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "20261207_0273"
down_revision = "20261206_0272"
branch_labels = None
depends_on = None

# In the order they are created; a table comes after those it points at.
TABLES = ('hc_automations', 'hc_support_access', 'hc_templates', 'hc_automation_runs', 'hc_campaigns', 'hc_support_actions', 'hc_campaign_recipients', 'hc_quotes')


def upgrade() -> None:
    op.create_table('hc_automations',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('trigger', sa.String(length=32), nullable=False),
    sa.Column('conditions', sa.JSON(), nullable=False),
    sa.Column('actions', sa.JSON(), nullable=False),
    sa.Column('enabled', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('created_by', sa.String(length=36), nullable=False),
    sa.Column('enabled_by', sa.String(length=36), nullable=True),
    sa.Column('enabled_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_hc_automations_tenant_id'), 'hc_automations', ['tenant_id'], unique=False)
    op.create_table('hc_support_access',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('company_id', sa.String(length=36), nullable=False),
    sa.Column('company_name', sa.String(length=200), nullable=False),
    sa.Column('requested_by', sa.String(length=36), nullable=False),
    sa.Column('reason', sa.String(length=500), nullable=False),
    sa.Column('ticket_id', sa.String(length=36), nullable=True),
    sa.Column('minutes', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('requested_at', sa.DateTime(), nullable=False),
    sa.Column('decided_by', sa.String(length=36), nullable=True),
    sa.Column('starts_at', sa.DateTime(), nullable=True),
    sa.Column('expires_at', sa.DateTime(), nullable=True),
    sa.Column('ended_at', sa.DateTime(), nullable=True),
    sa.Column('ended_by', sa.String(length=36), nullable=True),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_hc_support_access_company_id'), 'hc_support_access', ['company_id'], unique=False)
    op.create_index(op.f('ix_hc_support_access_requested_by'), 'hc_support_access', ['requested_by'], unique=False)
    op.create_index(op.f('ix_hc_support_access_status'), 'hc_support_access', ['status'], unique=False)
    op.create_index(op.f('ix_hc_support_access_tenant_id'), 'hc_support_access', ['tenant_id'], unique=False)
    op.create_table('hc_templates',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('waba_id', sa.String(length=40), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('language', sa.String(length=12), nullable=False),
    sa.Column('category', sa.String(length=16), nullable=False),
    sa.Column('header_format', sa.String(length=12), nullable=True),
    sa.Column('header_text', sa.String(length=60), nullable=True),
    sa.Column('body', sa.Text(), nullable=False),
    sa.Column('footer', sa.String(length=60), nullable=True),
    sa.Column('examples', sa.JSON(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('meta_id', sa.String(length=40), nullable=True),
    sa.Column('reason', sa.String(length=300), nullable=True),
    sa.Column('created_by', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('updated_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('tenant_id', 'waba_id', 'name', 'language', name='uq_hc_template')
    )
    op.create_index(op.f('ix_hc_templates_tenant_id'), 'hc_templates', ['tenant_id'], unique=False)
    op.create_table('hc_automation_runs',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('automation_id', sa.String(length=36), nullable=False),
    sa.Column('subject_type', sa.String(length=20), nullable=False),
    sa.Column('subject_id', sa.String(length=36), nullable=False),
    sa.Column('dedupe_key', sa.String(length=120), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('done_actions', sa.Integer(), nullable=False),
    sa.Column('log', sa.JSON(), nullable=False),
    sa.Column('created_id', sa.String(length=36), nullable=True),
    sa.Column('error', sa.String(length=300), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['automation_id'], ['hc_automations.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('automation_id', 'dedupe_key', name='uq_hc_automation_run')
    )
    op.create_index(op.f('ix_hc_automation_runs_automation_id'), 'hc_automation_runs', ['automation_id'], unique=False)
    op.create_index(op.f('ix_hc_automation_runs_created_at'), 'hc_automation_runs', ['created_at'], unique=False)
    op.create_index(op.f('ix_hc_automation_runs_created_id'), 'hc_automation_runs', ['created_id'], unique=False)
    op.create_index(op.f('ix_hc_automation_runs_status'), 'hc_automation_runs', ['status'], unique=False)
    op.create_index(op.f('ix_hc_automation_runs_tenant_id'), 'hc_automation_runs', ['tenant_id'], unique=False)
    op.create_table('hc_campaigns',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(length=120), nullable=False),
    sa.Column('category', sa.String(length=32), nullable=False),
    sa.Column('number_id', sa.String(length=36), nullable=False),
    sa.Column('template_name', sa.String(length=120), nullable=False),
    sa.Column('template_language', sa.String(length=12), nullable=False),
    sa.Column('params', sa.JSON(), nullable=False),
    sa.Column('media_key', sa.String(length=300), nullable=True),
    sa.Column('media_mime', sa.String(length=100), nullable=True),
    sa.Column('media_name', sa.String(length=180), nullable=True),
    sa.Column('segment', sa.JSON(), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('scheduled_at', sa.DateTime(), nullable=True),
    sa.Column('unit_cost', sa.Numeric(precision=10, scale=4), nullable=True),
    sa.Column('last_error', sa.String(length=500), nullable=True),
    sa.Column('created_by', sa.String(length=36), nullable=False),
    sa.Column('approved_by', sa.String(length=36), nullable=True),
    sa.Column('approved_at', sa.DateTime(), nullable=True),
    sa.Column('started_at', sa.DateTime(), nullable=True),
    sa.Column('finished_at', sa.DateTime(), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_hc_campaigns_created_at'), 'hc_campaigns', ['created_at'], unique=False)
    op.create_index(op.f('ix_hc_campaigns_status'), 'hc_campaigns', ['status'], unique=False)
    op.create_index(op.f('ix_hc_campaigns_tenant_id'), 'hc_campaigns', ['tenant_id'], unique=False)
    op.create_table('hc_support_actions',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('access_id', sa.String(length=36), nullable=False),
    sa.Column('user_id', sa.String(length=36), nullable=False),
    sa.Column('action', sa.String(length=40), nullable=False),
    sa.Column('target', sa.String(length=200), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['access_id'], ['hc_support_access.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_hc_support_actions_access_id'), 'hc_support_actions', ['access_id'], unique=False)
    op.create_index(op.f('ix_hc_support_actions_tenant_id'), 'hc_support_actions', ['tenant_id'], unique=False)
    op.create_table('hc_campaign_recipients',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('campaign_id', sa.String(length=36), nullable=False),
    sa.Column('contact_id', sa.String(length=36), nullable=False),
    sa.Column('status', sa.String(length=12), nullable=False),
    sa.Column('message_id', sa.String(length=36), nullable=True),
    sa.Column('error', sa.String(length=300), nullable=True),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('next_try_at', sa.DateTime(), nullable=True),
    sa.Column('sent_at', sa.DateTime(), nullable=True),
    sa.ForeignKeyConstraint(['campaign_id'], ['hc_campaigns.id'], ),
    sa.ForeignKeyConstraint(['contact_id'], ['hc_contacts.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('campaign_id', 'contact_id', name='uq_hc_campaign_recipient')
    )
    op.create_index(op.f('ix_hc_campaign_recipients_contact_id'), 'hc_campaign_recipients', ['contact_id'], unique=False)
    op.create_index(op.f('ix_hc_campaign_recipients_message_id'), 'hc_campaign_recipients', ['message_id'], unique=False)
    op.create_index(op.f('ix_hc_campaign_recipients_tenant_id'), 'hc_campaign_recipients', ['tenant_id'], unique=False)
    op.create_index('ix_hc_recipient_queue', 'hc_campaign_recipients', ['campaign_id', 'status', 'next_try_at'], unique=False)
    op.create_table('hc_quotes',
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('tenant_id', sa.String(length=36), nullable=False),
    sa.Column('contact_id', sa.String(length=36), nullable=False),
    sa.Column('quotation_id', sa.String(length=36), nullable=False),
    sa.Column('conversation_id', sa.String(length=36), nullable=True),
    sa.Column('payment_terms', sa.String(length=300), nullable=True),
    sa.Column('sent_message_id', sa.String(length=36), nullable=True),
    sa.Column('sent_at', sa.DateTime(), nullable=True),
    sa.Column('accepted_at', sa.DateTime(), nullable=True),
    sa.Column('created_by', sa.String(length=36), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['contact_id'], ['hc_contacts.id'], ),
    sa.ForeignKeyConstraint(['quotation_id'], ['sales_quotations.id'], ),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('quotation_id')
    )
    op.create_index(op.f('ix_hc_quotes_contact_id'), 'hc_quotes', ['contact_id'], unique=False)
    op.create_index(op.f('ix_hc_quotes_created_at'), 'hc_quotes', ['created_at'], unique=False)
    op.create_index(op.f('ix_hc_quotes_tenant_id'), 'hc_quotes', ['tenant_id'], unique=False)
    op.add_column('hc_messages', sa.Column('billable', sa.Boolean(), nullable=True))
    op.add_column('hc_messages', sa.Column('pricing_category', sa.String(length=24), nullable=True))
    op.create_index('ix_hc_messages_period', 'hc_messages', ['tenant_id', 'created_at'], unique=False)


def downgrade() -> None:
    op.drop_index("ix_hc_messages_period", table_name="hc_messages")
    op.drop_column("hc_messages", "pricing_category")
    op.drop_column("hc_messages", "billable")
    for table in reversed(TABLES):
        op.drop_table(table)
