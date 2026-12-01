"""System administration of the whole platform: statistics, user accounts, family groups, the audit log, security
monitoring and system health. Every route needs an active System Administrator with the permission it names
(app/platform.py); the original owner has them all.

Family privacy: administrators see what a family *is* (its name, dates, who has which role, how many items it holds)
but never its content (memories, stories, records, messages) or its join code.
"""
import os
import time
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import and_, or_, text
from sqlmodel import Session, func, select

from app import mail
from app.config import settings
from app.db import SQLITE, engine, get_session, migration_status
from app.models import (AdminInvitation, Album, AuditEvent, Event, Family, Invite, JoinRequest, LegacyRecord, Memory, Person, PlatformAdmin,
                        Story, Thread, User, iso, now)
from app.platform import (PAGE, SIZE, Page, Staff, get_settings, monitor, paginate, require_platform, staff_audit)
from app.routers.privacy import GRACE_DAYS

router = APIRouter(prefix="/system-admin", tags=["system administration"])

USER_STATUSES = ("active", "suspended", "deactivated", "removed", "closed")
CLOSED = User.email.like("%@closed.invalid")  # privacy.close_due_accounts gives closed accounts this address


def user_status(u: User) -> str:
    if u.email.endswith("@closed.invalid"):
        return "closed"
    if u.suspended_at:
        return "deactivated" if u.deletion_requested_at else "suspended"
    if u.removed_at:
        return "removed"
    return "active"


def status_filter(status: str):
    return {
        "closed": CLOSED,
        "deactivated": and_(~CLOSED, User.suspended_at != None, User.deletion_requested_at != None),  # noqa: E711
        "suspended": and_(~CLOSED, User.suspended_at != None, User.deletion_requested_at == None),  # noqa: E711
        "removed": and_(~CLOSED, User.suspended_at == None, User.removed_at != None),  # noqa: E711
        "active": and_(~CLOSED, User.suspended_at == None, User.removed_at == None),  # noqa: E711
    }[status]


def day_start(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def count(db: Session, model, *where) -> int:
    return db.exec(select(func.count()).select_from(model).where(*where)).one()


# ---------- schemas ----------

class UserRow(BaseModel):
    id: int
    name: str
    email: str
    family_id: int
    family_name: str | None
    family_role: str
    status: str
    platform_role: str | None  # owner | administrator, while active
    created_at: str | None
    last_login: str | None


class FamilyRow(BaseModel):
    id: int
    name: str
    created_at: str | None
    status: str  # active | suspended
    members: int  # accounts that can sign in
    admins: int
    people: int  # people in the tree


class EventOut(BaseModel):
    id: str
    at: str
    category: str
    action: str
    result: str
    actor_user_id: int | None
    actor_name: str | None
    actor_role: str | None
    resource_type: str | None
    resource_id: str | None
    ip: str | None
    details: dict


class StatsOut(BaseModel):
    users_total: int
    users_active: int
    users_suspended: int
    users_deactivated: int
    users_removed: int
    users_closed: int
    users_active_30d: int  # signed in within 30 days
    registrations_7d: int
    registrations_30d: int
    families_total: int
    families_suspended: int
    families_30d: int
    people: int  # family members in the trees
    platform_admins: int
    pending_admin_invitations: int


class Health(BaseModel):
    status: str  # ok | degraded | error
    checked_at: str
    database_ms: float | None


class OverviewOut(BaseModel):
    stats: StatsOut
    health: Health
    # Each list is only filled when the administrator may see it (None otherwise).
    recent_users: list[UserRow] | None
    recent_families: list[FamilyRow] | None
    recent_admin_activity: list[EventOut] | None
    recent_logins: list[EventOut] | None
    security_events: list[EventOut] | None


class TrendPoint(BaseModel):
    date: str
    registrations: int
    families: int
    logins: int
    failed_logins: int
    admin_actions: int


class TrendsOut(BaseModel):
    days: int
    series: list[TrendPoint]
    user_status: dict[str, int]


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)

    model_config = {"json_schema_extra": {"examples": [{"reason": "Reported for sending spam to other families"}]}}


class Suspension(BaseModel):
    at: str
    by: str | None
    reason: str | None


class FamilyRef(BaseModel):
    id: int
    name: str
    status: str


