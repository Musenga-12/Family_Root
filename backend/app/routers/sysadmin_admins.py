"""System Administrators: who they are, their permissions, and invitations to become one.

Rules the server enforces, whatever the web app shows:
- Nobody changes their own administrator access, and nobody changes the original owner here (scripts/provision_owner.py
  is the only way to set or hand over ownership).
- An administrator can only give permissions they hold themselves; only the owner gives `admins.manage`, and only
  the owner changes an administrator who has it.
- An invitation is for one email address, works once and expires. It is accepted only by a signed-in account with
  that address, confirmed. Nothing else (registering with the address, for example) makes anyone an administrator.
"""
import hashlib
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import update
from sqlmodel import Session, select

from app import mail, mail_templates
from app.auth import get_current_user
from app.config import settings
from app.db import get_session
from app.models import AdminInvitation, Family, PlatformAdmin, User, iso, now
from app.platform import (OWNER_ONLY_GRANTS, PERMISSIONS, Staff, active_admin, audit, check_permissions, get_settings,
                          permissions_of, platform_role, require_platform, staff_audit)
from app.ratelimit import client_ip, limit

router = APIRouter(tags=["system administration"])
MANAGE = require_platform("admins.manage")


# ---------- schemas ----------

class PermissionOut(BaseModel):
    key: str
    description: str
    owner_only: bool  # only the owner can give it


class AdminOut(BaseModel):
    user_id: int
    name: str
    email: str
    family_name: str | None
    is_owner: bool
    status: str  # active | suspended | revoked
    permissions: list[str]
    appointed_by: str | None
    appointed_at: str | None
    suspended_at: str | None
    revoked_at: str | None
    last_login: str | None
    is_you: bool


class PermissionsIn(BaseModel):
    permissions: list[str] = Field(max_length=len(PERMISSIONS))

    model_config = {"json_schema_extra": {"examples": [{"permissions": ["dashboard.view", "users.view"]}]}}


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=500)

    model_config = {"json_schema_extra": {"examples": [{"reason": "Left the support team"}]}}


class InvitationIn(BaseModel):
    email: EmailStr
    permissions: list[str] = Field(min_length=1, max_length=len(PERMISSIONS))

    model_config = {"json_schema_extra": {"examples": [{"email": "helper@example.org", "permissions": ["dashboard.view", "users.view"]}]}}


class InvitationOut(BaseModel):
    id: str
    email: str
    permissions: list[str]
    invited_by: str | None
    created_at: str
    expires_at: str
    status: str  # pending | accepted | expired | revoked
    accepted_at: str | None
    revoked_at: str | None
    link: str | None = None  # only in the answer to creating it: the token isn't stored, so it can't be shown again
    emailed: bool | None = None  # creating only: true when the email was handed to the email provider


class InvitationInfo(BaseModel):
    """What the invited person sees before accepting."""
    email: str
    invited_by: str | None
    expires_at: str
    permissions: list[str]
    status: str


class AcceptIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


# ---------- helpers ----------

def names(db: Session, ids) -> dict[int, User]:
    ids = {i for i in ids if i}
    return {u.id: u for u in db.exec(select(User).where(User.id.in_(ids))).all()} if ids else {}


def admin_rows(db: Session, staff: Staff, admins: list[PlatformAdmin]) -> list[AdminOut]:
    """Accounts, families and appointers for all of them in three queries."""
    users = names(db, [a.user_id for a in admins] + [a.appointed_by for a in admins])
    families = {f.id: f.name for f in db.exec(select(Family).where(Family.id.in_({u.family_id for u in users.values()}))).all()} if users else {}
    out = []
    for a in admins:
        u = users[a.user_id]
        by = users.get(a.appointed_by)
        out.append(AdminOut(user_id=a.user_id, name=u.name, email=u.email, family_name=families.get(u.family_id),
                            is_owner=a.is_owner, status=a.status, permissions=permissions_of(a),
                            appointed_by=by.name if by else None, appointed_at=iso(a.appointed_at),
                            suspended_at=iso(a.suspended_at), revoked_at=iso(a.revoked_at), last_login=iso(u.last_active),
                            is_you=a.user_id == staff.user.id))
    return out


