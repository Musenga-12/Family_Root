"""/auth and /me: create an account, sign in, check a family code, read the current user."""
import logging
import secrets
import time
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlmodel import Session, select  # type: ignore[import-not-found]

from app import mail, mail_templates
from app.auth import (RESET_MINUTES, check_new_password, create_reset_link, create_token, get_current_user, hash_password,
                      reset_token_status, sample_credentials_refused, suspension, use_reset_token, verify_password,
                      waste_password_check)
from app.config import settings
from app.db import get_session
from app.models import DEFAULT_PREFS, EmailVerification, Family, Invite, JoinRequest, Person, User, UserPrefs, now
from app.platform import active_admin, audit, email_fingerprint, get_settings, permissions_of, platform_role
from app.ratelimit import client_ip, limit, limiter
from app.routers.notifications import family_users, notify

router = APIRouter(tags=["auth"])
log = logging.getLogger("familyroots")

# Attempts allowed per visitor (IP address) in a time window, in seconds; see app/ratelimit.py.
SIGN_IN_LIMIT = limit("sign-in", 20, 5 * 60)

# Longest password accepted when one is chosen. Argon2 work grows with length, so an endless one would tie up the server.
PASSWORD_MAX = 128


class RegisterIn(BaseModel):
    """Three ways in:
    - invite_token: accept an invitation; the account is ready at once.
    - family_code: ask to join; an Admin approves or declines (status "pending", no token yet).
    - neither: start a new family and become its Admin.
    The platform's Registration setting can limit these (see registration_allowed).
    """
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=10, max_length=PASSWORD_MAX)  # same rule as the Create account form
    easy_mode: bool = False
    invite_token: str | None = None
    family_code: str | None = None
    family_name: str | None = Field(None, max_length=80)  # for a new family
    relation: str | None = None  # join requests: "Cousin (Campbell side)"
    note: str | None = Field(None, max_length=500)  # join requests: a word for the Admin
    # Someone invited to be a System Administrator who has no account yet: lets them create an ordinary account (a new
    # family) even while registration is limited. It never makes them an administrator: they accept the invitation
    # separately, once signed in with a confirmed email address.
    admin_invite_token: str | None = Field(None, max_length=200)

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Your name can't be empty")
        return v.strip()

    @field_validator("family_name")
    @classmethod
    def tidy_family_name(cls, v: str | None) -> str | None:
        return (v or "").strip() or None

    model_config = {"json_schema_extra": {"examples": [
        {"name": "Fiona Campbell", "email": "fiona@example.com", "password": "familyroots123", "family_name": "Campbell family"},
        {"name": "Ian Mackenzie", "email": "ian@example.com", "password": "familyroots123", "family_code": "MCK-8294",
         "relation": "Cousin (Campbell side)", "note": "Robert's nephew"},
    ]}}


class LoginIn(BaseModel):
    email: str
    password: str

    model_config = {"json_schema_extra": {"examples": [{"email": "mary@example.com", "password": "familyroots123"}]}}


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


class RegisterOut(BaseModel):
    status: str  # "active" (signed in) or "pending" (waiting for an Admin)
    access_token: str | None = None
    token_type: str = "bearer"
    family_name: str


class CodeIn(BaseModel):
    code: str

    model_config = {"json_schema_extra": {"examples": [{"code": "MCK-8294"}]}}


class MeOut(BaseModel):
    id: int
    name: str
    email: str
    role: str
    family_id: int
    family_name: str
    person_id: str | None
    easy_mode: bool
    family_code: str | None = None  # Admins only: the code relatives use to ask to join
    onboarding_done: bool = True  # False until a new account finishes or skips the welcome steps
    email_verified: bool = False  # confirmed with the link from POST /me/email-verification
    platform: "PlatformOut | None" = None  # System Administrators only: their platform role and permissions


class PlatformOut(BaseModel):
    role: Literal["owner", "administrator"]
    permissions: list[str]


MeOut.model_rebuild()  # PlatformOut is defined after MeOut


def family_by_code(db: Session, code: str) -> Family | None:
    return db.exec(select(Family).where(Family.code == code.strip().upper())).first()


def pending_request(db: Session, email: str) -> JoinRequest | None:
    return db.exec(select(JoinRequest).where(JoinRequest.email == email, JoinRequest.status == "pending")).first()


