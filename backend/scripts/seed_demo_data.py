"""Seed Acme Corp (+ a second tenant for isolation tests) with demo users, groups and documents.

    DEMO_USER_PASSWORD='<12+ chars, mixed case + digit>' python scripts/seed_demo_data.py

Idempotent. The demo password is taken from the environment and is never stored in code.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.logging import configure_logging  # noqa: E402
from app.db.session import session_scope  # noqa: E402
from app.demo import data  # noqa: E402
from app.demo.seed import demo_password, seed_demo  # noqa: E402


def main() -> None:
    configure_logging("WARNING")
    pw = demo_password()
    with session_scope() as db:
        acme, globex = seed_demo(db, password=pw)
    print(
        f"Seeded {data.ORG_NAME}: {len(acme.user_ids)} users, {len(acme.group_ids)} groups, "
        f"{len(acme.doc_ids)} documents"
    )
    print(f"Seeded {data.OTHER_ORG_NAME} (isolation tenant): {len(globex.doc_ids)} document")
    print("Demo logins (password = $DEMO_USER_PASSWORD):")
    for email, (_, roles, groups) in {**data.USERS, **data.OTHER_USERS}.items():
        print(f"  {email:24s} roles={','.join(roles):22s} groups={','.join(groups)}")


if __name__ == "__main__":
    main()
