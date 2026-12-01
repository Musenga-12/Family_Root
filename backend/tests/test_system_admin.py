"""System administration: who may do what across the whole platform, and that every sensitive step is recorded.

Accounts from seed.py: mary and sarah are Admins of the Mackenzie family (family Admins, not System Administrators),
michael is a Custodian, anna a Viewer. Mary is made the platform owner the only way there is, the provisioning
function behind scripts/provision_owner.py."""
import json
import re
from datetime import timedelta

import pytest
from sqlmodel import Session, select

from app import mail
from app.db import engine
from app.main import app
from app.models import AdminInvitation, AuditEvent, Family, Person, PlatformAdmin, User, now
from app.platform import PERMISSIONS, ProvisionError, provision_owner
from helpers import API, PASSWORD, bearer, login, new_family

pytestmark = pytest.mark.usefixtures("client")

SA = f"{API}/system-admin"
ROUTES = [(m.upper(), p) for p, ops in app.openapi()["paths"].items() if p.startswith(SA) for m in ops]
assert len(ROUTES) > 25


class Outbox:
    name, configured, real = "fake", True, True

    def __init__(self):
        self.sent: list[mail.Email] = []

    def send(self, email):
        self.sent.append(email)
        return "fake-id"

    def link(self, kind: str) -> str:
        return next(e for e in reversed(self.sent) if e.tags.get("kind") == kind).text


@pytest.fixture
def outbox():
    box = Outbox()
    mail.set_sender(box)
    return box


def db_do(fn):
    with Session(engine, expire_on_commit=False) as db:  # results stay readable after the session closes
        out = fn(db)
        db.commit()
        return out


def uid(email: str) -> int:
    return db_do(lambda db: db.exec(select(User.id).where(User.email == email)).one())


def make_owner(email: str = "mary@example.com") -> None:
    db_do(lambda db: provision_owner(db, email))


def mark_verified(email: str) -> None:
    def go(db):
        u = db.exec(select(User).where(User.email == email)).one()
        u.email_verified_at = now()
        db.add(u)
    db_do(go)


def events(action: str | None = None) -> list[AuditEvent]:
    def go(db):
        stmt = select(AuditEvent).order_by(AuditEvent.at)
        return list(db.exec(stmt.where(AuditEvent.action == action) if action else stmt).all())
    return db_do(go)


def token_of(link: str) -> str:
    return re.search(r"token=([\w-]+)", link).group(1)


@pytest.fixture
def owner(client, auth):
    make_owner()
    return auth("mary")


@pytest.fixture
def appoint(client, auth, owner):
    """appoint("michael", ["users.view"]) -> michael's headers, as an administrator with those permissions, through the
    real invitation flow."""
    def go(who: str, perms: list[str], by: dict | None = None) -> dict:
        email = f"{who}@example.com"
        r = client.post(f"{SA}/invitations", headers=by or owner, json={"email": email, "permissions": perms})
        assert r.status_code == 201, r.text
        mark_verified(email)
        r = client.post(f"{API}/admin-invitations/accept", headers=auth(who), json={"token": token_of(r.json()["link"])})
        assert r.status_code == 200, r.text
        return auth(who)
    return go


def path(p: str) -> str:
    return re.sub(r"\{[^}]+\}", "1", p)


# ---------- nobody else gets in ----------

@pytest.mark.parametrize("method,route", ROUTES, ids=[f"{m} {p}" for m, p in ROUTES])
@pytest.mark.parametrize("who", ["anna", "mary", "michael"])
def test_ordinary_users_and_family_admins_are_refused_everywhere(client, auth, who, method, route):
    """mary is a family Admin; that gives nothing here. Refused before anything is read or changed."""
    r = client.request(method, path(route), headers=auth(who), json={})
    assert r.status_code == 403, r.text
    assert r.json()["detail"] == "This needs a System Administrator account"


def test_refusals_are_recorded(client, auth):
    client.get(f"{SA}/users", headers=auth("anna"))
    [e] = events("sysadmin.access_denied")
    assert (e.category, e.result, e.actor_user_id, e.details["path"]) == ("security", "denied", uid("anna@example.com"), f"{SA}/users")


def test_signed_out_is_401(client):
    assert client.get(f"{SA}/overview").status_code == 401


def test_the_owner_can_open_every_page(client, owner):
    for method, route in ROUTES:
        if method == "GET" and "{" not in route:
            assert client.get(route, headers=owner).status_code == 200, route


def test_me_says_who_runs_the_platform(client, auth, owner):
    me = client.get(f"{API}/me", headers=owner).json()
    assert me["platform"] == {"role": "owner", "permissions": sorted(PERMISSIONS)}
    assert client.get(f"{API}/me", headers=auth("sarah")).json()["platform"] is None  # also a family Admin: nothing more


# ---------- the original owner ----------