def start_onboarding(db: Session, user: User) -> None:
    """Marks a brand-new account so the app shows its welcome steps once. Accounts without the mark
    (everyone created before onboarding existed) count as done, so nobody is asked to repeat it."""
    db.add(UserPrefs(user_id=user.id, data={**DEFAULT_PREFS, "notify": dict(DEFAULT_PREFS["notify"]), "onboarding": "pending"}))


def onboarding_done(db: Session, user: User) -> bool:
    p = db.get(UserPrefs, user.id)
    return not p or (p.data or {}).get("onboarding") != "pending"


def new_family_code(db: Session, last: str) -> str:
    """"MCK-8294": three letters from the founder's surname (padded for short or non-Latin names), then four digits."""
    letters = "".join(c for c in last.upper() if "A" <= c <= "Z")[:3]
    prefix = (letters + "FAM")[:3] if letters else "FAM"
    code = f"{prefix}-{secrets.randbelow(9000) + 1000}"
    while family_by_code(db, code):
        code = f"{prefix}-{secrets.randbelow(9000) + 1000}"
    return code


def registration_allowed(db: Session, body: RegisterIn, email: str) -> None:
    """The platform's Registration setting: open (all three ways), invitation_only (joining a family by invitation or
    family code, but no new families) or closed (no new accounts). A valid System Administrator invitation for this
    very address is always let through, so an invited administrator can make an ordinary account."""
    mode = get_settings(db)["registration"]
    if mode == "open":
        return
    if body.admin_invite_token:
        from app.routers.sysadmin_admins import open_invitation

        inv = open_invitation(db, body.admin_invite_token)
        if inv and inv.email == email:
            return
    if mode == "invitation_only" and (body.invite_token or body.family_code):
        return
    raise HTTPException(403, "New accounts can only be created with an invitation right now." if mode == "invitation_only"
                        else "FamilyRoots isn't accepting new accounts right now.")


@router.post("/auth/register", response_model=RegisterOut, status_code=201, dependencies=[Depends(limit("register", 10, 60 * 60))])
def register(body: RegisterIn, response: Response, background: BackgroundTasks, db: Session = Depends(get_session)):
    email, name = body.email.lower(), body.name
    check_new_password(body.password)
    registration_allowed(db, body, email)
    if db.exec(select(User).where(User.email == email)).first():
        raise HTTPException(409, "An account with this email already exists")
    if pending_request(db, email):
        raise HTTPException(409, "You've already asked to join. An Admin will look at your request soon.")

    if body.invite_token:
        inv = db.exec(select(Invite).where(Invite.token == body.invite_token)).first()
        if not inv or inv.accepted_at or inv.cancelled_at:
            raise HTTPException(404, "This invitation link is not valid any more")
        if inv.email != email:
            raise HTTPException(422, f"This invitation was sent to {inv.email}. Sign up with that address.")
        user = User(family_id=inv.family_id, email=email, name=name, password_hash=hash_password(body.password),
                    role=inv.role, easy_mode=body.easy_mode)
        inv.accepted_at = now()
        db.add_all([user, inv])
        db.flush()
        start_onboarding(db, user)
        db.commit()
        db.refresh(user)
        family_name = db.get(Family, inv.family_id).name
        background.add_task(mail.send_quietly, mail_templates.welcome(user.name, user.email, family_name))
        return RegisterOut(status="active", access_token=create_token(user.id), family_name=family_name)

    if body.family_code:
        family = family_by_code(db, body.family_code)
        if not family:
            raise HTTPException(404, "Family code not found")
        db.add(JoinRequest(family_id=family.id, name=name, email=email, password_hash=hash_password(body.password),
                           easy_mode=body.easy_mode, relation=body.relation, note=body.note))
        db.commit()
        notify(db, family.id, family_users(db, family.id, ("Admin",)), "join.requested",
               f"{name} asked to join the family archive", body.relation, "/admin")
        response.status_code = 202  # accepted, waiting for an Admin
        return RegisterOut(status="pending", family_name=family.name)

    *first, last = name.split()
    family = Family(name=body.family_name or f"{last} family", code=new_family_code(db, last))
    db.add(family)
    db.flush()
    # The founder is the first person in the new tree, so "Immediate family" sharing and their privacy choices apply to them.
    founder = Person(family_id=family.id, first=" ".join(first) or last, last=last if first else "")
    db.add(founder)
    db.flush()
    user = User(family_id=family.id, email=email, name=name, password_hash=hash_password(body.password),
                role="Admin", easy_mode=body.easy_mode, person_id=founder.id)  # whoever starts a family looks after it
    db.add(user)
    db.flush()
    start_onboarding(db, user)
    db.commit()
    db.refresh(user)
    background.add_task(mail.send_quietly, mail_templates.welcome(user.name, user.email, family.name))
    return RegisterOut(status="active", access_token=create_token(user.id), family_name=family.name)


