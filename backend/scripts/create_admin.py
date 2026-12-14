"""Create (or promote) an organization administrator.

    ADMIN_PASSWORD='...' python scripts/create_admin.py --email you@corp.com --name "You" --org "Corp"

The password is read from the ADMIN_PASSWORD env var (never from argv, so it stays out of shell history).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from app.db.models import Organization, User  # noqa: E402
from app.db.session import session_scope, set_tenant  # noqa: E402
from app.schemas.auth import RegisterRequest, slugify  # noqa: E402
from app.services import auth_service  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--name", required=True)
    ap.add_argument("--org", required=True, help="organization name (created if missing)")
    args = ap.parse_args()
    password = os.environ.get("ADMIN_PASSWORD", "")
    req = RegisterRequest(
        email=args.email, password=password or "x", full_name=args.name, organization_name=args.org
    )  # validates email + password strength
    with session_scope() as db:
        org = db.scalar(select(Organization).where(Organization.slug == slugify(args.org)))
        if org is None:
            user = auth_service.register_organization(
                db,
                email=req.email,
                password=req.password,
                full_name=req.full_name,
                organization_name=req.organization_name,
            )
            print(f"Created organization '{args.org}' and admin {user.email}")
            return
        set_tenant(db, org.id)
        if db.scalar(select(User.id).where(User.email == req.email)):
            raise SystemExit("A user with that email already exists")
        user = auth_service.create_user(
            db,
            organization_id=org.id,
            email=req.email,
            password=req.password,
            full_name=req.full_name,
            roles=["admin", "employee"],
        )
        print(f"Created admin {user.email} in existing organization '{org.name}'")


if __name__ == "__main__":
    main()
