"""Web Portal Backend — Two products in one Flask app.

Two completely separate interfaces:
  1. Researcher Portal (/researcher/*)
     - Login, API key management, chat UI, usage dashboard
  2. Owner Console (/owner/*)
     - Alerts, user management, bans, audit logs, custody monitoring

Authentication: simple JWT for prototype (replace with Cognito in production).
"""

import os
import secrets
from datetime import datetime, timedelta
from functools import wraps

import jwt
from flask import Flask, render_template, request, jsonify, redirect, session
from werkzeug.security import generate_password_hash, check_password_hash

# Import existing defense stack
from db import (
    engine, Base, QueryLog, Alert, BanList, ResearcherKey,
    register_key, get_tier, get_alerts, ban, is_banned,
)
from sqlalchemy.orm import Session as SASession

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET", secrets.token_hex(32))

JWT_SECRET = os.getenv("JWT_SECRET", secrets.token_hex(32))
JWT_EXPIRY_HOURS = 24

# ── User model (portal logins, not API keys) ────────────────────────────────

from sqlalchemy import Column, String, Boolean, DateTime
from db import Base

class PortalUser(Base):
    __tablename__ = "portal_users"
    
    username = Column(String, primary_key=True)
    password_hash = Column(String, nullable=False)
    role = Column(String, default="researcher")  # researcher | owner
    created = Column(DateTime, default=datetime.utcnow)
    active = Column(Boolean, default=True)

Base.metadata.create_all(engine)


def create_user(username: str, password: str, role: str = "researcher"):
    with SASession(engine) as s:
        existing = s.query(PortalUser).filter_by(username=username).first()
        if existing:
            return None
        user = PortalUser(
            username=username,
            password_hash=generate_password_hash(password),
            role=role,
        )
        s.add(user)
        s.commit()
        return user


def verify_user(username: str, password: str):
    with SASession(engine) as s:
        user = s.query(PortalUser).filter_by(username=username, active=True).first()
        if user and check_password_hash(user.password_hash, password):
            return {"username": user.username, "role": user.role}
    return None


# ── JWT helpers ──────────────────────────────────────────────────────────────