class UserDetail(BaseModel):
    id: int
    name: str
    email: str
    email_verified: bool
    status: str
    family: FamilyRef | None
    family_role: str
    linked_to_tree: bool
    created_at: str | None
    last_login: str | None
    suspension: Suspension | None
    closure_due: str | None  # when a deactivated account closes for good, unless reactivated first
    platform_role: str | None
    platform_status: str | None
    activity: list[EventOut]


class MemberRow(BaseModel):
    user_id: int
    name: str
    email: str | None  # only for administrators with users.view
    role: str
    status: str
    joined: str | None
    last_login: str | None


class FamilyDetail(BaseModel):
    id: int
    name: str
    created_at: str | None
    status: str
    suspension: Suspension | None
    counts: dict[str, int]  # how much the family holds, never what
    admins: list[MemberRow]
    members: list[MemberRow]
    activity: list[EventOut]


# ---------- helpers ----------

def event_out(e: AuditEvent) -> EventOut:
    return EventOut(id=e.id, at=iso(e.at), category=e.category, action=e.action, result=e.result,
                    actor_user_id=e.actor_user_id, actor_name=e.actor_name, actor_role=e.actor_role,
                    resource_type=e.resource_type, resource_id=e.resource_id, ip=e.ip, details=e.details or {})


def user_rows(rows) -> list[UserRow]:
    """From (User, family name, PlatformAdmin) rows."""
    return [UserRow(id=u.id, name=u.name, email=u.email, family_id=u.family_id, family_name=fname, family_role=u.role,
                    status=user_status(u), platform_role=("owner" if a.is_owner else "administrator") if a and a.status == "active" else None,
                    created_at=iso(u.created_at), last_login=iso(u.last_active)) for u, fname, a in rows]


def users_select():
    return (select(User, Family.name, PlatformAdmin).join(Family, Family.id == User.family_id, isouter=True)
            .join(PlatformAdmin, PlatformAdmin.user_id == User.id, isouter=True))


def family_counts():
    """Subqueries counting each family's accounts, Admins and tree people, so a page of families is one query."""
    members = (select(User.family_id, func.count().label("n")).where(User.removed_at == None, User.suspended_at == None)  # noqa: E711
               .group_by(User.family_id).subquery())
    admins = (select(User.family_id, func.count().label("n")).where(User.removed_at == None, User.role == "Admin")  # noqa: E711
              .group_by(User.family_id).subquery())
    people = select(Person.family_id, func.count().label("n")).where(Person.deleted_at == None).group_by(Person.family_id).subquery()  # noqa: E711
    stmt = (select(Family, func.coalesce(members.c.n, 0), func.coalesce(admins.c.n, 0), func.coalesce(people.c.n, 0))
            .join(members, members.c.family_id == Family.id, isouter=True)
            .join(admins, admins.c.family_id == Family.id, isouter=True)
            .join(people, people.c.family_id == Family.id, isouter=True))
    return stmt


def family_rows(rows) -> list[FamilyRow]:
    """From (Family, members, admins, people) rows."""
    return [FamilyRow(id=f.id, name=f.name, created_at=iso(f.created_at), status="suspended" if f.suspended_at else "active",
                      members=m, admins=a, people=p) for f, m, a, p in rows]


def recent_events(db: Session, *where, limit: int = 8) -> list[EventOut]:
    return [event_out(e) for e in db.exec(select(AuditEvent).where(*where).order_by(AuditEvent.at.desc()).limit(limit)).all()]


def check_database() -> tuple[bool, float | None]:
    started = time.perf_counter()
    try:
        with Session(engine) as s:
            s.exec(text("SELECT 1"))
    except Exception:
        return False, None
    monitor.ok()
    return True, round((time.perf_counter() - started) * 1000, 1)


def suspension_of(db: Session, at, by_id, reason) -> Suspension | None:
    if not at:
        return None
    by = db.get(User, by_id) if by_id else None
    return Suspension(at=iso(at), by=by.name if by else None, reason=reason)


# ---------- overview ----------