def test_owner_provisioning_is_the_only_way_and_there_is_one_owner(client):
    make_owner()
    with pytest.raises(ProvisionError, match="already has an owner"):
        make_owner("sarah@example.com")
    with pytest.raises(ProvisionError, match="No account"):
        make_owner("nobody@example.org")
    make_owner()  # again for the same person: harmless
    db_do(lambda db: provision_owner(db, "sarah@example.com", transfer=True))
    owners = db_do(lambda db: db.exec(select(PlatformAdmin).where(PlatformAdmin.is_owner == True)).all())  # noqa: E712
    assert [o.user_id for o in owners] == [uid("sarah@example.com")]
    previous = db_do(lambda db: db.get(PlatformAdmin, uid("mary@example.com")))
    assert previous.status == "active" and not previous.is_owner and "admins.manage" in previous.permissions
    assert [e.action for e in events() if e.action.startswith("owner.")] == ["owner.provision", "owner.transfer"]


def test_the_database_allows_only_one_owner(client):
    from sqlalchemy.exc import IntegrityError

    make_owner()
    with pytest.raises(IntegrityError):
        db_do(lambda db: db.add(PlatformAdmin(user_id=uid("sarah@example.com"), is_owner=True)))


def test_provisioning_script_previews_by_default(client, capsys):
    from scripts.provision_owner import main

    assert main(["mary@example.com"]) == 0
    assert "Preview only" in capsys.readouterr().out
    assert db_do(lambda db: db.get(PlatformAdmin, uid("mary@example.com"))) is None
    assert main(["mary@example.com", "--apply"]) == 0
    assert db_do(lambda db: db.get(PlatformAdmin, uid("mary@example.com"))).is_owner


def test_registering_with_the_owners_details_gives_nothing(client):
    make_owner()
    r = client.post(f"{API}/auth/register", json={"name": "Mary Again", "email": "mary@example.com", "password": PASSWORD})
    assert r.status_code == 409


# ---------- invitations ----------

def test_invitation_flow_with_email_confirmation(client, auth, owner, outbox):
    r = client.post(f"{SA}/invitations", headers=owner, json={"email": "Sarah@Example.com", "permissions": ["users.view", "dashboard.view"]})
    assert r.status_code == 201, r.text
    inv = r.json()
    assert inv["email"] == "sarah@example.com" and inv["status"] == "pending" and inv["emailed"] is True
    token = token_of(inv["link"])
    assert token in outbox.link("admin-invitation")  # the email carries the link
    assert db_do(lambda db: db.exec(select(AdminInvitation)).one()).token_hash != token  # only a hash is stored
    assert client.get(f"{SA}/invitations", headers=owner).json()[0]["link"] is None  # never shown again

    info = client.get(f"{API}/admin-invitations/lookup", params={"token": token}).json()
    assert info["email"] == "sarah@example.com" and info["status"] == "pending" and info["invited_by"] == "Mary Mackenzie"

    sarah = auth("sarah")
    r = client.post(f"{API}/admin-invitations/accept", headers=sarah, json={"token": token})
    assert r.status_code == 403 and "Confirm your email" in r.json()["detail"]
    assert client.get(f"{API}/me", headers=sarah).json()["email_verified"] is False

    assert client.post(f"{API}/me/email-verification", headers=sarah).status_code == 202
    v = token_of(outbox.link("verify-email"))
    assert client.post(f"{API}/auth/verify-email", json={"token": v}).json() == {"status": "verified"}
    assert client.post(f"{API}/auth/verify-email", json={"token": v}).status_code == 400  # once only
    assert client.get(f"{API}/me", headers=sarah).json()["email_verified"] is True

    r = client.post(f"{API}/admin-invitations/accept", headers=sarah, json={"token": token})
    assert r.status_code == 200, r.text
    assert r.json()["permissions"] == ["dashboard.view", "users.view"]
    assert client.get(f"{API}/me", headers=sarah).json()["platform"] == {"role": "administrator", "permissions": ["dashboard.view", "users.view"]}
    assert client.get(f"{SA}/users", headers=sarah).status_code == 200
    assert client.get(f"{SA}/audit-logs", headers=sarah).status_code == 403  # only what was given

    actions = [(e.action, e.result) for e in events() if e.action.startswith("admin.invite")]
    assert actions == [("admin.invite", "success"), ("admin.invite.accept", "failure"), ("admin.invite.accept", "success")]
    assert any(e.action == "email.verified" for e in events())


def test_an_invitation_works_once_and_only_for_its_address(client, auth, owner):
    r = client.post(f"{SA}/invitations", headers=owner, json={"email": "sarah@example.com", "permissions": ["users.view"]})
    token = token_of(r.json()["link"])
    mark_verified("michael@example.com")
    r = client.post(f"{API}/admin-invitations/accept", headers=auth("michael"), json={"token": token})
    assert r.status_code == 403 and "different email" in r.json()["detail"]
    mark_verified("sarah@example.com")
    assert client.post(f"{API}/admin-invitations/accept", headers=auth("sarah"), json={"token": token}).status_code == 200
    assert client.post(f"{API}/admin-invitations/accept", headers=auth("sarah"), json={"token": token}).status_code == 410
    assert client.get(f"{API}/me", headers=auth("michael")).json()["platform"] is None
    assert client.post(f"{API}/admin-invitations/accept", headers=auth("sarah"), json={"token": "x" * 40}).status_code == 404