SUSPENDED = {
    "account": "This account has been suspended by the FamilyRoots administrators. Contact them if you think this is a mistake.",
    "family": "This family archive has been suspended by the FamilyRoots administrators. Contact them if you think this is a mistake.",
}


def record_sign_in(db: Session, email: str, ip: str | None, user: User | None, reason: str | None = None) -> None:
    """Every sign-in, and every refused one, goes in the audit log (the Security page reads it). A System
    Administrator's are security events. Never the password; an address with no account only as a fingerprint."""
    role = platform_role(db, user) if user else "anonymous"
    details = {} if reason is None else {"reason": reason}
    if user is None:
        details["email_fingerprint"] = email_fingerprint(email)
    audit(db, "security" if role in ("owner", "administrator") else "auth", "auth.login" if reason is None else "auth.login_failed",
          actor=user, actor_role=role, resource_type="user" if user else None, resource_id=user.id if user else None,
          result="success" if reason is None else "failure", ip=ip, details=details)


def sign_in(db: Session, email: str, password: str, ip: str | None = None) -> TokenOut:
    email = email.strip().lower()
    limiter.hit(f"sign-in-email:{email}", 10, 15 * 60)  # also per account, so spreading guesses over many addresses doesn't help
    if sample_credentials_refused(email, password):
        # The sample family's accounts, or their published password: never in production. Same answer and time as a
        # wrong password, so this says nothing about which accounts exist.
        waste_password_check(password)
        record_sign_in(db, email, ip, None, "sample_account")
        raise HTTPException(401, "Email or password is incorrect")
    user = db.exec(select(User).where(User.email == email)).first()
    if not user:
        req = pending_request(db, email)
        if req and req.password_hash and verify_password(password, req.password_hash):
            raise HTTPException(403, "Your request to join is waiting for an Admin. You'll be able to sign in once it's approved.")
        if not (req and req.password_hash):
            waste_password_check(password)
    if not user or not verify_password(password, user.password_hash):
        record_sign_in(db, email, ip, user, "wrong_password" if user else "unknown_account")
        raise HTTPException(401, "Email or password is incorrect")
    # Only after the password is right, so these answers never reveal anything about an account to a stranger.
    if user.removed_at:
        record_sign_in(db, email, ip, user, "access_removed")
        raise HTTPException(403, "Your access to this family archive was removed. Ask a family Admin if this is a mistake.")
    if (why := suspension(db, user)):
        record_sign_in(db, email, ip, user, f"{why}_suspended")
        raise HTTPException(403, SUSPENDED[why])
    user.last_active = now()
    db.add(user)
    db.commit()
    # Multi-factor authentication would go here: a System Administrator's sign-in would return a challenge instead of
    # a token until the second factor is confirmed (see docs/SYSTEM_ADMINISTRATION.md, Security).
    record_sign_in(db, email, ip, user)
    return TokenOut(access_token=create_token(user.id))


@router.post("/auth/login", response_model=TokenOut, dependencies=[Depends(SIGN_IN_LIMIT)])
def login(body: LoginIn, request: Request, db: Session = Depends(get_session)):
    return sign_in(db, body.email, body.password, client_ip(request))


@router.post("/auth/token", response_model=TokenOut, summary="Sign in from the Authorize button in /docs",
             dependencies=[Depends(SIGN_IN_LIMIT)])
def token(form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request, db: Session = Depends(get_session)):
    """The same as /auth/login, but as an OAuth2 password form so Swagger UI can call it.
    Put the email address in `username`. The React app uses /auth/login."""
    return sign_in(db, form.username, form.password, client_ip(request))