def stats(db: Session) -> StatsOut:
    t = now()
    return StatsOut(
        users_total=count(db, User),
        users_active=count(db, User, status_filter("active")),
        users_suspended=count(db, User, status_filter("suspended")),
        users_deactivated=count(db, User, status_filter("deactivated")),
        users_removed=count(db, User, status_filter("removed")),
        users_closed=count(db, User, status_filter("closed")),
        users_active_30d=count(db, User, status_filter("active"), User.last_active >= t - timedelta(days=30)),
        registrations_7d=count(db, User, User.created_at >= t - timedelta(days=7)),
        registrations_30d=count(db, User, User.created_at >= t - timedelta(days=30)),
        families_total=count(db, Family),
        families_suspended=count(db, Family, Family.suspended_at != None),  # noqa: E711
        families_30d=count(db, Family, Family.created_at >= t - timedelta(days=30)),
        people=count(db, Person, Person.deleted_at == None),  # noqa: E711
        platform_admins=count(db, PlatformAdmin, PlatformAdmin.status == "active"),
        pending_admin_invitations=count(db, AdminInvitation, AdminInvitation.accepted_at == None,  # noqa: E711
                                        AdminInvitation.revoked_at == None, AdminInvitation.expires_at > t),  # noqa: E711
    )


@router.get("/overview", response_model=OverviewOut)
def overview(staff: Staff = Depends(require_platform("dashboard.view")), db: Session = Depends(get_session)):
    """The dashboard: platform statistics, a health indicator, and the latest activity the administrator may see."""
    ok, ms = check_database()
    return OverviewOut(
        stats=stats(db),
        health=Health(status="ok" if ok else "error", checked_at=iso(now()), database_ms=ms),
        recent_users=user_rows(db.exec(users_select().order_by(User.created_at.desc()).limit(6)).all()) if staff.can("users.view") else None,
        recent_families=family_rows(db.exec(family_counts().order_by(Family.created_at.desc()).limit(6)).all()) if staff.can("families.view") else None,
        recent_admin_activity=recent_events(db, AuditEvent.category == "admin") if staff.can("audit.view") else None,
        recent_logins=recent_events(db, AuditEvent.action == "auth.login") if staff.can("security.view") else None,
        security_events=recent_events(db, AuditEvent.category == "security", AuditEvent.result != "success") if staff.can("security.view") else None,
    )


@router.get("/trends", response_model=TrendsOut)
def trends(days: int = Query(30, ge=7, le=365), _: Staff = Depends(require_platform("dashboard.view")),
           db: Session = Depends(get_session)):
    """Per day for the last `days` days (UTC): new accounts, new families, sign-ins, failed sign-ins and
    administrative actions; and how many accounts are in each status now."""
    first = (now() - timedelta(days=days - 1)).date()
    since = day_start(first)

    def per_day(column, *where) -> Counter:
        return Counter(iso(t)[:10] for t in db.exec(select(column).where(column >= since, *where)).all())

    regs = per_day(User.created_at)
    fams = per_day(Family.created_at)
    logins = per_day(AuditEvent.at, AuditEvent.action == "auth.login")
    failed = per_day(AuditEvent.at, AuditEvent.action == "auth.login_failed")
    admin = per_day(AuditEvent.at, AuditEvent.category == "admin")
    series = []
    for i in range(days):
        d = (first + timedelta(days=i)).isoformat()
        series.append(TrendPoint(date=d, registrations=regs[d], families=fams[d], logins=logins[d], failed_logins=failed[d],
                                 admin_actions=admin[d]))
    return TrendsOut(days=days, series=series, user_status={s: count(db, User, status_filter(s)) for s in USER_STATUSES})


# ---------- users ----------

@router.get("/users", response_model=Page[UserRow])
def list_users(q: str | None = Query(None, max_length=120), status: str | None = Query(None, pattern="^(active|suspended|deactivated|removed|closed)$"),
               joined_from: date | None = None, joined_to: date | None = None,
               sort: str = Query("newest", pattern="^(newest|oldest|name|last_login)$"), page: int = PAGE, size: int = SIZE,
               _: Staff = Depends(require_platform("users.view")), db: Session = Depends(get_session)):
    """Search by name, email or account id; filter by status and registration date."""
    stmt = users_select()
    if q and q.strip():
        term = q.strip()
        like = f"%{term.lower()}%"
        conds = [func.lower(User.name).like(like), func.lower(User.email).like(like)]
        if term.isdigit():
            conds.append(User.id == int(term))
        stmt = stmt.where(or_(*conds))
    if status:
        stmt = stmt.where(status_filter(status))
    if joined_from:
        stmt = stmt.where(User.created_at >= day_start(joined_from))
    if joined_to:
        stmt = stmt.where(User.created_at < day_start(joined_to + timedelta(days=1)))
    order = {"newest": (User.created_at.desc(), User.id.desc()), "oldest": (User.created_at, User.id),
             "name": (func.lower(User.name), User.id), "last_login": (User.last_active.desc().nulls_last(), User.id)}[sort]
    rows, total = paginate(db, stmt.order_by(*order), page, size)
    return Page[UserRow](items=user_rows(rows), total=total, page=page, size=size)