def changeable(db: Session, staff: Staff, uid: int) -> PlatformAdmin:
    """The administrator `uid`, if the caller may change them at all."""
    target = db.get(PlatformAdmin, uid)
    if not target:
        raise HTTPException(404, "Administrator not found")
    if target.is_owner:
        raise HTTPException(403, "The platform owner can't be changed here")
    if target.user_id == staff.user.id:
        raise HTTPException(403, "You can't change your own administrator access")
    if not staff.is_owner and "admins.manage" in (target.permissions or []):
        raise HTTPException(403, "Only the owner can change an administrator who manages administrators")
    return target


def grantable(staff: Staff, perms: list[str]) -> list[str]:
    """`perms`, if the caller may give every one of them."""
    perms = check_permissions(perms)
    if not staff.is_owner:
        if (owner_only := sorted(set(perms) & OWNER_ONLY_GRANTS)):
            raise HTTPException(403, f"Only the owner can give: {', '.join(owner_only)}")
        if (beyond := sorted(set(perms) - staff.permissions)):
            raise HTTPException(403, f"You can't give permissions you don't have: {', '.join(beyond)}")
    return perms


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def invitation_status(inv: AdminInvitation) -> str:
    if inv.accepted_at:
        return "accepted"
    if inv.revoked_at:
        return "revoked"
    return "expired" if inv.expires_at < now() else "pending"


def open_invitation(db: Session, token: str) -> AdminInvitation | None:
    """The invitation this token belongs to, if it can still be accepted."""
    inv = db.exec(select(AdminInvitation).where(AdminInvitation.token_hash == token_hash(token))).first() if token else None
    return inv if inv and invitation_status(inv) == "pending" else None


def invitation_link(token: str) -> str:
    return f"{settings.frontend_origin}/#/system-admin/accept?token={token}"  # hash routing; never sent to a server


def invitation_out(inv: AdminInvitation, users: dict[int, User]) -> InvitationOut:
    by = users.get(inv.invited_by)
    return InvitationOut(id=inv.id, email=inv.email, permissions=inv.permissions or [], invited_by=by.name if by else None,
                         created_at=iso(inv.created_at), expires_at=iso(inv.expires_at), status=invitation_status(inv),
                         accepted_at=iso(inv.accepted_at), revoked_at=iso(inv.revoked_at))


# ---------- permissions and administrators ----------

@router.get("/system-admin/permissions", response_model=list[PermissionOut])
def list_permissions(_: Staff = Depends(require_platform())):
    """Every permission an administrator can be given, and what it allows."""
    return [PermissionOut(key=k, description=d, owner_only=k in OWNER_ONLY_GRANTS) for k, d in PERMISSIONS.items()]


@router.get("/system-admin/administrators", response_model=list[AdminOut])
def list_admins(include_revoked: bool = False, staff: Staff = Depends(MANAGE), db: Session = Depends(get_session)):
    """The owner first, then administrators by appointment date. Revoked ones only with include_revoked."""
    stmt = select(PlatformAdmin)
    if not include_revoked:
        stmt = stmt.where(PlatformAdmin.status != "revoked")
    admins = db.exec(stmt.order_by(PlatformAdmin.is_owner.desc(), PlatformAdmin.appointed_at)).all()
    return admin_rows(db, staff, list(admins))


def save_admin(db: Session, staff: Staff, a: PlatformAdmin, action: str, details: dict) -> AdminOut:
    a.updated_at = now()
    db.add(a)
    staff_audit(db, staff, action, "administrator", a.user_id, details)
    db.commit()
    db.refresh(a)
    return admin_rows(db, staff, [a])[0]


@router.patch("/system-admin/administrators/{uid}", response_model=AdminOut)
def change_permissions(uid: int, body: PermissionsIn, staff: Staff = Depends(MANAGE), db: Session = Depends(get_session)):
    a = changeable(db, staff, uid)
    if a.status == "revoked":
        raise HTTPException(422, "This administrator's access was revoked. Invite them again instead.")
    perms = grantable(staff, body.permissions)
    before = sorted(a.permissions or [])
    # A delegated administrator may only add or remove permissions they hold themselves; the rest stay as they were.
    if not staff.is_owner:
        perms = sorted((set(before) - staff.permissions) | set(perms))
    a.permissions = perms
    return save_admin(db, staff, a, "admin.permissions", {"before": before, "after": perms})


