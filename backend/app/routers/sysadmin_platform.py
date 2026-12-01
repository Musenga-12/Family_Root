"""Platform settings and announcements: managed by System Administrators, read by everyone.

Only settings that are safe to change from a web page live here (app/platform.py: DEFAULT_SETTINGS). Secrets and
infrastructure (database, keys, email provider, storage) stay in the deployment's environment variables.
"""
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlmodel import Session, or_, select

from app.auth import get_current_user
from app.db import get_session
from app.models import Announcement, SystemSetting, User, iso, now
from app.platform import LANGUAGES, Staff, get_settings, require_platform, save_settings, staff_audit

router = APIRouter(tags=["system administration"])
MANAGE_SETTINGS = require_platform("settings.manage")
MANAGE_NEWS = require_platform("announcements.manage")


# ---------- settings ----------

class SettingsOut(BaseModel):
    platform_name: str
    registration: Literal["open", "invitation_only", "closed"]
    maintenance_enabled: bool
    maintenance_message: str
    languages: list[str]
    default_language: str
    admin_invite_days: int
    failed_login_alert: int
    updated: dict[str, dict]  # key -> {"at": …, "by": name}, for settings changed from their default


class SettingsIn(BaseModel):
    """Send only what changes."""
    platform_name: str | None = Field(None, min_length=1, max_length=60)
    registration: Literal["open", "invitation_only", "closed"] | None = None
    maintenance_enabled: bool | None = None
    maintenance_message: str | None = Field(None, min_length=1, max_length=300)
    languages: list[Literal["en", "fr", "rw", "sw"]] | None = Field(None, min_length=1)
    default_language: Literal["en", "fr", "rw", "sw"] | None = None
    admin_invite_days: int | None = Field(None, ge=1, le=30)
    failed_login_alert: int | None = Field(None, ge=2, le=100)

    @field_validator("platform_name", "maintenance_message")
    @classmethod
    def strip(cls, v: str | None) -> str | None:
        if v is not None and not v.strip():
            raise ValueError("can't be empty")
        return v.strip() if v is not None else v

    @field_validator("languages")
    @classmethod
    def ordered(cls, v: list[str] | None) -> list[str] | None:
        return [lang for lang in LANGUAGES if lang in v] if v is not None else v

    model_config = {"json_schema_extra": {"examples": [{"maintenance_enabled": True,
                                                        "maintenance_message": "Back at 14:00 UTC."}]}}


def settings_out(db: Session) -> SettingsOut:
    rows = db.exec(select(SystemSetting)).all()
    by = {u.id: u.name for u in db.exec(select(User).where(User.id.in_({r.updated_by for r in rows if r.updated_by}))).all()} if rows else {}
    return SettingsOut(**get_settings(db), updated={r.key: {"at": iso(r.updated_at), "by": by.get(r.updated_by)} for r in rows})


@router.get("/system-admin/settings", response_model=SettingsOut)
def read_settings(_: Staff = Depends(MANAGE_SETTINGS), db: Session = Depends(get_session)):
    return settings_out(db)


@router.patch("/system-admin/settings", response_model=SettingsOut)
def change_settings(body: SettingsIn, staff: Staff = Depends(MANAGE_SETTINGS), db: Session = Depends(get_session)):
    """Every change is written to the audit log with its old and new value. Maintenance mode never locks out System
    Administrators: they keep full access, and signing in keeps working for everyone."""
    changes = body.model_dump(exclude_none=True)
    merged = {**get_settings(db), **changes}
    if merged["default_language"] not in merged["languages"]:
        raise HTTPException(422, "The default language has to be one of the available languages")
    if "en" not in merged["languages"]:
        raise HTTPException(422, "English stays available: it is the language every screen falls back to")
    changed = save_settings(db, changes, staff.user)
    if changed:
        staff_audit(db, staff, "settings.update", "setting", ",".join(sorted(changed)), {"changes": changed})
        if "maintenance_enabled" in changed:  # also a security event: it changes who can use the platform
            staff_audit(db, staff, "maintenance.on" if merged["maintenance_enabled"] else "maintenance.off", "setting",
                        "maintenance_enabled", {})
    db.commit()
    return settings_out(db)


