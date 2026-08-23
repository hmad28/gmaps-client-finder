from sqlalchemy import Boolean, Column, DateTime, Float, Index, Integer, String, Text, create_engine, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from datetime import datetime, timezone
import config

engine = create_engine(f"sqlite:///{config.DB_PATH}", connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False)


class Base(DeclarativeBase):
    pass


class Prospect(Base):
    __tablename__ = "prospects"
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, nullable=False)
    phone = Column(String)
    address = Column(String)
    rating = Column(Float)
    reviews = Column(Integer)
    category = Column(String)
    search_query = Column(String)
    wa_link = Column(String)
    maps_url = Column(String)
    contacted = Column(Boolean, default=False)
    score = Column(Integer, default=0)
    outreach_status = Column(String, default="new")
    notes = Column(String, default="")
    last_contacted_at = Column(DateTime)
    crosscheck_status = Column(String, default="pending")
    presence_status = Column(String, default="PENDING")
    official_website = Column(String)
    website_source = Column(String)
    website_confidence = Column(Integer, default=0)
    social_links = Column(Text, default="{}")
    crosscheck_error = Column(Text)
    crosschecked_at = Column(DateTime)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


Index("ix_prospects_phone", Prospect.phone)
Index("ix_prospects_presence_status", Prospect.presence_status)


class CrosscheckEvidence(Base):
    __tablename__ = "crosscheck_evidence"
    id = Column(Integer, primary_key=True, autoincrement=True)
    prospect_id = Column(Integer, nullable=False, index=True)
    source = Column(String, nullable=False)
    url = Column(Text, nullable=False)
    title = Column(Text)
    snippet = Column(Text)
    confidence = Column(Integer, default=0)
    match_breakdown = Column(Text, default="{}")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


class SearchHistory(Base):
    __tablename__ = "search_history"
    id = Column(Integer, primary_key=True, autoincrement=True)
    query = Column(String, nullable=False)
    results_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))


def init_db():
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(prospects)"))}
        migrations = {
            "score": "ALTER TABLE prospects ADD COLUMN score INTEGER DEFAULT 0",
            "outreach_status": "ALTER TABLE prospects ADD COLUMN outreach_status VARCHAR DEFAULT 'new'",
            "notes": "ALTER TABLE prospects ADD COLUMN notes VARCHAR DEFAULT ''",
            "last_contacted_at": "ALTER TABLE prospects ADD COLUMN last_contacted_at DATETIME",
            "crosscheck_status": "ALTER TABLE prospects ADD COLUMN crosscheck_status VARCHAR DEFAULT 'pending'",
            "presence_status": "ALTER TABLE prospects ADD COLUMN presence_status VARCHAR DEFAULT 'PENDING'",
            "official_website": "ALTER TABLE prospects ADD COLUMN official_website VARCHAR",
            "website_source": "ALTER TABLE prospects ADD COLUMN website_source VARCHAR",
            "website_confidence": "ALTER TABLE prospects ADD COLUMN website_confidence INTEGER DEFAULT 0",
            "social_links": "ALTER TABLE prospects ADD COLUMN social_links TEXT DEFAULT '{}'",
            "crosscheck_error": "ALTER TABLE prospects ADD COLUMN crosscheck_error TEXT",
            "crosschecked_at": "ALTER TABLE prospects ADD COLUMN crosschecked_at DATETIME",
        }
        for column, statement in migrations.items():
            if column not in columns:
                conn.execute(text(statement))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_prospects_phone_not_null ON prospects(phone) WHERE phone IS NOT NULL"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_prospects_presence_status ON prospects(presence_status)"))