def test_expired_and_revoked_invitations_cannot_be_used(client, auth, owner):
    mark_verified("sarah@example.com")
    r = client.post(f"{SA}/invitations", headers=owner, json={"email": "sarah@example.com", "permissions": ["users.view"]})
    token, iid = token_of(r.json()["link"]), r.json()["id"]

    def expire(db):
        inv = db.get(AdminInvitation, iid)
        inv.expires_at = now() - timedelta(minutes=1)
        db.add(inv)
    db_do(expire)
    assert client.get(f"{API}/admin-invitations/lookup", params={"token": token}).json()["status"] == "expired"
    r = client.post(f"{API}/admin-invitations/accept", headers=auth("sarah"), json={"token": token})
    assert r.status_code == 410 and "expired" in r.json()["detail"]

    r = client.post(f"{SA}/invitations", headers=owner, json={"email": "sarah@example.com", "permissions": ["users.view"]})
    assert r.status_code == 201  # the expired one doesn't block a new one
    token2, iid2 = token_of(r.json()["link"]), r.json()["id"]
    assert client.post(f"{SA}/invitations", headers=owner, json={"email": "sarah@example.com", "permissions": ["users.view"]}).status_code == 409
    assert client.post(f"{SA}/invitations/{iid2}/revoke", headers=owner).json()["status"] == "revoked"
    r = client.post(f"{API}/admin-invitations/accept", headers=auth("sarah"), json={"token": token2})
    assert r.status_code == 410 and "withdrawn" in r.json()["detail"]
    assert client.get(f"{API}/me", headers=auth("sarah")).json()["platform"] is None
    assert any(e.action == "admin.invite.revoke" for e in events())


def test_registering_with_an_invited_address_grants_nothing(client, owner):
    r = client.post(f"{SA}/invitations", headers=owner, json={"email": "newadmin@example.org", "permissions": ["users.view"]})
    token = token_of(r.json()["link"])
    r = client.post(f"{API}/auth/register", json={"name": "New Admin", "email": "newadmin@example.org", "password": PASSWORD,
                                                 "admin_invite_token": token})
    assert r.status_code == 201, r.text
    headers = bearer(r.json()["access_token"])
    me = client.get(f"{API}/me", headers=headers).json()
    assert me["platform"] is None and me["role"] == "Admin"  # an ordinary new family, nothing more
    assert client.get(f"{SA}/overview", headers=headers).status_code == 403
    mark_verified("newadmin@example.org")
    assert client.post(f"{API}/admin-invitations/accept", headers=headers, json={"token": token}).status_code == 200
    assert client.get(f"{API}/me", headers=headers).json()["platform"]["permissions"] == ["users.view"]


def test_changing_email_needs_it_confirmed_again(client, auth):
    mark_verified("anna@example.com")
    anna = auth("anna")
    r = client.patch(f"{API}/me", headers=anna, json={"email": "anna.new@example.org", "current_password": PASSWORD})
    assert r.status_code == 200 and r.json()["email_verified"] is False


def test_a_verification_link_is_only_for_the_address_it_was_sent_to(client, auth, outbox):
    anna = auth("anna")
    client.post(f"{API}/me/email-verification", headers=anna)
    v = token_of(outbox.link("verify-email"))
    client.patch(f"{API}/me", headers=anna, json={"email": "anna.new@example.org", "current_password": PASSWORD})
    assert client.post(f"{API}/auth/verify-email", json={"token": v}).status_code == 400
    assert client.post(f"{API}/auth/verify-email", json={"token": "y" * 40}).status_code == 400


# ---------- what an additional administrator can't do ----------

def test_an_administrator_only_has_what_they_were_given(client, appoint):
    viewer = appoint("michael", ["users.view"])
    assert client.get(f"{SA}/users", headers=viewer).status_code == 200
    anna = uid("anna@example.com")
    r = client.post(f"{SA}/users/{anna}/suspend", headers=viewer, json={"reason": "testing"})
    assert r.status_code == 403 and "users.manage" in r.json()["detail"]
    for route in ("/audit-logs", "/settings", "/families", "/administrators", "/security/summary", "/health", "/overview"):
        assert client.get(f"{SA}{route}", headers=viewer).status_code == 403, route
    assert events("sysadmin.permission_denied")


