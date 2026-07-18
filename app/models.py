from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, nullable=False, index=True)
    consent_given: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ManagedBot(Base):
    __tablename__ = "bots"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    owner_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"), nullable=False, index=True)
    bot_token: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    bot_username: Mapped[str] = mapped_column(Text, nullable=False)
    bot_name: Mapped[str] = mapped_column(Text, nullable=False)
    forward_chat_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    # If forward_chat_id is a forum supergroup, this is the "inbox" root topic;
    # each customer then gets their own thread.
    use_topics: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    language: Mapped[str] = mapped_column(String(8), nullable=False, default="en", server_default="en")
    start_template: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    start_video_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    welcome_template: Mapped[Optional[str]] = mapped_column(Text, nullable=True)  # sent after user's first msg
    delivered_reaction: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active", server_default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class BotAdmin(Base):
    """Co-owners / team members allowed to reply for a bot."""
    __tablename__ = "bot_admins"
    __table_args__ = (UniqueConstraint("bot_id", "telegram_id", name="uq_bot_admin"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    display_name: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class BlockedUser(Base):
    """Block list per child bot. Blocked users' messages are silently dropped."""
    __tablename__ = "blocked_users"
    __table_args__ = (UniqueConstraint("bot_id", "user_id", name="uq_block"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    blocked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CannedReply(Base):
    """Saved replies triggered via /r <slug> in the destination chat."""
    __tablename__ = "canned_replies"
    __table_args__ = (UniqueConstraint("bot_id", "slug", name="uq_canned"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(32), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class MessageSession(Base):
    __tablename__ = "message_sessions"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("bots.id"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    # When using topics, every message in the thread shares a (bot_id, user_id)
    # binding to that thread; forwarded_message_id stores the root topic message.
    original_message_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    forwarded_message_id: Mapped[int] = mapped_column(BigInteger, nullable=False, index=True)
    # media_group_id lets us stitch albums together before relaying.
    media_group_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    # For forums: the message_thread_id the session is pinned to.
    thread_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class BotStat(Base):
    """Per-day counters per bot — cheap stats without scanning sessions."""
    __tablename__ = "bot_stats"
    __table_args__ = (UniqueConstraint("bot_id", "day", name="uq_bot_day"),)
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bot_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("bots.id", ondelete="CASCADE"), nullable=False, index=True)
    day: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    replied: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    blocked: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class BroadcastLog(Base):
    __tablename__ = "broadcast_logs"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    # Optionally restrict a broadcast to a single bot's users.
    bot_id: Mapped[Optional[int]] = mapped_column(BigInteger, ForeignKey("bots.id"), nullable=True)
    total_targets: Mapped[int] = mapped_column(Integer, nullable=False)
    success: Mapped[int] = mapped_column(Integer, nullable=False)
    failed: Mapped[int] = mapped_column(Integer, nullable=False)