def get_user(db: Session, uid: int) -> User:
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "Account not found")
    return u


def user_detail(db: Session, u: User) -> UserDetail:
    family = db.get(Family, u.family_id)
    a = db.get(PlatformAdmin, u.id)
    activity = recent_events(db, or_(and_(AuditEvent.resource_type == "user", AuditEvent.resource_id == str(u.id)),
                                     AuditEvent.actor_user_id == u.id), limit=50)
    due = u.deletion_requested_at + timedelta(days=GRACE_DAYS) if u.deletion_requested_at and not u.email.endswith("@closed.invalid") else None
    return UserDetail(id=u.id, name=u.name, email=u.email, email_verified=u.email_verified_at is not None, status=user_status(u),
                      family=FamilyRef(id=family.id, name=family.name, status="suspended" if family.suspended_at else "active") if family else None,
                      family_role=u.role, linked_to_tree=u.person_id is not None, created_at=iso(u.created_at),
                      last_login=iso(u.last_active), suspension=suspension_of(db, u.suspended_at, u.suspended_by, u.suspension_reason),
                      closure_due=iso(due), platform_role=("owner" if a.is_owner else "administrator") if a else None,
                      platform_status=a.status if a else None, activity=activity)


@router.get("/users/{uid}", response_model=UserDetail)
def read_user(uid: int, _: Staff = Depends(require_platform("users.view")), db: Session = Depends(get_session)):
    """One account: its family and role there, status, sign-ins and the account's history in the audit log."""
    return user_detail(db, get_user(db, uid))


def manageable_user(db: Session, staff: Staff, uid: int) -> User:
    u = get_user(db, uid)
    if u.id == staff.user.id:
        raise HTTPException(403, "You can't change your own account here")
    a = db.get(PlatformAdmin, u.id)
    if a and a.is_owner:
        raise HTTPException(403, "The platform owner's account can't be changed here")
    if a and a.status != "revoked":
        raise HTTPException(403, "This account is a System Administrator. Revoke their administrator access first.")
    if user_status(u) == "closed":
        raise HTTPException(422, "This account is closed")
    return u


@router.post("/users/{uid}/suspend", response_model=UserDetail)
def suspend_user(uid: int, body: ReasonIn, staff: Staff = Depends(require_platform("users.view", "users.manage")),
                 db: Session = Depends(get_session)):
    """The account can't sign in, and is signed out everywhere at once. Nothing it holds is changed or deleted."""
    u = manageable_user(db, staff, uid)
    if u.suspended_at:
        raise HTTPException(422, "This account is already suspended")
    u.suspended_at, u.suspended_by, u.suspension_reason = now(), staff.user.id, body.reason.strip()
    db.add(u)
    staff_audit(db, staff, "user.suspend", "user", u.id, {"reason": u.suspension_reason})
    db.commit()
    db.refresh(u)
    return user_detail(db, u)


@router.post("/users/{uid}/reactivate", response_model=UserDetail)
def reactivate_user(uid: int, staff: Staff = Depends(require_platform("users.view", "users.manage")),
                    db: Session = Depends(get_session)):
    """Lift a suspension or a deactivation (which also cancels the account's scheduled closure)."""
    u = manageable_user(db, staff, uid)
    if not u.suspended_at:
        raise HTTPException(422, "This account isn't suspended")
    was = user_status(u)
    u.suspended_at = u.suspended_by = u.suspension_reason = None
    if was == "deactivated":
        u.deletion_requested_at = None
    db.add(u)
    staff_audit(db, staff, "user.reactivate", "user", u.id, {"was": was})
    db.commit()
    db.refresh(u)
    return user_detail(db, u)


