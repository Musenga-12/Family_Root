"""Make an existing account the platform's original owner (System Administration, with every permission).

This is the only way to create the owner or hand ownership to someone else: the API, the web app, registration and
email addresses can't. Whoever runs it needs this server's database settings (backend/.env, or the environment on
Render: Shell), which is the proof of authority. It is recorded in the audit log.

The account must already exist (create it in the app first, with Create account) and be able to sign in.
By default it only shows what it would do. Run from backend/:

    .venv\\Scripts\\python scripts/provision_owner.py owner@yourdomain.org            # preview
    .venv\\Scripts\\python scripts/provision_owner.py owner@yourdomain.org --apply    # make them the owner
    .venv\\Scripts\\python scripts/provision_owner.py new@yourdomain.org --transfer --apply
        # hand ownership over; the previous owner stays an administrator with every permission except being the owner

Running it again for the current owner is harmless (and restores them if their access was ever changed).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.engine import make_url  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from app.config import settings  # noqa: E402
from app.db import create_db, engine  # noqa: E402
from app.models import PlatformAdmin, User  # noqa: E402
from app.platform import ProvisionError, provision_owner  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("email", help="the email address of the account that becomes the owner")
    p.add_argument("--transfer", action="store_true", help="hand ownership over from the current owner")
    p.add_argument("--apply", action="store_true", help="make the change (without it, only a preview)")
    args = p.parse_args(argv)

    url = make_url(settings.database_url)
    print(f"Database: {url.get_backend_name()} on {url.host or url.database}")
    create_db()  # SQLite: brings the tables up to date. A database server: only checks it is at the latest migration.
    with Session(engine) as db:
        user = db.exec(select(User).where(User.email == args.email.strip().lower())).first()
        owner = db.exec(select(PlatformAdmin).where(PlatformAdmin.is_owner == True)).first()  # noqa: E712
        current = db.get(User, owner.user_id) if owner else None
        print(f"Current owner: {f'user {current.id} ({current.name})' if current else 'none'}")
        print(f"Account for {args.email}: {f'user {user.id} ({user.name})' if user else 'not found'}")
        if not args.apply:
            print("Preview only. Add --apply to make the change.")
            return 0
        try:
            admin = provision_owner(db, args.email, transfer=args.transfer)
        except ProvisionError as e:
            print(f"Not changed: {e}", file=sys.stderr)
            return 1
        print(f"Done: user {admin.user_id} is the platform owner. They sign in as usual and open System Administration "
              "from their account menu (or #/system-admin).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
