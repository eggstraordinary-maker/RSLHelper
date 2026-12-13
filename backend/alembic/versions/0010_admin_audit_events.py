"""Add persistent admin audit events table for diagnostics and export."""

from alembic import op
import sqlalchemy as sa

revision = "0010_admin_audit_events"
down_revision = "0009_learning_sections"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "admin_audit_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("action", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(32), nullable=False),
        sa.Column("entity_id", sa.String(64), nullable=True),
        sa.Column("entity_version", sa.Integer, nullable=True),
        sa.Column("actor_id", sa.Integer, sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("request_id", sa.String(64), nullable=True),
        sa.Column("details", sa.JSON, nullable=False),
        sa.CheckConstraint("entity_version IS NULL OR entity_version > 0", name="ck_admin_audit_entity_version"),
        sa.CheckConstraint("entity_type IN ('account', 'catalog_gesture')", name="ck_admin_audit_entity_type"),
        sa.CheckConstraint("action <> ''", name="ck_admin_audit_action_nonempty"),
    )
    op.create_index("ix_admin_audit_events_action", "admin_audit_events", ["action"])
    op.create_index("ix_admin_audit_events_actor_id", "admin_audit_events", ["actor_id"])
    op.create_index("ix_admin_audit_events_created_id", "admin_audit_events", ["created_at", "id"])
    op.create_index("ix_admin_audit_events_entity", "admin_audit_events", ["entity_type", "entity_id"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT 1 FROM admin_audit_events LIMIT 1")):
        raise RuntimeError("Cannot remove admin audit events. Restore a pre-migration database backup to roll back.")
    op.drop_index("ix_admin_audit_events_entity", table_name="admin_audit_events")
    op.drop_index("ix_admin_audit_events_created_id", table_name="admin_audit_events")
    op.drop_index("ix_admin_audit_events_actor_id", table_name="admin_audit_events")
    op.drop_index("ix_admin_audit_events_action", table_name="admin_audit_events")
    op.drop_table("admin_audit_events")