@router.post("/auth/family-code/verify", dependencies=[Depends(limit("family-code", 10, 5 * 60))])
def verify_code(body: CodeIn, db: Session = Depends(get_session)):
    family = family_by_code(db, body.code)
    if not family:
        raise HTTPException(404, "Family code not found")
    return {"family_name": family.name}


def me_out(db: Session, user: User) -> MeOut:
    family = db.get(Family, user.family_id)
    admin = active_admin(db, user.id)
    platform = PlatformOut(role="owner" if admin.is_owner else "administrator", permissions=permissions_of(admin)) if admin else None
    return MeOut(id=user.id, name=user.name, email=user.email, role=user.role, family_id=user.family_id,
                 family_name=family.name, person_id=user.person_id, easy_mode=user.easy_mode,
                 family_code=family.code if user.role == "Admin" else None, onboarding_done=onboarding_done(db, user),
                 email_verified=user.email_verified_at is not None, platform=platform)


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    return me_out(db, user)


class MeUpdate(BaseModel):
    """Settings → Your account. Send only what changed. A new email address needs your current password."""
    name: str | None = Field(None, min_length=1, max_length=120)
    email: EmailStr | None = None
    easy_mode: bool | None = None
    current_password: str | None = None
    onboarding_done: bool | None = None  # true when the welcome steps are finished or skipped
    person_id: str | None = None  # "this is me": a person in your family's tree that no other account has claimed

    model_config = {"json_schema_extra": {"examples": [{"easy_mode": True}]}}