def test_an_administrator_cannot_promote_themselves_or_touch_the_owner(client, appoint):
    michael = appoint("michael", ["admins.manage", "users.view", "users.manage"])
    me, mary = uid("michael@example.com"), uid("mary@example.com")
    assert client.patch(f"{SA}/administrators/{me}", headers=michael, json={"permissions": sorted(PERMISSIONS)}).status_code == 403
    for action in ("suspend", "revoke"):
        r = client.post(f"{SA}/administrators/{me}/{action}", headers=michael, json={"reason": "myself"})
        assert r.status_code == 403
        r = client.post(f"{SA}/administrators/{mary}/{action}", headers=michael, json={"reason": "take over"})
        assert r.status_code == 403 and "owner" in r.json()["detail"]
    assert client.patch(f"{SA}/administrators/{mary}", headers=michael, json={"permissions": []}).status_code == 403
    assert client.post(f"{SA}/users/{mary}/suspend", headers=michael, json={"reason": "take over"}).status_code == 403
    assert client.post(f"{SA}/users/{mary}/deactivate", headers=michael, json={"reason": "take over"}).status_code == 403
    # Inviting someone (even an accomplice) with more than one holds, or with admins.manage, is refused.
    r = client.post(f"{SA}/invitations", headers=michael, json={"email": "anna@example.com", "permissions": ["settings.manage"]})
    assert r.status_code == 403 and "don't have" in r.json()["detail"]
    r = client.post(f"{SA}/invitations", headers=michael, json={"email": "anna@example.com", "permissions": ["admins.manage"]})
    assert r.status_code == 403 and "Only the owner" in r.json()["detail"]
    owner_row = db_do(lambda db: db.get(PlatformAdmin, mary))
    assert owner_row.is_owner and owner_row.status == "active"


def test_a_delegated_administrator_can_only_pass_on_their_own_permissions(client, auth, appoint):
    michael = appoint("michael", ["admins.manage", "users.view", "families.view"])
    anna = appoint("anna", ["users.view", "audit.view"])  # by the owner: audit.view, which michael doesn't hold
    a = uid("anna@example.com")
    r = client.patch(f"{SA}/administrators/{a}", headers=michael, json={"permissions": ["families.view"]})
    assert r.status_code == 200
    assert r.json()["permissions"] == ["audit.view", "families.view"]  # what michael can't give stays as it was
    assert anna


def test_only_the_owner_changes_an_administrator_who_manages_administrators(client, appoint):
    michael = appoint("michael", ["admins.manage", "users.view"])
    appoint("anna", ["admins.manage"])
    assert client.post(f"{SA}/administrators/{uid('anna@example.com')}/revoke", headers=michael,
                       json={"reason": "rivalry"}).status_code == 403


def test_revoked_and_suspended_administrators_lose_access_at_once(client, owner, appoint):
    michael = appoint("michael", ["users.view"])
    m = uid("michael@example.com")
    assert client.post(f"{SA}/administrators/{m}/suspend", headers=owner, json={"reason": "on leave"}).json()["status"] == "suspended"
    assert client.get(f"{SA}/users", headers=michael).status_code == 403  # same token, next request
    assert client.get(f"{API}/me", headers=michael).json()["platform"] is None
    assert client.get(f"{API}/people", headers=michael).status_code == 200  # their ordinary account still works
    assert client.post(f"{SA}/administrators/{m}/reactivate", headers=owner).json()["status"] == "active"
    assert client.get(f"{SA}/users", headers=michael).status_code == 200
    r = client.post(f"{SA}/administrators/{m}/revoke", headers=owner, json={"reason": "left the team"})
    assert r.json()["status"] == "revoked" and r.json()["permissions"] == []
    assert client.get(f"{SA}/users", headers=michael).status_code == 403
    assert client.post(f"{SA}/administrators/{m}/reactivate", headers=owner).status_code == 422  # needs a new invitation
    assert [e.action for e in events() if e.action in ("admin.suspend", "admin.reactivate", "admin.revoke")] == \
        ["admin.suspend", "admin.reactivate", "admin.revoke"]
    revoke = events("admin.revoke")[0]
    assert revoke.details["reason"] == "left the team" and revoke.actor_role == "owner"


def test_an_invitation_from_an_administrator_who_lost_the_right_is_void(client, auth, owner, appoint):
    michael = appoint("michael", ["admins.manage", "users.view"])
    r = client.post(f"{SA}/invitations", headers=michael, json={"email": "anna@example.com", "permissions": ["users.view"]})
    token = token_of(r.json()["link"])
    client.post(f"{SA}/administrators/{uid('michael@example.com')}/revoke", headers=owner, json={"reason": "left"})
    mark_verified("anna@example.com")
    assert client.post(f"{API}/admin-invitations/accept", headers=auth("anna"), json={"token": token}).status_code == 410


# ---------- user accounts ----------