@router.post("/system-admin/administrators/{uid}/suspend", response_model=AdminOut)
def suspend_admin(uid: int, body: ReasonIn, staff: Staff = Depends(MANAGE), db: Session = Depends(get_session)):
    """Pause someone's administrator access (their ordinary account keeps working). Undo with /reactivate."""
    a = changeable(db, staff, uid)
    if a.status != "active":
        raise HTTPException(422, f"This administrator is already {a.status}")
    a.status, a.suspended_at = "suspended", now()
    return save_admin(db, staff, a, "admin.suspend", {"reason": body.reason.strip()})


@router.post("/system-admin/administrators/{uid}/reactivate", response_model=AdminOut)
def reactivate_admin(uid: int, staff: Staff = Depends(MANAGE), db: Session = Depends(get_session)):
    a = changeable(db, staff, uid)
    if a.status != "suspended":
        raise HTTPException(422, "Only a suspended administrator can be reactivated; a revoked one needs a new invitation")
    a.status, a.suspended_at = "active", None
    return save_admin(db, staff, a, "admin.reactivate", {})


@router.post("/system-admin/administrators/{uid}/revoke", response_model=AdminOut)
def revoke_admin(uid: int, body: ReasonIn, staff: Staff = Depends(MANAGE), db: Session = Depends(get_session)):
    """Take away administrator access for good (they keep their ordinary account). Takes effect on their next request.
    The record stays, for the history; giving access again needs a new invitation."""
    a = changeable(db, staff, uid)
    if a.status == "revoked":
        raise HTTPException(422, "This administrator's access was already revoked")
    before = sorted(a.permissions or [])
    a.status, a.revoked_at, a.suspended_at, a.permissions = "revoked", now(), None, []
    return save_admin(db, staff, a, "admin.revoke", {"reason": body.reason.strip(), "permissions": before})


# ---------- invitations ----------

@router.get("/system-admin/invitations", response_model=list[InvitationOut])
def list_invitations(status: str | None = Query(None, pattern="^(pending|accepted|expired|revoked)$"),
                     _: Staff = Depends(MANAGE), db: Session = Depends(get_session)):
    rows = db.exec(select(AdminInvitation).order_by(AdminInvitation.created_at.desc()).limit(500)).all()
    users = names(db, [i.invited_by for i in rows])
    out = [invitation_out(i, users) for i in rows]
    return [i for i in out if i.status == status] if status else out


@router.post("/system-admin/invitations", response_model=InvitationOut, status_code=201)
def create_invitation(body: InvitationIn, staff: Staff = Depends(MANAGE), db: Session = Depends(get_session)):
    """Invite someone by email. The answer holds the link once (only a hash of its token is kept); it is also emailed
    when this server can send email."""
    email = body.email.lower()
    perms = grantable(staff, body.permissions)
    existing = db.exec(select(User).where(User.email == email)).first()
    if existing and (a := db.get(PlatformAdmin, existing.id)) and a.status != "revoked":
        raise HTTPException(409, "This person is already a System Administrator")
    if any(invitation_status(i) == "pending" for i in db.exec(select(AdminInvitation).where(AdminInvitation.email == email)).all()):
        raise HTTPException(409, "This email address already has an open invitation. Revoke it first to send a new one.")
    days = get_settings(db)["admin_invite_days"]
    token = secrets.token_urlsafe(32)
    inv = AdminInvitation(email=email, token_hash=token_hash(token), permissions=perms, invited_by=staff.user.id,
                          expires_at=now() + timedelta(days=days))
    db.add(inv)
    staff_audit(db, staff, "admin.invite", "invitation", inv.id, {"email": email, "permissions": perms, "days": days})
    db.commit()
    db.refresh(inv)
    link = invitation_link(token)
    emailed = mail.can_email() and mail.send_quietly(mail_templates.admin_invitation(email, staff.user.name, link, days))
    return invitation_out(inv, {staff.user.id: staff.user}).model_copy(update={"link": link, "emailed": emailed})


@router.post("/system-admin/invitations/{iid}/revoke", response_model=InvitationOut)
def revoke_invitation(iid: str, staff: Staff = Depends(MANAGE), db: Session = Depends(get_session)):
    """The link stops working at once."""
    inv = db.get(AdminInvitation, iid)
    if not inv:
        raise HTTPException(404, "Invitation not found")
    if invitation_status(inv) != "pending":
        raise HTTPException(422, f"This invitation is already {invitation_status(inv)}")
    inv.revoked_at, inv.revoked_by = now(), staff.user.id
    db.add(inv)
    staff_audit(db, staff, "admin.invite.revoke", "invitation", inv.id, {"email": inv.email})
    db.commit()
    db.refresh(inv)
    return invitation_out(inv, names(db, [inv.invited_by]))


