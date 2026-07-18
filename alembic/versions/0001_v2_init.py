"""initial v2 schema

Revision ID: 0001_v2_init
Revises:
Create Date: 2026-07-18
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0001_v2_init"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger, autoincrement=True, primary_key=True),
        sa.Column("telegram_id", sa.BigInteger, nullable=False, unique=True, index=True),
        sa.Column("consent_given", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "bots",
        sa.Column("id", sa.BigInteger, autoincrement=True, primary_key=True),
        sa.Column("owner_id", sa.BigInteger, sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("bot_token", sa.Text, nullable=False, unique=True),
        sa.Column("bot_username", sa.Text, nullable=False),
        sa.Column("bot_name", sa.Text, nullable=False),
        sa.Column("forward_chat_id", sa.BigInteger, nullable=False),
        sa.Column("use_topics", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("language", sa.String(8), nullable=False, server_default="en"),
        sa.Column("start_template", sa.Text, nullable=True),
        sa.Column("start_video_url", sa.Text, nullable=True),
        sa.Column("welcome_template", sa.Text, nullable=True),
        sa.Column("delivered_reaction", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "message_sessions",
        sa.Column("id", sa.BigInteger, autoincrement=True, primary_key=True),
        sa.Column("bot_id", sa.BigInteger, sa.ForeignKey("bots.id"), nullable=False, index=True),
        sa.Column("user_id", sa.BigInteger, nullable=False, index=True),
        sa.Column("original_message_id", sa.BigInteger, nullable=False),
        sa.Column("forwarded_message_id", sa.BigInteger, nullable=False, index=True),
        sa.Column("media_group_id", sa.String(64), nullable=True, index=True),
        sa.Column("thread_id", sa.BigInteger, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_msg_sessions_bot_user", "message_sessions", ["bot_id", "user_id"])
    op.create_table(
        "bot_admins",
        sa.Column("id", sa.BigInteger, autoincrement=True, primary_key=True),
        sa.Column("bot_id", sa.BigInteger, sa.ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("telegram_id", sa.BigInteger, nullable=False, index=True),
        sa.Column("display_name", sa.Text, nullable=True),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("bot_id", "telegram_id", name="uq_bot_admin"),
    )
    op.create_table(
        "blocked_users",
        sa.Column("id", sa.BigInteger, autoincrement=True, primary_key=True),
        sa.Column("bot_id", sa.BigInteger, sa.ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("user_id", sa.BigInteger, nullable=False, index=True),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("blocked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("bot_id", "user_id", name="uq_block"),
    )
    op.create_table(
        "canned_replies",
        sa.Column("id", sa.BigInteger, autoincrement=True, primary_key=True),
        sa.Column("bot_id", sa.BigInteger, sa.ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("slug", sa.String(32), nullable=False),
        sa.Column("text", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("bot_id", "slug", name="uq_canned"),
    )
    op.create_table(
        "bot_stats",
        sa.Column("id", sa.BigInteger, autoincrement=True, primary_key=True),
        sa.Column("bot_id", sa.BigInteger, sa.ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("day", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received", sa.Integer, nullable=False, server_default="0"),
        sa.Column("replied", sa.Integer, nullable=False, server_default="0"),
        sa.Column("blocked", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint("bot_id", "day", name="uq_bot_day"),
    )
    op.create_table(
        "broadcast_logs",
        sa.Column("id", sa.BigInteger, autoincrement=True, primary_key=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("bot_id", sa.BigInteger, sa.ForeignKey("bots.id"), nullable=True),
        sa.Column("total_targets", sa.Integer, nullable=False),
        sa.Column("success", sa.Integer, nullable=False),
        sa.Column("failed", sa.Integer, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("broadcast_logs")
    op.drop_table("bot_stats")
    op.drop_table("canned_replies")
    op.drop_table("blocked_users")
    op.drop_table("bot_admins")
    op.drop_index("ix_msg_sessions_bot_user", table_name="message_sessions")
    op.drop_table("message_sessions")
    op.drop_table("bots")
    op.drop_table("users")