@router.post("/users/{uid}/deactivate", response_model=UserDetail)
def deactivate_user(uid: int, body: ReasonIn, staff: Staff = Depends(require_platform("users.view", "users.manage")),
                    db: Session = Depends(get_session)):
    """Suspend the account and schedule it to close in 30 days, the same closure as when someone closes their own
    account: profile, messages and settings go then; the family keeps its tree, memories and stories. Until then,
    /reactivate undoes it completely."""
    u = manageable_user(db, staff, uid)
    if user_status(u) == "deactivated":
        raise HTTPException(422, "This account is already deactivated")
    t = now()
    u.suspended_at, u.suspended_by, u.suspension_reason = u.suspended_at or t, staff.user.id, body.reason.strip()
    u.deletion_requested_at = u.deletion_requested_at or t
    db.add(u)
    staff_audit(db, staff, "user.deactivate", "user", u.id,
                {"reason": u.suspension_reason, "closes": iso(u.deletion_requested_at + timedelta(days=GRACE_DAYS))})
    db.commit()
    db.refresh(u)
    return user_detail(db, u)


# ---------- families ----------

@router.get("/families", response_model=Page[FamilyRow])
def list_families(q: str | None = Query(None, max_length=120), status: str | None = Query(None, pattern="^(active|suspended)$"),
                  created_from: date | None = None, created_to: date | None = None,
                  sort: str = Query("newest", pattern="^(newest|oldest|name|members)$"), page: int = PAGE, size: int = SIZE,
                  _: Staff = Depends(require_platform("families.view")), db: Session = Depends(get_session)):
    """Search by name or id; filter by status and creation date."""
    stmt = family_counts()
    if q and q.strip():
        term = q.strip()
        conds = [func.lower(Family.name).like(f"%{term.lower()}%")]
        if term.isdigit():
            conds.append(Family.id == int(term))
        stmt = stmt.where(or_(*conds))
    if status == "suspended":
        stmt = stmt.where(Family.suspended_at != None)  # noqa: E711
    elif status == "active":
        stmt = stmt.where(Family.suspended_at == None)  # noqa: E711
    if created_from:
        stmt = stmt.where(Family.created_at >= day_start(created_from))
    if created_to:
        stmt = stmt.where(Family.created_at < day_start(created_to + timedelta(days=1)))
    members_col = stmt.selected_columns[1]
    order = {"newest": (Family.created_at.desc(), Family.id.desc()), "oldest": (Family.created_at, Family.id),
             "name": (func.lower(Family.name), Family.id), "members": (members_col.desc(), Family.id)}[sort]
    rows, total = paginate(db, stmt.order_by(*order), page, size)
    return Page[FamilyRow](items=family_rows(rows), total=total, page=page, size=size)


def get_family(db: Session, fid: int) -> Family:
    f = db.get(Family, fid)
    if not f:
        raise HTTPException(404, "Family not found")
    return f


def family_detail(db: Session, staff: Staff, f: Family) -> FamilyDetail:
    show_email = staff.can("users.view")
    members = db.exec(select(User).where(User.family_id == f.id).order_by(User.created_at)).all()
    rows = [MemberRow(user_id=u.id, name=u.name, email=u.email if show_email else None, role=u.role, status=user_status(u),
                      joined=iso(u.created_at), last_login=iso(u.last_active)) for u in members]

    def n(model, *where) -> int:
        return count(db, model, model.family_id == f.id, *where)

    counts = {
        "members": sum(1 for r in rows if r.status == "active"),
        "people": n(Person, Person.deleted_at == None),  # noqa: E711
        "memories": n(Memory, Memory.deleted_at == None),  # noqa: E711
        "stories": n(Story, Story.deleted_at == None),  # noqa: E711
        "records": n(LegacyRecord, LegacyRecord.deleted_at == None),  # noqa: E711
        "albums": n(Album),
        "events": n(Event, Event.cancelled_at == None),  # noqa: E711
        "conversations": n(Thread),
        "join_requests": n(JoinRequest, JoinRequest.status == "pending"),
        "open_invitations": n(Invite, Invite.accepted_at == None, Invite.cancelled_at == None),  # noqa: E711
    }
    activity = recent_events(db, AuditEvent.resource_type == "family", AuditEvent.resource_id == str(f.id), limit=50)
    return FamilyDetail(id=f.id, name=f.name, created_at=iso(f.created_at), status="suspended" if f.suspended_at else "active",
                        suspension=suspension_of(db, f.suspended_at, f.suspended_by, f.suspension_reason), counts=counts,
                        admins=[r for r in rows if r.role == "Admin" and r.status != "closed"], members=rows, activity=activity)


