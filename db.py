"""SQLite models and helpers for audit logging, bans, and researcher tiers."""

from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import (
    Boolean, Column, DateTime, Float, Integer, String, Text,
    create_engine, func,
)
from sqlalchemy.orm import Session, declarative_base

from config import DB_PATH

engine = create_engine(DB_PATH, echo=False)
Base = declarative_base()


class QueryLog(Base):
    __tablename__ = "queries"

    id = Column(Integer, primary_key=True)
    api_key = Column(String, index=True)
    ip = Column(String, index=True)
    endpoint = Column(String)
    prompt = Column(Text)
    response = Column(Text)
    tokens_used = Column(Integer, default=0)
    score = Column(Float, default=0.0)
    action_taken = Column(String, default="none")
    sig = Column(String)
    ts = Column(DateTime, default=datetime.utcnow)


class Alert(Base):
    __tablename__ = "alerts"

    id = Column(Integer, primary_key=True)
    api_key = Column(String)
    ip = Column(String)
    severity = Column(String)           # low / medium / high / critical
    category = Column(String)           # cbrn / weapons / pathogen / clone / other
    detail = Column(Text)
    prompt_snippet = Column(Text)
    ts = Column(DateTime, default=datetime.utcnow)
    reviewed = Column(Boolean, default=False)


class BanList(Base):
    __tablename__ = "bans"

    ip = Column(String, primary_key=True)
    api_key = Column(String)
    reason = Column(String)
    banned = Column(Boolean, default=True)
    ts = Column(DateTime, default=datetime.utcnow)


class ResearcherKey(Base):
    """Tracks per-key quotas and tier for graduated access."""
    __tablename__ = "researcher_keys"

    api_key = Column(String, primary_key=True)
    tier = Column(String, default="public")    # public / researcher / admin
    name = Column(String)
    institution = Column(String)
    created = Column(DateTime, default=datetime.utcnow)
    active = Column(Boolean, default=True)


Base.metadata.create_all(engine)


# ---------------------------------------------------------------------------
# Query logging
# ---------------------------------------------------------------------------

def log_query(*, api_key: str = "", ip: str = "", endpoint: str = "",
              prompt: str = "", response: str = "", tokens_used: int = 0,
              score: float = 0.0, action_taken: str = "none", sig: str = ""):
    with Session(engine) as s:
        s.add(QueryLog(
            api_key=api_key, ip=ip, endpoint=endpoint,
            prompt=prompt, response=response, tokens_used=tokens_used,
            score=score, action_taken=action_taken, sig=sig,
        ))
        s.commit()


def get_history(ip: str, limit: int = 200) -> list[dict]:
    with Session(engine) as s:
        rows = (
            s.query(QueryLog)
            .filter_by(ip=ip)
            .order_by(QueryLog.ts.desc())
            .limit(limit)
            .all()
        )
        return [{"prompt": r.prompt, "sig": r.sig, "ts": r.ts,
                 "endpoint": r.endpoint, "tokens_used": r.tokens_used}
                for r in rows]


def get_key_history(api_key: str, limit: int = 200) -> list[dict]:
    with Session(engine) as s:
        rows = (
            s.query(QueryLog)
            .filter_by(api_key=api_key)
            .order_by(QueryLog.ts.desc())
            .limit(limit)
            .all()
        )
        return [{"prompt": r.prompt, "sig": r.sig, "ts": r.ts,
                 "endpoint": r.endpoint, "tokens_used": r.tokens_used}
                for r in rows]


def get_request_count(ip: str, minutes: int = 60) -> int:
    cutoff = datetime.utcnow() - timedelta(minutes=minutes)
    with Session(engine) as s:
        return (
            s.query(func.count(QueryLog.id))
            .filter(QueryLog.ip == ip, QueryLog.ts >= cutoff)
            .scalar() or 0
        )


# ---------------------------------------------------------------------------
# Bans
# ---------------------------------------------------------------------------

def is_banned(ip: str, api_key: str = "") -> bool:
    with Session(engine) as s:
        row = s.query(BanList).filter(
            (BanList.ip == ip) | (BanList.api_key == api_key)
        ).first()
        return row is not None and row.banned


def ban(ip: str, api_key: str = "", reason: str = "auto"):
    with Session(engine) as s:
        s.merge(BanList(ip=ip, api_key=api_key, reason=reason, banned=True))
        s.commit()


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------

def create_alert(*, api_key: str = "", ip: str = "", severity: str = "low",
                 category: str = "other", detail: str = "",
                 prompt_snippet: str = ""):
    with Session(engine) as s:
        s.add(Alert(
            api_key=api_key, ip=ip, severity=severity,
            category=category, detail=detail, prompt_snippet=prompt_snippet,
        ))
        s.commit()


def get_alerts(reviewed: Optional[bool] = None, limit: int = 100) -> list[dict]:
    with Session(engine) as s:
        q = s.query(Alert).order_by(Alert.ts.desc())
        if reviewed is not None:
            q = q.filter_by(reviewed=reviewed)
        rows = q.limit(limit).all()
        return [
            {"id": r.id, "severity": r.severity, "category": r.category,
             "detail": r.detail, "prompt_snippet": r.prompt_snippet,
             "ts": str(r.ts), "reviewed": r.reviewed}
            for r in rows
        ]


# ---------------------------------------------------------------------------
# Researcher keys
# ---------------------------------------------------------------------------

def get_tier(api_key: str) -> str:
    if not api_key:
        return "public"
    with Session(engine) as s:
        row = s.query(ResearcherKey).filter_by(api_key=api_key, active=True).first()
        if row:
            return row.tier
    return "public"


def register_key(api_key: str, tier: str = "researcher",
                 name: str = "", institution: str = ""):
    with Session(engine) as s:
        s.merge(ResearcherKey(
            api_key=api_key, tier=tier, name=name, institution=institution,
        ))
        s.commit()