class PlatformStatus(BaseModel):
    platform_name: str
    registration: str
    maintenance: dict  # {"enabled": bool, "message": str | None}
    languages: list[str]
    default_language: str


@router.get("/platform/status", response_model=PlatformStatus)
def platform_status(db: Session = Depends(get_session)):
    """Public: what the web app needs before anyone signs in (name, whether accounts can be created, maintenance,
    languages). Nothing else about the platform."""
    s = get_settings(db)
    return PlatformStatus(platform_name=s["platform_name"], registration=s["registration"],
                          maintenance={"enabled": s["maintenance_enabled"],
                                       "message": s["maintenance_message"] if s["maintenance_enabled"] else None},
                          languages=s["languages"], default_language=s["default_language"])


# ---------- announcements ----------

class AnnouncementIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=2000)
    kind: Literal["general", "maintenance", "feature", "security"] = "general"
    starts_at: datetime | None = None  # shown from then (scheduled); empty: as soon as it is published
    ends_at: datetime | None = None  # hidden after

    @field_validator("title", "body")
    @classmethod
    def not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("can't be empty")
        return v.strip()

    @model_validator(mode="after")
    def window(self):
        if self.starts_at and self.ends_at and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be after starts_at")
        return self

    model_config = {"json_schema_extra": {"examples": [{
        "title": "Planned maintenance", "body": "FamilyRoots will be unavailable on Saturday from 08:00 to 09:00 UTC.",
        "kind": "maintenance", "starts_at": None, "ends_at": None}]}}


class AnnouncementPatch(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=120)
    body: str | None = Field(None, min_length=1, max_length=2000)
    kind: Literal["general", "maintenance", "feature", "security"] | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    clear_schedule: bool = False  # remove starts_at and ends_at


class AnnouncementOut(BaseModel):
    id: str
    title: str
    body: str
    kind: str
    status: str  # draft | scheduled | live | ended | archived
    starts_at: str | None
    ends_at: str | None
    created_by: str | None
    created_at: str
    updated_at: str
    published_at: str | None
    archived_at: str | None


class PublicAnnouncement(BaseModel):
    id: str
    title: str
    body: str
    kind: str
    published_at: str | None


def aware(dt: datetime | None) -> datetime | None:
    from datetime import timezone

    return dt.replace(tzinfo=timezone.utc) if dt and dt.tzinfo is None else dt


def display_status(a: Announcement) -> str:
    if a.status in ("draft", "archived"):
        return a.status
    t = now()
    if a.starts_at and aware(a.starts_at) > t:
        return "scheduled"
    if a.ends_at and aware(a.ends_at) <= t:
        return "ended"
    return "live"


def announcement_out(a: Announcement, users: dict[int, str]) -> AnnouncementOut:
    return AnnouncementOut(id=a.id, title=a.title, body=a.body, kind=a.kind, status=display_status(a), starts_at=iso(a.starts_at),
                           ends_at=iso(a.ends_at), created_by=users.get(a.created_by), created_at=iso(a.created_at),
                           updated_at=iso(a.updated_at), published_at=iso(a.published_at), archived_at=iso(a.archived_at))


def get_announcement(db: Session, aid: str) -> Announcement:
    a = db.get(Announcement, aid)
    if not a:
        raise HTTPException(404, "Announcement not found")
    return a


def save_announcement(db: Session, staff: Staff, a: Announcement, action: str, details: dict | None = None) -> AnnouncementOut:
    a.updated_by, a.updated_at = staff.user.id, now()
    db.add(a)
    staff_audit(db, staff, action, "announcement", a.id, {"title": a.title, **(details or {})})
    db.commit()
    db.refresh(a)
    creator = db.get(User, a.created_by)
    return announcement_out(a, {a.created_by: creator.name} if creator else {})