@router.get("/families/{fid}", response_model=FamilyDetail)
def read_family(fid: int, staff: Staff = Depends(require_platform("families.view")), db: Session = Depends(get_session)):
    """A family group: its administrators and members (emails only with users.view), how much it holds, and its
    history in the audit log. Never its memories, stories, records, messages or join code."""
    return family_detail(db, staff, get_family(db, fid))


def manageable_family(db: Session, fid: int) -> Family:
    f = get_family(db, fid)
    admins = db.exec(select(PlatformAdmin.user_id).join(User, User.id == PlatformAdmin.user_id)
                     .where(User.family_id == f.id, PlatformAdmin.status != "revoked")).all()
    if admins:
        raise HTTPException(403, "A System Administrator belongs to this family. Revoke their administrator access first.")
    return f


@router.post("/families/{fid}/suspend", response_model=FamilyDetail)
def suspend_family(fid: int, body: ReasonIn, staff: Staff = Depends(require_platform("families.view", "families.manage")),
                   db: Session = Depends(get_session)):
    """Nobody in the family can sign in until it is reactivated; everyone is signed out at once. Nothing is deleted,
    and its members, roles and content stay exactly as they are."""
    f = manageable_family(db, fid)
    if f.suspended_at:
        raise HTTPException(422, "This family is already suspended")
    f.suspended_at, f.suspended_by, f.suspension_reason = now(), staff.user.id, body.reason.strip()
    db.add(f)
    staff_audit(db, staff, "family.suspend", "family", f.id, {"reason": f.suspension_reason, "name": f.name})
    db.commit()
    db.refresh(f)
    return family_detail(db, staff, f)


@router.post("/families/{fid}/reactivate", response_model=FamilyDetail)
def reactivate_family(fid: int, staff: Staff = Depends(require_platform("families.view", "families.manage")),
                      db: Session = Depends(get_session)):
    f = get_family(db, fid)
    if not f.suspended_at:
        raise HTTPException(422, "This family isn't suspended")
    f.suspended_at = f.suspended_by = f.suspension_reason = None
    db.add(f)
    staff_audit(db, staff, "family.reactivate", "family", f.id, {"name": f.name})
    db.commit()
    db.refresh(f)
    return family_detail(db, staff, f)


# ---------- audit log ----------

def event_query(q: str | None, category: str | None, action: str | None, actor: int | None, resource_type: str | None,
                resource_id: str | None, result: str | None, date_from: date | None, date_to: date | None):
    stmt = select(AuditEvent)
    if q and q.strip():
        like = f"%{q.strip().lower()}%"
        stmt = stmt.where(or_(func.lower(AuditEvent.action).like(like), func.lower(AuditEvent.actor_name).like(like),
                              func.lower(AuditEvent.resource_id).like(like), func.lower(AuditEvent.ip).like(like)))
    if category:
        stmt = stmt.where(AuditEvent.category == category)
    if action:
        stmt = stmt.where(or_(AuditEvent.action == action, AuditEvent.action.like(f"{action}.%")))
    if actor is not None:
        stmt = stmt.where(AuditEvent.actor_user_id == actor)
    if resource_type:
        stmt = stmt.where(AuditEvent.resource_type == resource_type)
    if resource_id:
        stmt = stmt.where(AuditEvent.resource_id == resource_id)
    if result:
        stmt = stmt.where(AuditEvent.result == result)
    if date_from:
        stmt = stmt.where(AuditEvent.at >= day_start(date_from))
    if date_to:
        stmt = stmt.where(AuditEvent.at < day_start(date_to + timedelta(days=1)))
    return stmt.order_by(AuditEvent.at.desc(), AuditEvent.id.desc())


CATEGORY = Query(None, pattern="^(admin|security|auth)$")
RESULT = Query(None, pattern="^(success|failure|denied)$")