def test_suspending_an_account_keeps_its_data_and_is_recorded(client, auth, owner):
    anna_headers = auth("anna")
    anna = uid("anna@example.com")
    people_before = db_do(lambda db: len(db.exec(select(Person)).all()))
    assert client.post(f"{SA}/users/{anna}/suspend", headers=owner, json={"reason": ""}).status_code == 422  # a reason is required
    r = client.post(f"{SA}/users/{anna}/suspend", headers=owner, json={"reason": "Reported for spam"})
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert r.json()["suspension"]["by"] == "Mary Mackenzie" and r.json()["suspension"]["reason"] == "Reported for spam"
    assert client.get(f"{API}/people", headers=anna_headers).status_code == 401  # signed out everywhere at once
    r = login(client, "anna@example.com")
    assert r.status_code == 403 and "suspended" in r.json()["detail"]
    assert login(client, "anna@example.com", "wrong-password-x").status_code == 401  # a stranger learns nothing more
    assert db_do(lambda db: len(db.exec(select(Person)).all())) == people_before
    assert db_do(lambda db: db.get(User, anna)).removed_at is None  # the family's own decision is untouched

    assert client.post(f"{SA}/users/{anna}/reactivate", headers=owner).json()["status"] == "active"
    assert login(client, "anna@example.com").status_code == 200
    [s] = events("user.suspend")
    [ra] = events("user.reactivate")
    assert (s.actor_user_id, s.resource_id, s.details["reason"]) == (uid("mary@example.com"), str(anna), "Reported for spam")
    assert ra.details == {"was": "suspended"}


def test_deactivation_schedules_closure_and_can_be_undone(client, owner):
    anna = uid("anna@example.com")
    r = client.post(f"{SA}/users/{anna}/deactivate", headers=owner, json={"reason": "Asked us by email"})
    assert r.json()["status"] == "deactivated" and r.json()["closure_due"]
    assert client.post(f"{SA}/users/{anna}/reactivate", headers=owner).json()["status"] == "active"
    assert db_do(lambda db: db.get(User, anna)).deletion_requested_at is None


def test_administrators_and_yourself_cannot_be_suspended(client, owner, appoint):
    appoint("michael", ["users.view"])
    r = client.post(f"{SA}/users/{uid('michael@example.com')}/suspend", headers=owner, json={"reason": "x" * 5})
    assert r.status_code == 403 and "Revoke" in r.json()["detail"]
    assert client.post(f"{SA}/users/{uid('mary@example.com')}/suspend", headers=owner, json={"reason": "x" * 5}).status_code == 403
    assert client.post(f"{SA}/users/999999/suspend", headers=owner, json={"reason": "x" * 5}).status_code == 404


def test_user_search_filters_and_pages(client, owner):
    r = client.get(f"{SA}/users", headers=owner, params={"q": "anna"}).json()
    assert [u["email"] for u in r["items"]] == ["anna@example.com"] and r["total"] == 1
    anna = r["items"][0]["id"]
    assert client.get(f"{SA}/users", headers=owner, params={"q": str(anna)}).json()["items"][0]["id"] == anna
    page = client.get(f"{SA}/users", headers=owner, params={"size": 3, "page": 2}).json()
    assert len(page["items"]) == 3 and page["total"] == db_do(lambda db: len(db.exec(select(User)).all()))
    client.post(f"{SA}/users/{anna}/suspend", headers=owner, json={"reason": "spam"})
    assert [u["id"] for u in client.get(f"{SA}/users", headers=owner, params={"status": "suspended"}).json()["items"]] == [anna]
    assert client.get(f"{SA}/users", headers=owner, params={"joined_from": "2999-01-01"}).json()["total"] == 0
    assert client.get(f"{SA}/users", headers=owner, params={"status": "nonsense"}).status_code == 422


def test_user_detail_shows_family_role_and_history_but_no_secrets(client, owner):
    mary = uid("mary@example.com")
    r = client.get(f"{SA}/users/{mary}", headers=owner)
    body = r.json()
    assert body["family"]["name"] == "Mackenzie family" and body["family_role"] == "Admin" and body["platform_role"] == "owner"
    assert any(e["action"] == "auth.login" for e in body["activity"])
    assert "password" not in r.text and "argon2" not in r.text


# ---------- families ----------

def test_families_list_and_detail_without_private_content(client, auth, owner):
    new_family(client)
    r = client.get(f"{SA}/families", headers=owner, params={"q": "campbell"}).json()
    assert [f["name"] for f in r["items"]] == ["Campbell family"] and r["items"][0]["members"] == 1
    mck = client.get(f"{SA}/families", headers=owner, params={"q": "mackenzie"}).json()["items"][0]
    r = client.get(f"{SA}/families/{mck['id']}", headers=owner)
    body = r.json()
    assert body["counts"]["memories"] > 0 and {a["name"] for a in body["admins"]} >= {"Mary Mackenzie"}
    assert "MCK-8294" not in r.text  # the join code stays private
    assert "Crossing the Atlantic" not in r.text  # and so does every memory, story and record


def test_family_member_emails_need_users_view(client, appoint):
    fam = appoint("michael", ["families.view"])
    mck = client.get(f"{SA}/families", headers=fam, params={"q": "mackenzie"}).json()["items"][0]["id"]
    body = client.get(f"{SA}/families/{mck}", headers=fam).json()
    assert all(m["email"] is None for m in body["members"])


