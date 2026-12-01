"""System administration: who runs the platform, what each of them may do, the audit log and platform settings.

Two separate levels of administration:
- Family administration: User.role ("Admin" … "Viewer"), for one family only (routers/admin.py). Unchanged here.
- System administration: a PlatformAdmin row, for the whole platform. Being a family Admin never gives any of it.

The original owner is created only by scripts/provision_owner.py (run by whoever deploys the server), never by the
API, an email address or the web app; there is at most one, and nobody can change or remove them through the API.
Other administrators are invited by the owner (or by an administrator the owner allowed to) and get only the
permissions they were given. Every check here reads the database on each request, so a change takes effect at once.
"""
import hashlib
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Generic, TypeVar

from fastapi import Depends, HTTPException, Query, Request, status
from pydantic import BaseModel
from sqlmodel import Session, func, select

from app.auth import get_current_user
from app.db import get_session
from app.models import AuditEvent, PlatformAdmin, SystemSetting, User, now
from app.ratelimit import client_ip

log = logging.getLogger("familyroots")

# ---------- permissions ----------

PERMISSIONS: dict[str, str] = {
    "dashboard.view": "See the dashboard's platform statistics and trends",
    "users.view": "See user accounts, their family and role, and account history",
    "users.manage": "Suspend, reactivate and deactivate user accounts",
    "families.view": "See family groups, their administrators and members (never their private content)",
    "families.manage": "Suspend and reactivate family groups",
    "audit.view": "Read the audit log",
    "security.view": "See sign-in monitoring and security events",
    "announcements.manage": "Create, publish and archive platform announcements",
    "settings.manage": "Change platform settings, including maintenance mode",
    "health.view": "See system health",
    "admins.manage": "Invite administrators and change, suspend or revoke them (only the owner can give this)",
}
# Only the owner may hand these out, so an administrator can never create a peer who could act against them.
OWNER_ONLY_GRANTS = {"admins.manage"}


def check_permissions(perms: list[str]) -> list[str]:
    unknown = sorted(set(perms) - set(PERMISSIONS))
    if unknown:
        raise HTTPException(422, f"Unknown permission: {', '.join(unknown)}")
    return sorted(set(perms))


@dataclass
class Staff:
    """The signed-in System Administrator making this request."""
    user: User
    admin: PlatformAdmin
    ip: str
    permissions: set[str] = field(default_factory=set)

    @property
    def is_owner(self) -> bool:
        return self.admin.is_owner

    @property
    def role(self) -> str:
        return "owner" if self.is_owner else "administrator"

    def can(self, perm: str) -> bool:
        return self.is_owner or perm in self.permissions


def active_admin(db: Session, user_id: int) -> PlatformAdmin | None:
    a = db.get(PlatformAdmin, user_id)
    return a if a and a.status == "active" else None


def platform_role(db: Session, user: User) -> str:
    """For the audit log: owner, administrator or member."""
    a = active_admin(db, user.id)
    return "member" if not a else "owner" if a.is_owner else "administrator"


def permissions_of(admin: PlatformAdmin) -> list[str]:
    return sorted(PERMISSIONS) if admin.is_owner else sorted(set(admin.permissions or []) & set(PERMISSIONS))


def require_platform(*perms: str):
    """Use as a route dependency: the caller must be an active System Administrator holding every one of `perms`
    (the owner holds all of them). 401 when not signed in, 403 otherwise; refusals are written to the audit log."""
    for p in perms:
        assert p in PERMISSIONS, p

    def check(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_session)) -> Staff:
        ip = client_ip(request)
        admin = active_admin(db, user.id)
        if not admin:
            audit(db, "security", "sysadmin.access_denied", actor=user, actor_role="member", ip=ip, result="denied",
                  details={"path": request.url.path, "method": request.method})
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This needs a System Administrator account")
        staff = Staff(user=user, admin=admin, ip=ip, permissions=set(permissions_of(admin)))
        missing = [p for p in perms if not staff.can(p)]
        if missing:
            audit(db, "security", "sysadmin.permission_denied", actor=user, actor_role=staff.role, ip=ip, result="denied",
                  details={"path": request.url.path, "method": request.method, "missing": missing})
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"Needs permission: {', '.join(missing)}")
        return staff

    return check