@router.get("/admin-invitations/lookup", response_model=InvitationInfo,
            dependencies=[Depends(limit("admin-invite-lookup", 20, 15 * 60))])
def lookup_invitation(token: str = Query(..., min_length=10, max_length=200), db: Session = Depends(get_session)):
    """Public, for whoever holds the link: who it is for and whether it can still be accepted."""
    inv = db.exec(select(AdminInvitation).where(AdminInvitation.token_hash == token_hash(token))).first()
    if not inv:
        raise HTTPException(404, "This invitation link isn't valid")
    by = db.get(User, inv.invited_by)
    return InvitationInfo(email=inv.email, invited_by=by.name if by else None, expires_at=iso(inv.expires_at),
                          permissions=inv.permissions or [], status=invitation_status(inv))


ACCEPT_PROBLEMS = {
    "invalid": (404, "This invitation link isn't valid"),
    "revoked": (410, "This invitation was withdrawn"),
    "accepted": (410, "This invitation was already used"),
    "expired": (410, "This invitation has expired. Ask for a new one."),
    "email_mismatch": (403, "This invitation was sent to a different email address. Sign in with that address."),
    "email_not_verified": (403, "Confirm your email address first, then accept the invitation."),
    "already_admin": (409, "You are already a System Administrator"),
    "inviter_gone": (410, "Whoever sent this invitation can't appoint administrators any more. Ask for a new one."),
}


@router.post("/admin-invitations/accept", response_model=AdminOut,
             dependencies=[Depends(limit("admin-invite-accept", 10, 15 * 60))])
def accept_invitation(body: AcceptIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    """Become a System Administrator. Needs the link's token, to be signed in with the invited address, and that
    address to be confirmed. Every attempt is written to the audit log."""
    ip = client_ip(request)
    inv = db.exec(select(AdminInvitation).where(AdminInvitation.token_hash == token_hash(body.token))).first()

    def refuse(problem: str):
        audit(db, "security", "admin.invite.accept", actor=user, actor_role=platform_role(db, user), result="failure",
              resource_type="invitation", resource_id=inv.id if inv else None, ip=ip, details={"reason": problem})
        code, message = ACCEPT_PROBLEMS[problem]
        raise HTTPException(code, message)

    if not inv:
        refuse("invalid")
    if (state := invitation_status(inv)) != "pending":
        refuse(state)
    if user.email != inv.email:
        refuse("email_mismatch")
    if not user.email_verified_at:
        refuse("email_not_verified")
    current = db.get(PlatformAdmin, user.id)
    if current and current.status != "revoked":
        refuse("already_admin")
    # The inviter must still be allowed to give what they offered; anything they no longer hold is left out.
    inviter = active_admin(db, inv.invited_by)
    if not inviter or not (inviter.is_owner or "admins.manage" in (inviter.permissions or [])):
        refuse("inviter_gone")
    allowed = set(permissions_of(inviter)) - (set() if inviter.is_owner else OWNER_ONLY_GRANTS)
    perms = sorted(set(inv.permissions or []) & allowed)
    # Claim the invitation in one statement, so two requests with the same link can't both succeed.
    at = now()
    claimed = db.exec(update(AdminInvitation).where(AdminInvitation.id == inv.id, AdminInvitation.accepted_at == None,  # noqa: E711
                                                   AdminInvitation.revoked_at == None)  # noqa: E711
                      .values(accepted_at=at, accepted_by=user.id))
    if claimed.rowcount != 1:
        db.rollback()
        refuse("accepted")
    a = current or PlatformAdmin(user_id=user.id)
    a.is_owner, a.status, a.permissions, a.appointed_by, a.appointed_at = False, "active", perms, inv.invited_by, at
    a.suspended_at = a.revoked_at = None
    a.updated_at = at
    db.add(a)
    audit(db, "admin", "admin.invite.accept", actor=user, actor_role="administrator", resource_type="invitation",
          resource_id=inv.id, ip=ip, details={"permissions": perms, "invited_by": inv.invited_by}, commit=False)
    db.commit()
    db.refresh(a)
    staff = Staff(user=user, admin=a, ip=ip, permissions=set(perms))
    return admin_rows(db, staff, [a])[0]