def test_suspending_a_family_signs_out_all_its_members(client, auth, owner):
    fiona = new_family(client)
    fid = db_do(lambda db: db.exec(select(Family.id).where(Family.name == "Campbell family")).one())
    r = client.post(f"{SA}/families/{fid}/suspend", headers=owner, json={"reason": "Abuse report #12"})
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert client.get(f"{API}/me", headers=fiona).status_code == 401
    r = client.post(f"{API}/auth/login", json={"email": "fiona@example.org", "password": "another-family-pw"})
    assert r.status_code == 403 and "family archive has been suspended" in r.json()["detail"]
    assert client.post(f"{SA}/families/{fid}/reactivate", headers=owner).json()["status"] == "active"
    assert client.post(f"{API}/auth/login", json={"email": "fiona@example.org", "password": "another-family-pw"}).status_code == 200
    assert [e.action for e in events() if e.resource_type == "family"] == ["family.suspend", "family.reactivate"]


def test_the_owners_family_cannot_be_suspended(client, owner):
    mck = db_do(lambda db: db.exec(select(Family.id).where(Family.name == "Mackenzie family")).one())
    r = client.post(f"{SA}/families/{mck}/suspend", headers=owner, json={"reason": "lockout attempt"})
    assert r.status_code == 403 and "System Administrator belongs" in r.json()["detail"]


def test_family_roles_keep_working(client, auth, owner):
    """System administration changes nothing about Admin, Custodian, Contributor and Viewer within a family."""
    assert client.get(f"{API}/admin/summary", headers=auth("sarah")).status_code == 200
    assert client.get(f"{API}/admin/summary", headers=auth("michael")).status_code == 403
    assert client.post(f"{API}/people", headers=auth("anna"), json={"first": "A", "last": "B"}).status_code == 403


# ---------- audit log ----------

def test_audit_log_search_filters_and_detail(client, owner):
    anna = uid("anna@example.com")
    client.post(f"{SA}/users/{anna}/suspend", headers=owner, json={"reason": "spam"})
    r = client.get(f"{SA}/audit-logs", headers=owner, params={"action": "user"}).json()
    assert [e["action"] for e in r["items"]] == ["user.suspend"]
    e = r["items"][0]
    assert e["actor_name"] == "Mary Mackenzie" and e["actor_role"] == "owner" and e["resource_type"] == "user" and e["ip"]
    assert client.get(f"{SA}/audit-logs/{e['id']}", headers=owner).json() == e
    assert client.get(f"{SA}/audit-logs", headers=owner, params={"category": "admin", "actor": anna}).json()["total"] == 0
    assert client.get(f"{SA}/audit-logs", headers=owner, params={"date_from": "2999-01-01"}).json()["total"] == 0
    assert "user.suspend" in client.get(f"{SA}/audit-logs/actions", headers=owner).json()
    assert client.get(f"{SA}/audit-logs/nope", headers=owner).status_code == 404


def test_audit_log_cannot_be_changed_through_the_api():
    for route in app.routes:
        if "audit-logs" in getattr(route, "path", ""):
            assert route.methods == {"GET"}, route.path


def test_sign_ins_are_recorded_without_passwords_or_tokens(client, auth):
    login(client, "anna@example.com", "a-wrong-password")
    login(client, "nobody@example.org", "another-wrong-one")
    token = login(client, "anna@example.com").json()["access_token"]
    failed = events("auth.login_failed")
    assert [e.details.get("reason") for e in failed] == ["wrong_password", "unknown_account"]
    assert failed[1].actor_user_id is None and len(failed[1].details["email_fingerprint"]) == 16
    everything = json.dumps([e.model_dump(mode="json") for e in events()])
    for secret in (PASSWORD, "a-wrong-password", "another-wrong-one", token, "nobody@example.org"):
        assert secret not in everything


def test_administrator_sign_ins_are_security_events(client, owner):
    login(client, "mary@example.com", "wrong-password-here")
    login(client, "mary@example.com")
    assert [(e.category, e.result) for e in events() if e.actor_role == "owner" and e.action.startswith("auth.")][-2:] == \
        [("security", "failure"), ("security", "success")]


# ---------- security ----------

def test_security_summary_flags_repeated_failures(client, owner):
    for _ in range(5):
        login(client, "anna@example.com", "guessing-wrong")
    s = client.get(f"{SA}/security/summary", headers=owner).json()
    assert s["failed_logins"] >= 5 and s["threshold"] == 5
    flagged = {(x["kind"], x["label"]) for x in s["suspicious"]}
    assert any(k == "account" and label.endswith("<anna@example.com>") for k, label in flagged)
    assert any(k == "address" for k, _ in flagged)
    assert s["recent_sign_ins"] and s["admin_logins"] >= 1
    r = client.get(f"{SA}/security/events", headers=owner, params={"result": "failure"}).json()
    assert r["total"] >= 5 and all(e["category"] in ("auth", "security") for e in r["items"])