@router.get("/audit-logs", response_model=Page[EventOut])
def list_audit(q: str | None = Query(None, max_length=120), category: str | None = CATEGORY,
               action: str | None = Query(None, max_length=60), actor: int | None = None,
               resource_type: str | None = Query(None, max_length=30), resource_id: str | None = Query(None, max_length=60),
               result: str | None = RESULT, date_from: date | None = None, date_to: date | None = None,
               page: int = PAGE, size: int = SIZE, _: Staff = Depends(require_platform("audit.view")),
               db: Session = Depends(get_session)):
    """Newest first. `action` matches exactly or as a prefix ("user" finds user.suspend, user.reactivate…)."""
    rows, total = paginate(db, event_query(q, category, action, actor, resource_type, resource_id, result, date_from, date_to), page, size)
    return Page[EventOut](items=[event_out(e) for e in rows], total=total, page=page, size=size)


@router.get("/audit-logs/actions", response_model=list[str])
def audit_actions(_: Staff = Depends(require_platform("audit.view")), db: Session = Depends(get_session)):
    """Every action recorded so far, for the filter."""
    return sorted(db.exec(select(AuditEvent.action).distinct()).all())


@router.get("/audit-logs/{eid}", response_model=EventOut)
def read_audit(eid: str, _: Staff = Depends(require_platform("audit.view")), db: Session = Depends(get_session)):
    e = db.get(AuditEvent, eid)
    if not e:
        raise HTTPException(404, "Audit entry not found")
    return event_out(e)


# ---------- security ----------

class Suspicious(BaseModel):
    kind: str  # account | address | unknown_email
    key: str  # account id, IP address, or the fingerprint of an address with no account
    label: str
    failures: int
    last_at: str


class SecurityOut(BaseModel):
    hours: int
    threshold: int  # failures at or above this are listed as suspicious (setting failed_login_alert)
    logins: int
    failed_logins: int
    admin_logins: int
    admin_failed_logins: int
    access_denied: int  # requests to system administration without the right
    suspicious: list[Suspicious]
    recent_sign_ins: list[EventOut]  # successful sign-ins whose token may still be valid
    suspensions: list[EventOut]  # account and family suspensions and reactivations
    admin_activity: list[EventOut]


@router.get("/security/summary", response_model=SecurityOut)
def security_summary(hours: int = Query(24, ge=1, le=24 * 30), _: Staff = Depends(require_platform("security.view")),
                     db: Session = Depends(get_session)):
    """Sign-in monitoring for the last `hours`. Sign-in tokens are stateless, so there is no list of open sessions:
    recent_sign_ins shows the sign-ins whose token hasn't expired yet (ACCESS_TOKEN_MINUTES)."""
    since = now() - timedelta(hours=hours)
    threshold = get_settings(db)["failed_login_alert"]
    window = AuditEvent.at >= since

    def n(*where) -> int:
        return count(db, AuditEvent, window, *where)

    failures = db.exec(select(AuditEvent).where(window, AuditEvent.action == "auth.login_failed")).all()
    groups: dict[tuple[str, str], list[AuditEvent]] = {}
    for e in failures:
        if e.actor_user_id:
            groups.setdefault(("account", str(e.actor_user_id)), []).append(e)
        elif (fp := (e.details or {}).get("email_fingerprint")):
            groups.setdefault(("unknown_email", fp), []).append(e)
        if e.ip:
            groups.setdefault(("address", e.ip), []).append(e)
    flagged = [(k, v) for k, v in groups.items() if len(v) >= threshold]
    users = {u.id: u for u in db.exec(select(User).where(User.id.in_([int(k[1]) for k, _ in flagged if k[0] == "account"]))).all()} \
        if any(k[0] == "account" for k, _ in flagged) else {}

    def label(kind: str, key: str) -> str:
        if kind == "account":
            u = users.get(int(key))
            return f"{u.name} <{u.email}>" if u else f"Account {key}"
        return key if kind == "address" else "An address with no account"

    suspicious = sorted((Suspicious(kind=k, key=key, label=label(k, key), failures=len(v), last_at=iso(max(e.at for e in v)))
                         for (k, key), v in flagged), key=lambda s: -s.failures)
    token_life = now() - timedelta(minutes=settings.access_token_minutes)
    return SecurityOut(
        hours=hours, threshold=threshold,
        logins=n(AuditEvent.action == "auth.login"),
        failed_logins=len(failures),
        admin_logins=n(AuditEvent.action == "auth.login", AuditEvent.actor_role.in_(("owner", "administrator"))),
        admin_failed_logins=n(AuditEvent.action == "auth.login_failed", AuditEvent.actor_role.in_(("owner", "administrator"))),
        access_denied=n(AuditEvent.action.in_(("sysadmin.access_denied", "sysadmin.permission_denied"))),
        suspicious=suspicious[:50],
        recent_sign_ins=recent_events(db, AuditEvent.action == "auth.login", AuditEvent.at >= token_life, limit=25),
        suspensions=recent_events(db, AuditEvent.action.in_(("user.suspend", "user.reactivate", "user.deactivate",
                                                             "family.suspend", "family.reactivate")), limit=25),
        admin_activity=recent_events(db, AuditEvent.category == "admin", limit=25),
    )


