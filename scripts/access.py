"""Grant or revoke a FitBuds entitlement using the operator's database connection."""

import argparse
from datetime import date, datetime, time, timezone
from uuid import UUID
from api import db


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("user_id", type=UUID)
    parser.add_argument("tier", choices=["free", "premium", "plus"])
    parser.add_argument("--until", type=date.fromisoformat, help="Exclusive expiry date in UTC")
    a = parser.parse_args()
    expiry = (
        int(datetime.combine(a.until, time(), timezone.utc).timestamp()) if a.until else None
    )
    with db.transaction() as c:
        if not c.one("select user_id from profiles where user_id=?", (str(a.user_id),)):
            parser.error("Open the diary once before granting access.")
        c.sql(
            "insert into app_access values (?,?,?) on conflict(user_id) do update set tier=excluded.tier,expires=excluded.expires",
            (str(a.user_id), a.tier, expiry),
        )


if __name__ == "__main__":
    main()