@router.patch("/me", response_model=MeOut)
def update_me(body: MeUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    if body.name is not None:
        if not body.name.strip():
            raise HTTPException(422, "Your name can't be empty")
        user.name = body.name.strip()
    if body.email is not None and body.email.lower() != user.email:
        if not body.current_password or not verify_password(body.current_password, user.password_hash):
            raise HTTPException(400, "Enter your current password to change your email address")
        email = body.email.lower()
        if db.exec(select(User).where(User.email == email)).first() or pending_request(db, email):
            raise HTTPException(409, "An account with this email already exists")
        user.email = email
        user.email_verified_at = None  # the new address has to be confirmed again
    if body.easy_mode is not None:
        user.easy_mode = body.easy_mode
    if body.person_id is not None and body.person_id != user.person_id:
        person = db.get(Person, body.person_id)
        if not person or person.family_id != user.family_id or person.deleted_at:
            raise HTTPException(404, "Person not found")
        if db.exec(select(User).where(User.person_id == person.id, User.id != user.id, User.removed_at == None)).first():  # noqa: E711
            raise HTTPException(409, "Another account is already linked to this person")
        user.person_id = person.id
    if body.onboarding_done is not None:
        p = user_prefs(db, user)
        p.data = {**(p.data or DEFAULT_PREFS), "onboarding": "done" if body.onboarding_done else "pending"}  # new dict, so the JSON column saves
        db.add(p)
    db.add(user)
    db.commit()
    db.refresh(user)
    return me_out(db, user)


class NotifyPrefs(BaseModel):
    birthdays: bool = True
    stories: bool = True
    digest: Literal["off", "daily", "weekly", "monthly"] = "weekly"


class PrefsIO(BaseModel):
    """Settings that follow the account to every device. Theme, accent and text size stay per device."""
    lang: Literal["en", "fr", "rw", "sw"] = "en"
    notify: NotifyPrefs = NotifyPrefs()

    model_config = {"json_schema_extra": {"examples": [{"lang": "rw", "notify": {"birthdays": True, "stories": False, "digest": "monthly"}}]}}


def user_prefs(db: Session, user: User) -> UserPrefs:
    return db.get(UserPrefs, user.id) or UserPrefs(user_id=user.id)


@router.get("/me/preferences", response_model=PrefsIO)
def read_prefs(user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    return PrefsIO(**user_prefs(db, user).data)


@router.put("/me/preferences", response_model=PrefsIO)
def save_prefs(body: PrefsIO, user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    current = PrefsIO(**user_prefs(db, user).data).lang
    if body.lang != current and body.lang not in get_settings(db)["languages"]:  # a language the platform turned off
        raise HTTPException(422, "This language isn't available on FamilyRoots right now")
    p = user_prefs(db, user)
    keep = {k: v for k, v in (p.data or {}).items() if k == "onboarding"}  # not part of this form
    p.data = {**body.model_dump(), **keep}
    db.add(p)
    db.commit()
    return body


# ---------- passwords ----------

class ForgotIn(BaseModel):
    email: str

    model_config = {"json_schema_extra": {"examples": [{"email": "mary@example.com"}]}}


class ResetIn(BaseModel):
    token: str
    password: str = Field(min_length=10, max_length=PASSWORD_MAX)

    model_config = {"json_schema_extra": {"examples": [
        {"token": "the part after ?reset= in the link from the server console", "password": "familyroots123"}]}}


class ChangeIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=10, max_length=PASSWORD_MAX)

    # Keeps the demo password, so trying this in /docs doesn't lock you out of the sample account.
    model_config = {"json_schema_extra": {"examples": [{
        "current_password": "familyroots123", "new_password": "familyroots123"
    }]}}


def set_password(db: Session, user: User, password: str) -> None:
    check_new_password(password)
    user.password_hash = hash_password(password)
    user.password_changed_at = now()  # signs out every other device
    db.add(user)
    from app.models import PasswordReset

    for r in db.exec(select(PasswordReset).where(PasswordReset.user_id == user.id, PasswordReset.used_at == None)).all():  # noqa: E711
        r.used_at = user.password_changed_at  # any reset link still open stops working
        db.add(r)


CANT_SEND = "We can't send emails right now. Please try again in a few minutes, or ask an Admin of your family archive for a reset link."
NOT_SET_UP = ("This family archive can't send emails yet. Ask an Admin of your family archive to make you a link to choose a "
            "new password (Family Administration → Reset link).")


@router.get("/auth/email-status")
def email_status():
    """Whether this server can email people, so the sign-in pages can be honest before anyone types. `state` is
    development, production-configured or production-not-configured; nothing about the provider's settings is shown."""
    return {"state": mail.delivery_state(), "can_email": mail.can_email()}


@router.post("/auth/forgot-password", status_code=202, dependencies=[Depends(limit("forgot-password", 5, 15 * 60))])
def forgot_password(body: ForgotIn, db: Session = Depends(get_session)):
    """Emails a one-time link to choose a new password. Answers the same way, and takes about as long, whether or not
    the address has an account, so nobody can use it to find out who is registered. It only says a link is on its way
    when an email really was handed to the provider; when sending isn't possible it says so to everyone."""
    started = time.monotonic()
    try:
        if not mail.can_email():  # production without real delivery: say so, never "check your email"
            raise HTTPException(503, NOT_SET_UP)
        if mail.outage.active():
            raise HTTPException(503, CANT_SEND)
        user = db.exec(select(User).where(User.email == body.email.strip().lower(), User.removed_at == None)).first()  # noqa: E711
        if user:
            link, _ = create_reset_link(db, user)
            try:
                mail.send(mail_templates.password_reset(user.name, user.email, link, RESET_MINUTES))
            except mail.EmailError as e:
                mail.outage.start()  # from now on everyone gets this answer for a few minutes (see mail.Outage)
                log.error("Password reset email could not be sent: %s", e)  # no address, no link
                raise HTTPException(503, CANT_SEND) from e
            mail.outage.clear()
        return {"detail": "If that email has an account, a link to choose a new password is on its way. It works for "
                f"{RESET_MINUTES} minutes."}
    finally:
        minimum = settings.email_min_response_ms / 1000
        while True:
            wait = minimum - (time.monotonic() - started)
            if wait <= 0:
                break
            time.sleep(wait)


@router.get("/auth/reset-password/status", dependencies=[Depends(limit("reset-status", 30, 15 * 60))])
def reset_status(token: str = Query(..., max_length=200), db: Session = Depends(get_session)):
    """Whether a reset link can still be used: valid, expired, used or invalid. Says nothing about any account."""
    return {"status": reset_token_status(db, token)}


RESET_PROBLEMS = {
    "expired": "This link has expired. Links work for 60 minutes: ask for a new one.",
    "used": "This link was already used. If you still need to change your password, ask for a new link.",
    "invalid": "This link isn't valid. Check you copied all of it, or ask for a new one.",
}


@router.post("/auth/reset-password", response_model=TokenOut, dependencies=[Depends(limit("reset-password", 10, 15 * 60))])
def reset_password(body: ResetIn, background: BackgroundTasks, db: Session = Depends(get_session)):
    problem = reset_token_status(db, body.token)
    user = use_reset_token(db, body.token) if problem == "valid" else None
    if not user:
        raise HTTPException(400, RESET_PROBLEMS.get(problem, RESET_PROBLEMS["invalid"]))
    set_password(db, user, body.password)
    db.commit()
    background.add_task(mail.send_quietly, mail_templates.password_changed(user.name, user.email))
    return TokenOut(access_token=create_token(user.id))


@router.post("/auth/change-password", response_model=TokenOut, dependencies=[Depends(limit("change-password", 10, 15 * 60))])
def change_password(body: ChangeIn, background: BackgroundTasks, user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    """Returns a fresh token for this device; other devices are signed out."""
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(400, "Your current password is not right")
    set_password(db, user, body.new_password)
    db.commit()
    background.add_task(mail.send_quietly, mail_templates.password_changed(user.name, user.email))
    return TokenOut(access_token=create_token(user.id))


# ---------- confirming an email address ----------

VERIFY_HOURS = 24


class VerifyIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


def _token_hash(token: str) -> str:
    import hashlib

    return hashlib.sha256(token.encode()).hexdigest()


@router.post("/me/email-verification", status_code=202, dependencies=[Depends(limit("verify-email-send", 5, 15 * 60))])
def send_email_verification(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_session)):
    """Email a link that confirms this account's address (needed, for example, to accept a System Administrator
    invitation). Works for 24 hours; asking again makes the older links stop working."""
    if user.email_verified_at:
        return {"status": "verified"}
    if not mail.can_email():
        raise HTTPException(503, "This server can't send emails yet, so the address can't be confirmed. Ask the FamilyRoots "
                            "administrators for help.")
    limiter.hit(f"verify-email-account:{user.id}", 5, 60 * 60)
    for old in db.exec(select(EmailVerification).where(EmailVerification.user_id == user.id, EmailVerification.used_at == None)).all():  # noqa: E711
        old.used_at = now()
        db.add(old)
    token = secrets.token_urlsafe(32)
    db.add(EmailVerification(token_hash=_token_hash(token), user_id=user.id, email=user.email,
                             expires_at=now() + timedelta(hours=VERIFY_HOURS)))
    db.commit()
    link = f"{settings.frontend_origin}/#/verify-email?token={token}"  # hash routing, like the reset links
    try:
        mail.send(mail_templates.verify_email(user.name, user.email, link, VERIFY_HOURS))
    except mail.EmailError as e:
        log.error("Verification email could not be sent: %s", e)
        raise HTTPException(503, CANT_SEND) from e
    audit(db, "auth", "email.verification_sent", actor=user, actor_role=platform_role(db, user), resource_type="user",
          resource_id=user.id, ip=client_ip(request))
    return {"status": "sent"}


@router.post("/auth/verify-email", dependencies=[Depends(limit("verify-email", 20, 15 * 60))])
def verify_email(body: VerifyIn, request: Request, db: Session = Depends(get_session)):
    """Confirm an email address with the link's token. Doesn't need to be signed in: holding the link is the proof.
    It only confirms the address it was sent to, so a link from before an email change does nothing."""
    v = db.get(EmailVerification, _token_hash(body.token))
    user = db.get(User, v.user_id) if v else None
    if not v or not user or user.removed_at:
        raise HTTPException(400, "This link isn't valid. Ask for a new one from your account.")
    if v.used_at:
        raise HTTPException(400, "This link was already used. If your address isn't confirmed yet, ask for a new one.")
    if v.expires_at < now():
        raise HTTPException(400, "This link has expired. Ask for a new one from your account.")
    if v.email != user.email:
        raise HTTPException(400, "This link was for a different email address. Ask for a new one from your account.")
    v.used_at = now()
    user.email_verified_at = user.email_verified_at or v.used_at
    db.add_all([v, user])
    audit(db, "auth", "email.verified", actor=user, actor_role=platform_role(db, user), resource_type="user",
          resource_id=user.id, ip=client_ip(request), commit=False)
    db.commit()
    return {"status": "verified"}