@router.get("/security/events", response_model=Page[EventOut])
def security_events(category: str | None = Query(None, pattern="^(security|auth)$"), action: str | None = Query(None, max_length=60),
                    result: str | None = RESULT, date_from: date | None = None, date_to: date | None = None,
                    page: int = PAGE, size: int = SIZE, _: Staff = Depends(require_platform("security.view")),
                    db: Session = Depends(get_session)):
    """Sign-ins, refused sign-ins, refused access to system administration and invitation attempts. Administrative
    changes are in the audit log (audit.view)."""
    stmt = event_query(None, category, action, None, None, None, result, date_from, date_to)
    if not category:
        stmt = stmt.where(AuditEvent.category.in_(("security", "auth")))
    rows, total = paginate(db, stmt, page, size)
    return Page[EventOut](items=[event_out(e) for e in rows], total=total, page=page, size=size)


# ---------- health ----------

class Check(BaseModel):
    name: str
    status: str  # ok | warning | error | not_checked
    detail: str
    latency_ms: float | None = None


class HealthOut(BaseModel):
    status: str  # ok | degraded | error: the worst of the checks
    checked_at: str
    version: str
    environment: str
    started_at: str
    uptime_seconds: int
    last_successful_check: str | None
    errors_since_start: int
    last_error_at: str | None
    last_error_path: str | None
    checks: list[Check]


@router.get("/health", response_model=HealthOut)
def health(_: Staff = Depends(require_platform("health.view")), db: Session = Depends(get_session)):
    """Each part checked now, not assumed: the database answers (and how fast), its schema is at the code's
    migration, email can be sent, and uploads have somewhere to go. Never shows addresses, keys or passwords."""
    from app.main import app as fastapi_app

    checks = []
    ok, ms = check_database()
    checks.append(Check(name="database", status="ok" if ok else "error", latency_ms=ms,
                        detail="Answered a test query" if ok else "Did not answer a test query"))
    if SQLITE:
        checks.append(Check(name="migrations", status="not_checked", detail="SQLite (development): built from the models"))
    elif ok:
        try:
            current, head = migration_status()
            checks.append(Check(name="migrations", status="ok" if current == head else "error",
                                detail=f"At {current}" if current == head else f"At {current or 'none'}, code expects {head}"))
        except Exception:
            checks.append(Check(name="migrations", status="error", detail="Could not read the migration state"))
    else:
        checks.append(Check(name="migrations", status="not_checked", detail="Database unavailable"))
    state = mail.delivery_state()
    email_status = "warning" if state == "production-not-configured" else "warning" if mail.outage.active() else "ok"
    checks.append(Check(name="email", status=email_status,
                        detail="Sending failed recently; retrying" if mail.outage.active() else state.replace("-", " ")))
    backend = settings.storage.strip().lower()
    if backend == "local":
        path = settings.upload_dir
        writable = os.access(path, os.W_OK) if os.path.isdir(path) else os.access(os.path.dirname(os.path.abspath(path)) or ".", os.W_OK)
        checks.append(Check(name="storage", status="ok" if writable else "error",
                            detail="Local disk, writable" if writable else "Local disk, not writable"))
    else:
        checks.append(Check(name="storage", status="not_checked", detail=f"{backend}: configured; not contacted by this check"))
    worst = "error" if any(c.status == "error" for c in checks) else "degraded" if any(c.status == "warning" for c in checks) else "ok"
    t = now()
    return HealthOut(status=worst, checked_at=iso(t), version=fastapi_app.version, environment="production" if settings.production else "development",
                     started_at=iso(monitor.started_at), uptime_seconds=int((t - monitor.started_at).total_seconds()),
                     last_successful_check=iso(monitor.last_ok), errors_since_start=monitor.errors,
                     last_error_at=iso(monitor.last_error_at), last_error_path=monitor.last_error_path, checks=checks)