# ---------- audit log ----------

def audit(db: Session, category: str, action: str, *, actor: User | None = None, actor_role: str | None = None,
          resource_type: str | None = None, resource_id: str | int | None = None, result: str = "success",
          ip: str | None = None, details: dict | None = None, commit: bool = True) -> AuditEvent:
    """Add one entry to the audit log. With commit=False it joins the caller's transaction, so the change and its
    record are saved together or not at all. Never pass passwords, tokens or private content in `details`."""
    ev = AuditEvent(category=category, action=action, result=result, ip=ip, details=details or {},
                    actor_user_id=actor.id if actor else None, actor_name=actor.name if actor else None,
                    actor_role=actor_role or ("anonymous" if actor is None else None),
                    resource_type=resource_type, resource_id=None if resource_id is None else str(resource_id))
    db.add(ev)
    if commit:
        db.commit()
    return ev


def staff_audit(db: Session, staff: Staff, action: str, resource_type: str, resource_id, details: dict | None = None,
                result: str = "success", commit: bool = False) -> AuditEvent:
    """An administrative action by the System Administrator making this request."""
    return audit(db, "admin", action, actor=staff.user, actor_role=staff.role, resource_type=resource_type,
                 resource_id=resource_id, result=result, ip=staff.ip, details=details, commit=commit)


def email_fingerprint(email: str) -> str:
    """Lets the security page group failed sign-ins for an address that has no account, without storing it."""
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()[:16]


# ---------- settings ----------

LANGUAGES = ("en", "fr", "rw", "sw")
REGISTRATION = ("open", "invitation_only", "closed")

# key -> default. What each value may be is checked by SettingsIn (routers/sysadmin_platform.py).
DEFAULT_SETTINGS: dict = {
    "platform_name": "FamilyRoots",
    "registration": "open",  # open | invitation_only (no new families) | closed (no new accounts)
    "maintenance_enabled": False,
    "maintenance_message": "FamilyRoots is being updated. Please come back in a little while.",
    "languages": list(LANGUAGES),
    "default_language": "en",
    "admin_invite_days": 7,  # how long an administrator invitation works
    "failed_login_alert": 5,  # failed sign-ins (per account or address, per day) shown as suspicious
}


class _SettingsCache:
    """Settings are read on every API call while maintenance mode is checked, so they are kept for a few seconds.
    One server process (see realtime.py); a change made here clears it at once."""
    TTL = 5.0

    def __init__(self) -> None:
        self.value: dict | None = None
        self.at = 0.0
        self.lock = threading.Lock()

    def get(self, db: Session) -> dict:
        with self.lock:
            if self.value is not None and time.monotonic() - self.at < self.TTL:
                return dict(self.value)
        stored = {s.key: (s.value or {}).get("v") for s in db.exec(select(SystemSetting)).all()}
        value = {k: stored.get(k, d) if stored.get(k) is not None else d for k, d in DEFAULT_SETTINGS.items()}
        with self.lock:
            self.value, self.at = value, time.monotonic()
        return dict(value)

    def clear(self) -> None:
        with self.lock:
            self.value = None


settings_cache = _SettingsCache()


def get_settings(db: Session) -> dict:
    return settings_cache.get(db)


def save_settings(db: Session, changes: dict, by: User) -> dict:
    """Store changed settings; returns {key: [old, new]} for the ones that really changed. Doesn't commit."""
    current = get_settings(db)
    changed = {}
    for key, value in changes.items():
        if key not in DEFAULT_SETTINGS or current.get(key) == value:
            continue
        row = db.get(SystemSetting, key) or SystemSetting(key=key)
        row.value, row.updated_by, row.updated_at = {"v": value}, by.id, now()
        db.add(row)
        changed[key] = [current.get(key), value]
    settings_cache.clear()
    return changed


# ---------- maintenance mode ----------