# ---------- settings, maintenance, announcements ----------

def test_settings_changes_are_validated_and_recorded(client, owner):
    r = client.patch(f"{SA}/settings", headers=owner, json={"platform_name": "  Roots  ", "admin_invite_days": 3})
    assert r.status_code == 200 and r.json()["platform_name"] == "Roots" and r.json()["updated"]["platform_name"]["by"] == "Mary Mackenzie"
    assert client.get(f"{API}/platform/status").json()["platform_name"] == "Roots"
    [e] = events("settings.update")
    assert e.details["changes"]["platform_name"] == ["FamilyRoots", "Roots"]
    assert client.patch(f"{SA}/settings", headers=owner, json={"languages": ["fr"]}).status_code == 422
    assert client.patch(f"{SA}/settings", headers=owner, json={"default_language": "sw", "languages": ["en", "fr"]}).status_code == 422
    assert client.patch(f"{SA}/settings", headers=owner, json={"admin_invite_days": 0}).status_code == 422
    assert client.patch(f"{SA}/settings", headers=owner, json={"secret_key": "x"}).json()["platform_name"] == "Roots"  # ignored


def test_maintenance_mode_keeps_members_out_but_never_administrators(client, auth, owner):
    anna = auth("anna")
    r = client.patch(f"{SA}/settings", headers=owner, json={"maintenance_enabled": True, "maintenance_message": "Back at noon."})
    assert r.status_code == 200
    r = client.get(f"{API}/people", headers=anna)
    assert r.status_code == 503 and r.json() == {"detail": "Back at noon.", "maintenance": True}
    assert client.get(f"{API}/me", headers=anna).status_code == 200
    assert login(client, "anna@example.com").status_code == 200
    assert client.get(f"{API}/platform/status").json()["maintenance"] == {"enabled": True, "message": "Back at noon."}
    assert client.get(f"{API}/people", headers=owner).status_code == 200  # the owner is never locked out
    assert client.get(f"{SA}/overview", headers=owner).status_code == 200
    assert client.patch(f"{SA}/settings", headers=owner, json={"maintenance_enabled": False}).status_code == 200
    assert client.get(f"{API}/people", headers=anna).status_code == 200
    assert [e.action for e in events() if e.action.startswith("maintenance.")] == ["maintenance.on", "maintenance.off"]


def test_maintenance_answer_reaches_the_browser(client, owner):
    client.patch(f"{SA}/settings", headers=owner, json={"maintenance_enabled": True})
    r = client.get(f"{API}/people", headers={"Origin": "http://localhost:5173"})
    assert r.status_code == 503 and r.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_registration_setting(client, owner):
    body = {"name": "Late Comer", "email": "late@example.org", "password": PASSWORD}
    client.patch(f"{SA}/settings", headers=owner, json={"registration": "invitation_only"})
    assert client.post(f"{API}/auth/register", json=body).status_code == 403
    r = client.post(f"{API}/auth/register", json={**body, "family_code": "MCK-8294"})
    assert r.status_code == 202  # joining a family by its code still works
    client.patch(f"{SA}/settings", headers=owner, json={"registration": "closed"})
    assert client.post(f"{API}/auth/register", json={**body, "email": "other@example.org", "family_code": "MCK-8294"}).status_code == 403
    assert client.get(f"{API}/platform/status").json()["registration"] == "closed"


def test_turned_off_languages_cannot_be_chosen(client, auth, owner):
    client.patch(f"{SA}/settings", headers=owner, json={"languages": ["en", "rw"]})
    prefs = client.get(f"{API}/me/preferences", headers=auth("anna")).json()
    assert client.put(f"{API}/me/preferences", headers=auth("anna"), json={**prefs, "lang": "fr"}).status_code == 422
    assert client.put(f"{API}/me/preferences", headers=auth("anna"), json={**prefs, "lang": "rw"}).status_code == 200


def test_announcements_lifecycle(client, auth, owner):
    anna = auth("anna")
    r = client.post(f"{SA}/announcements", headers=owner, json={"title": "New feature", "body": "Albums can be shared.", "kind": "feature"})
    assert r.status_code == 201 and r.json()["status"] == "draft"
    aid = r.json()["id"]
    assert client.get(f"{API}/announcements", headers=anna).json() == []  # drafts are private
    assert client.patch(f"{SA}/announcements/{aid}", headers=owner, json={"title": "New: shared albums"}).json()["title"] == "New: shared albums"
    assert client.post(f"{SA}/announcements/{aid}/publish", headers=owner).json()["status"] == "live"
    [live] = client.get(f"{API}/announcements", headers=anna).json()
    assert live["title"] == "New: shared albums" and live["kind"] == "feature"
    assert client.post(f"{SA}/announcements/{aid}/publish", headers=owner).status_code == 422
    assert client.post(f"{SA}/announcements/{aid}/archive", headers=owner).json()["status"] == "archived"
    assert client.get(f"{API}/announcements", headers=anna).json() == []
    assert client.patch(f"{SA}/announcements/{aid}", headers=owner, json={"title": "x"}).status_code == 422
    assert [e.action for e in events() if e.resource_type == "announcement"] == \
        ["announcement.create", "announcement.update", "announcement.publish", "announcement.archive"]