@router.get("/system-admin/announcements", response_model=list[AnnouncementOut])
def list_announcements(status: str | None = Query(None, pattern="^(draft|scheduled|live|ended|archived)$"),
                       _: Staff = Depends(MANAGE_NEWS), db: Session = Depends(get_session)):
    rows = db.exec(select(Announcement).order_by(Announcement.updated_at.desc()).limit(500)).all()
    users = {u.id: u.name for u in db.exec(select(User).where(User.id.in_({a.created_by for a in rows}))).all()} if rows else {}
    out = [announcement_out(a, users) for a in rows]
    return [a for a in out if a.status == status] if status else out


@router.post("/system-admin/announcements", response_model=AnnouncementOut, status_code=201)
def create_announcement(body: AnnouncementIn, staff: Staff = Depends(MANAGE_NEWS), db: Session = Depends(get_session)):
    """Starts as a draft: nobody sees it until it is published."""
    a = Announcement(title=body.title, body=body.body, kind=body.kind, starts_at=body.starts_at, ends_at=body.ends_at,
                     created_by=staff.user.id)
    return save_announcement(db, staff, a, "announcement.create", {"kind": a.kind})


@router.patch("/system-admin/announcements/{aid}", response_model=AnnouncementOut)
def update_announcement(aid: str, body: AnnouncementPatch, staff: Staff = Depends(MANAGE_NEWS), db: Session = Depends(get_session)):
    a = get_announcement(db, aid)
    if a.status == "archived":
        raise HTTPException(422, "An archived announcement can't be changed")
    changes = body.model_dump(exclude_none=True, exclude={"clear_schedule"})
    for field in ("title", "body"):
        if field in changes:
            if not changes[field].strip():
                raise HTTPException(422, f"{field} can't be empty")
            changes[field] = changes[field].strip()
    for k, v in changes.items():
        setattr(a, k, v)
    for k in ("starts_at", "ends_at"):  # sent as null: that end of the schedule is removed
        if k in body.model_fields_set and getattr(body, k) is None:
            setattr(a, k, None)
            changes[k] = None
    if body.clear_schedule:
        a.starts_at = a.ends_at = None
    if a.starts_at and a.ends_at and aware(a.ends_at) <= aware(a.starts_at):
        raise HTTPException(422, "ends_at must be after starts_at")
    return save_announcement(db, staff, a, "announcement.update", {"fields": sorted(changes) + (["schedule"] if body.clear_schedule else [])})


@router.post("/system-admin/announcements/{aid}/publish", response_model=AnnouncementOut)
def publish_announcement(aid: str, staff: Staff = Depends(MANAGE_NEWS), db: Session = Depends(get_session)):
    """Shown to everyone from its start time (at once when it has none) until its end time."""
    a = get_announcement(db, aid)
    if a.status != "draft":
        raise HTTPException(422, f"Only a draft can be published; this one is {display_status(a)}")
    a.status, a.published_at = "published", now()
    return save_announcement(db, staff, a, "announcement.publish", {"status": display_status(a)})


@router.post("/system-admin/announcements/{aid}/archive", response_model=AnnouncementOut)
def archive_announcement(aid: str, staff: Staff = Depends(MANAGE_NEWS), db: Session = Depends(get_session)):
    """Stops showing it. Kept, for the record."""
    a = get_announcement(db, aid)
    if a.status == "archived":
        raise HTTPException(422, "This announcement is already archived")
    a.status, a.archived_at = "archived", now()
    return save_announcement(db, staff, a, "announcement.archive")


@router.get("/announcements", response_model=list[PublicAnnouncement])
def live_announcements(_: User = Depends(get_current_user), db: Session = Depends(get_session)):
    """Platform announcements shown now, newest first: for every signed-in member, in every family. These come from
    the FamilyRoots administrators, unlike notifications (the bell), which come from one's own family."""
    t = now()
    rows = db.exec(select(Announcement).where(Announcement.status == "published",
                                              or_(Announcement.starts_at == None, Announcement.starts_at <= t),  # noqa: E711
                                              or_(Announcement.ends_at == None, Announcement.ends_at > t))  # noqa: E711
                   .order_by(Announcement.published_at.desc()).limit(10)).all()
    return [PublicAnnouncement(id=a.id, title=a.title, body=a.body, kind=a.kind, published_at=iso(a.published_at)) for a in rows]