# While maintenance mode is on, only these API paths answer everyone (signing in, the account, the platform's own
# status and announcements, and accepting an administrator invitation); System Administrators keep full access.
MAINTENANCE_OPEN = ("/auth/", "/platform/", "/system-admin/", "/admin-invitations/", "/announcements")
MAINTENANCE_OPEN_EXACT = ("/me",)


def maintenance_blocks(db: Session, path: str, token: str | None) -> str | None:
    """The message to answer with when maintenance mode keeps this request out, else None."""
    s = get_settings(db)
    if not s["maintenance_enabled"]:
        return None
    if path in MAINTENANCE_OPEN_EXACT or path.startswith(MAINTENANCE_OPEN):
        return None
    if token:
        from app.auth import user_from_token

        user = user_from_token(token, db)
        if user and active_admin(db, user.id):
            return None
    return s["maintenance_message"]


# ---------- the original owner (scripts/provision_owner.py) ----------

class ProvisionError(Exception):
    pass


def provision_owner(db: Session, email: str, transfer: bool = False) -> PlatformAdmin:
    """Make the account with this email the platform's original owner. Refuses when there already is one, unless
    `transfer`, which hands ownership over (the previous owner stays an administrator with every permission).
    Only ever called by the provisioning script, by someone with access to the server's database."""
    user = db.exec(select(User).where(User.email == email.strip().lower())).first()
    if not user:
        raise ProvisionError(f"No account with the email {email!r}. Create it in the app first (Create account).")
    if user.removed_at or user.suspended_at:
        raise ProvisionError("That account can't sign in (removed, closed or suspended). Restore it first.")
    current = db.exec(select(PlatformAdmin).where(PlatformAdmin.is_owner == True)).first()  # noqa: E712
    if current and current.user_id == user.id:
        if current.status != "active":
            current.status, current.suspended_at, current.revoked_at, current.updated_at = "active", None, None, now()
            db.add(current)
            audit(db, "admin", "owner.restore", actor=None, actor_role="provisioning", resource_type="administrator",
                  resource_id=user.id, details={"via": "provision_owner.py"}, commit=False)
            db.commit()
        return current
    if current and not transfer:
        raise ProvisionError("The platform already has an owner. Use --transfer to hand ownership to this account.")
    if current:
        current.is_owner, current.permissions, current.updated_at = False, sorted(PERMISSIONS), now()
        db.add(current)
        db.flush()  # the one-owner index must see the old owner step down first
    admin = db.get(PlatformAdmin, user.id) or PlatformAdmin(user_id=user.id)
    admin.is_owner, admin.status, admin.permissions = True, "active", []
    admin.suspended_at = admin.revoked_at = None
    admin.updated_at = now()
    db.add(admin)
    audit(db, "admin", "owner.transfer" if current else "owner.provision", actor=None, actor_role="provisioning",
          resource_type="administrator", resource_id=user.id,
          details={"via": "provision_owner.py", **({"previous_owner": current.user_id} if current else {})}, commit=False)
    db.commit()
    db.refresh(admin)
    return admin


# ---------- lists ----------

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    size: int


def paginate(db: Session, stmt, page: int, size: int) -> tuple[list, int]:
    """One page of `stmt`'s rows and how many there are in all (two queries, whatever the page size)."""
    total = db.exec(select(func.count()).select_from(stmt.order_by(None).subquery())).one()
    rows = db.exec(stmt.offset((page - 1) * size).limit(size)).all()
    return list(rows), total


PAGE = Query(1, ge=1, le=10_000)
SIZE = Query(25, ge=1, le=100)


# ---------- what this server process has seen (the System health page) ----------

class Monitor:
    """Kept in memory by this server process (one process, see realtime.py): when it started, when the database last
    answered a health check, and how many requests failed with a server error since it started."""

    def __init__(self) -> None:
        self.started_at = now()
        self.last_ok: datetime | None = None
        self.errors = 0
        self.last_error_at: datetime | None = None
        self.last_error_path: str | None = None
        self.lock = threading.Lock()

    def ok(self) -> None:
        with self.lock:
            self.last_ok = now()

    def error(self, path: str) -> None:
        with self.lock:
            self.errors += 1
            self.last_error_at, self.last_error_path = now(), path


monitor = Monitor()