def test_scheduled_announcements_wait_for_their_time(client, auth, owner):
    later = (now() + timedelta(days=2)).isoformat()
    aid = client.post(f"{SA}/announcements", headers=owner, json={"title": "Maintenance", "body": "Saturday", "kind": "maintenance",
                                                                "starts_at": later}).json()["id"]
    assert client.post(f"{SA}/announcements/{aid}/publish", headers=owner).json()["status"] == "scheduled"
    assert client.get(f"{API}/announcements", headers=auth("anna")).json() == []
    r = client.post(f"{SA}/announcements", headers=owner, json={"title": "x", "body": "y", "starts_at": later, "ends_at": later})
    assert r.status_code == 422


def test_announcements_need_their_permission(client, appoint):
    other = appoint("michael", ["users.view"])
    assert client.post(f"{SA}/announcements", headers=other, json={"title": "x", "body": "y"}).status_code == 403


# ---------- dashboard and health ----------

def test_overview_counts_real_records(client, owner):
    o = client.get(f"{SA}/overview", headers=owner).json()
    total = db_do(lambda db: len(db.exec(select(User)).all()))
    assert o["stats"]["users_total"] == total and o["stats"]["platform_admins"] == 1 and o["stats"]["families_total"] == 1
    assert o["health"]["status"] == "ok" and o["recent_users"] and o["recent_logins"]
    client.post(f"{SA}/users/{uid('anna@example.com')}/suspend", headers=owner, json={"reason": "spam"})
    assert client.get(f"{SA}/overview", headers=owner).json()["stats"]["users_suspended"] == 1


def test_overview_hides_lists_the_administrator_may_not_see(client, appoint):
    dash = appoint("michael", ["dashboard.view"])
    o = client.get(f"{SA}/overview", headers=dash).json()
    assert o["stats"]["users_total"] > 0
    assert o["recent_users"] is None and o["recent_admin_activity"] is None and o["security_events"] is None


def test_trends_cover_each_day(client, owner):
    t = client.get(f"{SA}/trends", headers=owner, params={"days": 14}).json()
    assert len(t["series"]) == 14 and t["series"][-1]["date"] == now().date().isoformat()
    assert t["series"][-1]["logins"] >= 1 and sum(t["user_status"].values()) == db_do(lambda db: len(db.exec(select(User)).all()))
    assert client.get(f"{SA}/trends", headers=owner, params={"days": 3}).status_code == 422


def test_health_checks_for_real_and_hides_configuration(client, owner):
    from app.config import settings

    r = client.get(f"{SA}/health", headers=owner)
    body = r.json()
    assert body["status"] in ("ok", "degraded") and body["last_successful_check"] and body["version"]
    assert {c["name"]: c["status"] for c in body["checks"]}["database"] == "ok"
    for secret in (settings.secret_key, settings.database_url):
        assert secret not in r.text


def test_no_response_leaks_password_hashes(client, owner):
    for method, route in ROUTES:
        if method == "GET" and "{" not in route:
            text = client.get(route, headers=owner).text
            assert "argon2" not in text and "password_hash" not in text and "token_hash" not in text, route


@pytest.mark.parametrize("sort", ["newest", "oldest", "name", "last_login"])
def test_every_user_sort_works(client, owner, sort):
    assert client.get(f"{SA}/users", headers=owner, params={"sort": sort}).json()["total"] > 0


@pytest.mark.parametrize("sort", ["newest", "oldest", "name", "members"])
def test_every_family_sort_works(client, owner, sort):
    new_family(client)
    items = client.get(f"{SA}/families", headers=owner, params={"sort": sort}).json()["items"]
    assert len(items) == 2
    if sort == "members":
        assert items[0]["members"] >= items[1]["members"]


def test_one_end_of_a_schedule_can_be_removed(client, owner):
    later, after = (now() + timedelta(days=1)).isoformat(), (now() + timedelta(days=3)).isoformat()
    aid = client.post(f"{SA}/announcements", headers=owner, json={"title": "t", "body": "b", "starts_at": later, "ends_at": after}).json()["id"]
    r = client.patch(f"{SA}/announcements/{aid}", headers=owner, json={"starts_at": None}).json()
    assert r["starts_at"] is None and r["ends_at"] is not None
    r = client.patch(f"{SA}/announcements/{aid}", headers=owner, json={"title": "t2"}).json()
    assert r["ends_at"] is not None  # fields left out are kept