def create_token(username: str, role: str) -> str:
    payload = {
        "username": username,
        "role": role,
        "exp": datetime.utcnow() + timedelta(hours=JWT_EXPIRY_HOURS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def decode_token(token: str):
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
    except:
        return None


def login_required(role=None):
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            token = session.get("token")
            if not token:
                return redirect("/login")
            payload = decode_token(token)
            if not payload:
                return redirect("/login")
            if role and payload.get("role") != role:
                return "Forbidden", 403
            return f(payload, *args, **kwargs)
        return wrapped
    return decorator


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC — Login / Logout
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")
    
    data = request.json if request.is_json else request.form
    username = data.get("username", "").strip()
    password = data.get("password", "")
    
    user = verify_user(username, password)
    if not user:
        return jsonify({"error": "Invalid credentials"}), 401
    
    token = create_token(user["username"], user["role"])
    session["token"] = token
    
    redirect_url = "/owner/dashboard" if user["role"] == "owner" else "/researcher/dashboard"
    return jsonify({"redirect": redirect_url})


@app.route("/logout")
def logout():
    session.pop("token", None)
    return redirect("/")


# ══════════════════════════════════════════════════════════════════════════════
# RESEARCHER PORTAL
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/researcher/dashboard")
@login_required(role="researcher")
def researcher_dashboard(payload):
    return render_template("researcher/dashboard.html", username=payload["username"])


@app.route("/researcher/keys")
@login_required(role="researcher")
def researcher_keys(payload):
    username = payload["username"]
    with SASession(engine) as s:
        keys = s.query(ResearcherKey).filter_by(name=username).all()
        key_list = [{"key": k.api_key, "tier": k.tier, "active": k.active} for k in keys]
    return render_template("researcher/keys.html", keys=key_list)


@app.route("/researcher/keys/create", methods=["POST"])
@login_required(role="researcher")
def create_researcher_key(payload):
    username = payload["username"]
    new_key = f"sk-research-{secrets.token_urlsafe(32)}"
    register_key(new_key, tier="researcher", name=username, institution="")
    return jsonify({"api_key": new_key})


@app.route("/researcher/chat")
@login_required(role="researcher")
def researcher_chat(payload):
    return render_template("researcher/chat.html")


@app.route("/researcher/usage")
@login_required(role="researcher")
def researcher_usage(payload):
    username = payload["username"]
    with SASession(engine) as s:
        # Find all keys for this user
        keys = s.query(ResearcherKey).filter_by(name=username).all()
        key_ids = [k.api_key for k in keys]
        
        # Get usage stats
        recent = (
            s.query(QueryLog)
            .filter(QueryLog.api_key.in_(key_ids))
            .order_by(QueryLog.ts.desc())
            .limit(100)
            .all()
        )
        
        stats = {
            "total_queries": len(recent),
            "avg_score": sum(r.score for r in recent) / len(recent) if recent else 0,
            "recent": [
                {"ts": str(r.ts), "endpoint": r.endpoint, "score": r.score,
                 "action": r.action_taken}
                for r in recent[:20]
            ],
        }
    return jsonify(stats)


# ══════════════════════════════════════════════════════════════════════════════
# OWNER CONSOLE
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/owner/dashboard")
@login_required(role="owner")
def owner_dashboard(payload):
    with SASession(engine) as s:
        total_users = s.query(PortalUser).filter_by(role="researcher").count()
        total_keys = s.query(ResearcherKey).count()
        unreviewed_alerts = s.query(Alert).filter_by(reviewed=False).count()
        banned_count = s.query(BanList).count()
    
    return render_template(
        "owner/dashboard.html",
        total_users=total_users,
        total_keys=total_keys,
        unreviewed_alerts=unreviewed_alerts,
        banned_count=banned_count,
    )


@app.route("/owner/alerts")
@login_required(role="owner")
def owner_alerts(payload):
    alerts = get_alerts(reviewed=False, limit=100)
    return render_template("owner/alerts.html", alerts=alerts)


@app.route("/owner/alerts/<int:alert_id>/review", methods=["POST"])
@login_required(role="owner")
def review_alert(payload, alert_id):
    with SASession(engine) as s:
        alert = s.query(Alert).filter_by(id=alert_id).first()
        if alert:
            alert.reviewed = True
            s.commit()
    return jsonify({"status": "reviewed"})


@app.route("/owner/users")
@login_required(role="owner")
def owner_users(payload):
    with SASession(engine) as s:
        users = s.query(PortalUser).filter_by(role="researcher").all()
        user_list = [
            {"username": u.username, "created": str(u.created), "active": u.active}
            for u in users
        ]
    return render_template("owner/users.html", users=user_list)


@app.route("/owner/users/<username>/ban", methods=["POST"])
@login_required(role="owner")
def ban_user(payload, username):
    with SASession(engine) as s:
        keys = s.query(ResearcherKey).filter_by(name=username).all()
        for k in keys:
            ban(ip="", api_key=k.api_key, reason="owner manual ban")
    return jsonify({"status": "banned", "username": username})


@app.route("/owner/audit")
@login_required(role="owner")
def owner_audit(payload):
    with SASession(engine) as s:
        logs = (
            s.query(QueryLog)
            .order_by(QueryLog.ts.desc())
            .limit(500)
            .all()
        )
        log_data = [
            {
                "id": r.id,
                "api_key": r.api_key[:12] + "..." if r.api_key else "anon",
                "ip": r.ip,
                "endpoint": r.endpoint,
                "score": r.score,
                "action": r.action_taken,
                "ts": str(r.ts),
            }
            for r in logs
        ]
    return render_template("owner/audit.html", logs=log_data)


@app.route("/owner/custody")
@login_required(role="owner")
def owner_custody(payload):
    """Placeholder for S3/CloudTrail artifact access monitoring.
    In production, queries CloudTrail or S3 access logs for model object reads."""
    custody_events = [
        {"timestamp": "2026-04-15T10:00:00Z", "principal": "InferenceRole", "action": "s3:GetObject", "object": "models/gpt-oss-120b/model.safetensors", "allowed": True},
        {"timestamp": "2026-04-15T09:50:00Z", "principal": "UnknownRole", "action": "s3:GetObject", "object": "models/gpt-oss-120b/config.json", "allowed": False},
    ]
    return render_template("owner/custody.html", events=custody_events)


# ══════════════════════════════════════════════════════════════════════════════
# Health
# ══════════════════════════════════════════════════════════════════════════════

@app.route("/health")
def health():
    return jsonify({"status": "ok", "service": "portal"})


if __name__ == "__main__":
    # Create default owner user if none exists
    with SASession(engine) as s:
        existing_owner = s.query(PortalUser).filter_by(role="owner").first()
        if not existing_owner:
            owner_pass = os.getenv("OWNER_PASSWORD", "changeme123")
            create_user("owner", owner_pass, role="owner")
            print(f"Created default owner account: username='owner', password='{owner_pass}'")
    
    app.run(host="0.0.0.0", port=5000, debug=True)
