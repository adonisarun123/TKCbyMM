import re
from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite has no timezone-aware column type)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def split_list(value: str) -> list[str]:
    return [item.strip() for item in re.split(r"[,;\n]+", value or "") if item.strip()]


class GoogleAccount(Base):
    """A Google login (OAuth) or service account that can read Search Console properties."""

    __tablename__ = "google_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))  # oauth | service_account
    email: Mapped[str] = mapped_column(String(320))
    secret: Mapped[str] = mapped_column(Text)  # encrypted, see crypto.py
    properties: Mapped[list] = mapped_column(JSON, default=list)  # [{"siteUrl", "permissionLevel"}]
    properties_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    @property
    def kind_label(self) -> str:
        return "Google account" if self.kind == "oauth" else "Service account"

    def can_read(self, prop: str) -> bool:
        wanted = prop.strip().rstrip("/").lower()
        return any(p.get("siteUrl", "").rstrip("/").lower() == wanted for p in self.properties or [])


class Domain(Base):
    __tablename__ = "domains"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    site_url: Mapped[str] = mapped_column(String(500))
    gsc_property: Mapped[str] = mapped_column(String(500), default="")
    # Empty means "automatic": use whichever connected account can read the property.
    gsc_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("google_accounts.id", ondelete="SET NULL"), nullable=True, default=None
    )
    sitemap_url: Mapped[str] = mapped_column(Text, default="")  # one or more sitemap or sitemap index URLs
    brand_terms: Mapped[str] = mapped_column(Text, default="")
    alert_emails: Mapped[str] = mapped_column(Text, default="")
    schedule: Mapped[str] = mapped_column(String(20), default="weekly")  # off | daily | weekly
    schedule_day: Mapped[str] = mapped_column(String(3), default="mon")
    schedule_hour: Mapped[int] = mapped_column(Integer, default=7)
    email_mode: Mapped[str] = mapped_column(String(20), default="always")  # always | issues | never
    lookback_days: Mapped[int] = mapped_column(Integer, default=28)
    max_pages: Mapped[int] = mapped_column(Integer, default=200)
    min_impressions: Mapped[int] = mapped_column(Integer, default=100)
    thin_content_words: Mapped[int] = mapped_column(Integer, default=300)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # When the schedule was last turned on or changed. Runs due before this aren't caught up.
    schedule_set_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=None)

    runs: Mapped[list["Run"]] = relationship(
        back_populates="domain", cascade="all, delete-orphan", passive_deletes=True
    )

    @property
    def brand_list(self) -> list[str]:
        return [b.lower() for b in split_list(self.brand_terms)]

    @property
    def email_list(self) -> list[str]:
        return split_list(self.alert_emails)

    @property
    def sitemap_list(self) -> list[str]:
        return split_list(self.sitemap_url)


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    domain_id: Mapped[int] = mapped_column(ForeignKey("domains.id", ondelete="CASCADE"), index=True)
    trigger: Mapped[str] = mapped_column(String(20))  # manual | scheduled
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | running | done | failed
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    period_start: Mapped[str] = mapped_column(String(10), default="")
    period_end: Mapped[str] = mapped_column(String(10), default="")
    log: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    stats: Mapped[dict] = mapped_column(JSON, default=dict)
    clouds: Mapped[dict] = mapped_column(JSON, default=dict)

    domain: Mapped[Domain] = relationship(back_populates="runs")
    findings: Mapped[list["Finding"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    pages: Mapped[list["Page"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)
    query_rows: Mapped[list["QueryRow"]] = relationship(cascade="all, delete-orphan", passive_deletes=True)


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(1000))
    final_url: Mapped[str] = mapped_column(String(1000), default="")
    status_code: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(Text, default="")
    meta_description: Mapped[str] = mapped_column(Text, default="")
    h1: Mapped[str] = mapped_column(Text, default="")
    h1_count: Mapped[int] = mapped_column(Integer, default=0)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    canonical: Mapped[str] = mapped_column(String(1000), default="")
    noindex: Mapped[bool] = mapped_column(Boolean, default=False)
    schema_types: Mapped[str] = mapped_column(Text, default="")
    question_headings: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(Text, default="")


class QueryRow(Base):
    __tablename__ = "query_rows"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    query: Mapped[str] = mapped_column(String(500))
    page: Mapped[str] = mapped_column(String(1000))
    clicks: Mapped[int] = mapped_column(Integer, default=0)
    impressions: Mapped[int] = mapped_column(Integer, default=0)
    ctr: Mapped[float] = mapped_column(Float, default=0.0)
    position: Mapped[float] = mapped_column(Float, default=0.0)


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(40))
    category: Mapped[str] = mapped_column(String(20))
    severity: Mapped[str] = mapped_column(String(10))
    title: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(1000), default="")
    query: Mapped[str] = mapped_column(String(500), default="")
    impressions: Mapped[int] = mapped_column(Integer, default=0)
