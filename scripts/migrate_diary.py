"""Copy one diary account from a verified FitBuds SQLite backup to hosted Supabase.

The backup is opened read-only. The default run is a local trial that touches
nothing remote. Remote runs need the hosted server environment (DATABASE_URL,
SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, SUPABASE_SERVICE_ROLE_KEY).

  1. List the accounts in the backup:
       python -m scripts.migrate_diary BACKUP --list-accounts

  2. Local trial (default). Imports twice into an in-memory copy of the schema
     and prints the plan checksum:
       python -m scripts.migrate_diary BACKUP --source-user OLD_ID --target SUPABASE_ID

  3. Remote rehearsal. Runs every check and write against Supabase inside one
     transaction, then rolls back:
       python -m scripts.migrate_diary BACKUP --source-user OLD_ID --target SUPABASE_ID \\
           --target-email you@example.com --rehearse

  4. Apply. Same transaction, committed only if every verification passes:
       python -m scripts.migrate_diary BACKUP --source-user OLD_ID --target SUPABASE_ID \\
           --target-email you@example.com --apply --expect-plan CHECKSUM

Remote writes run as the restricted tracker_api role with tracker.uid set to the
target account, so row-level security confines them to that account. A retry
of a committed migration inserts nothing. If the destination account already
holds different data, the run stops before writing anything.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import struct
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from api.food import KEYS, ROOT

# Parents precede dependent rows. Credentials, add-on tokens and purchase
# entitlements need separate provisioning and are not part of the diary.
USER_TABLES = (
    "profiles",
    "user_portions",
    "labels",
    "cooks",
    "scans",
    "fingerprints",
    "diary_entries",
    "saved_meals",
    "saved_meal_items",
    "favorites",
    "weight_logs",
    "exercise_entries",
    "water_logs",
    "water_additions",
    "addon_records",
    "health_daily",
)
NOT_MIGRATED = ("health_secrets", "app_tokens", "app_access")
# Shared catalog caches: copy only the rows this diary refers to.
SHARED = (("off_cache", "off-", "barcode"), ("catalog_cache", "ext-", "id"))
# The profile api.main.context() creates on a first signed-in request.
# tests/test_migrate_diary.py checks it against api.main.DEFAULT.
DEFAULT_PROFILE = {
    "body": None,
    "targets": None,
    "diet": "vegetarian",
    "allergies": [],
    "hide_numbers": False,
    "share_photos": False,
    "memory": False,
    "chai_milk": True,
    "chai_sugar": True,
    "onboarded": False,
}
# Destination columns that need an explicit cast from text (remote only).
CASTS = {("fingerprints", "embedding"): "vector"}
NAME = re.compile(r"^[a-z_][a-z0-9_]*$")


class MigrationError(Exception):
    """A check failed. Nothing was committed."""


class _Rollback(Exception):
    """Ends a rehearsal after every check has passed."""


@dataclass
class Table:
    name: str
    columns: list
    key: list
    rows: list
    shared: bool = False


# ---------------------------------------------------------------- source side


def open_backup(path: Path) -> sqlite3.Connection:
    source = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    source.row_factory = sqlite3.Row
    if source.execute("pragma integrity_check").fetchone()[0] != "ok":
        source.close()
        raise MigrationError("The backup failed the SQLite integrity check.")
    return source


def table_info(source, table):
    info = source.execute(f"pragma table_info({table})").fetchall()
    columns = [r["name"] for r in info]
    for column in columns:
        if not NAME.match(column):
            raise MigrationError(f"Unexpected column name in {table}.")
    key = [r["name"] for r in sorted((r for r in info if r["pk"]), key=lambda r: r["pk"])]
    return columns, key


def accounts(source):
    found = {}
    for r in source.execute("select user_id from profiles"):
        found[r["user_id"]] = {"profile": True, "entries": 0, "dates": 0}
    for r in source.execute(
        "select user_id, count(*) as n, count(distinct date) as d "
        "from diary_entries group by user_id"
    ):
        found.setdefault(r["user_id"], {"profile": False}).update(entries=r["n"], dates=r["d"])
    return sorted(found.items(), key=lambda kv: (-kv[1]["entries"], kv[0]))


def collect(source, owner, target):
    """Read the selected account and return (plan, catalog food IDs to check)."""
    if not source.execute("select 1 from profiles where user_id=?", (owner,)).fetchone():
        raise MigrationError("The selected source account has no profile. Check --source-user.")
    plan, refs = [], set()
    for table in USER_TABLES:
        columns, key = table_info(source, table)
        if not columns:
            continue  # An older backup without this add-on table.
        order = ",".join(key)
        rows = [
            dict(r)
            for r in source.execute(
                f"select * from {table} where user_id=? order by {order}", (owner,)
            )
        ]
        for row in rows:
            if row.get("photo_ref"):
                raise MigrationError(
                    "A scan has a stored photo. Photos need a separate private storage migration."
                )
            for column, value in row.items():
                if column != "user_id" and isinstance(value, str) and owner in value:
                    raise MigrationError(
                        f"{table}.{column} contains the source account ID, which this script "
                        "would not rewrite."
                    )
            if row.get("food_id"):
                refs.add(row["food_id"])
            if table == "saved_meal_items":
                food = json.loads(row["data"]).get("food_id")
                if food:
                    refs.add(food)
            row["user_id"] = target
        plan.append(Table(table, columns, key, rows))

    diary = next((t for t in plan if t.name == "diary_entries"), None)
    if diary is None or not diary.rows:
        raise MigrationError("The selected account has no diary entries. Check --source-user.")

    for table, prefix, column in SHARED:
        wanted = sorted(
            {ref if column == "id" else ref[len(prefix):] for ref in refs if ref.startswith(prefix)}
        )
        if not wanted:
            continue
        columns, _ = table_info(source, table)
        if not columns:
            raise MigrationError(f"The backup has no {table}, but the diary refers to it.")
        rows = []
        for ref in wanted:
            row = source.execute(f"select * from {table} where {column}=?", (ref,)).fetchone()
            if row is None:
                raise MigrationError(f"A food this diary uses is missing from {table} in the backup.")
            rows.append(dict(row))
        plan.insert(0, Table(table, columns, [column], rows, shared=True))

    owned = {t.name: t.rows for t in plan}
    labels = {r["barcode"] for r in owned.get("labels", [])}
    cooks = {r["id"] for r in owned.get("cooks", [])}
    for ref in refs:
        if ref.startswith("label-") and ref[6:] not in labels:
            raise MigrationError("A diary entry refers to a package label this account doesn't have.")
        if ref.startswith("cook-") and ref[5:] not in cooks:
            raise MigrationError("A diary entry refers to a cook this account doesn't have.")
    catalog = sorted(r for r in refs if not r.startswith(("label-", "cook-", "off-", "ext-")))
    return plan, catalog


def skipped(source, owner):
    out = {}
    for table in NOT_MIGRATED:
        columns, _ = table_info(source, table)
        if "user_id" in columns:
            n = source.execute(
                f"select count(*) as n from {table} where user_id=?", (owner,)
            ).fetchone()["n"]
            if n:
                out[table] = n
    return out


def digest(plan):
    body = [
        {
            "table": t.name,
            "columns": t.columns,
            "key": t.key,
            "rows": [[r[c] for c in t.columns] for r in t.rows],
        }
        for t in plan
    ]
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()


# ------------------------------------------------------------- comparisons


def f32(x):
    """PostgreSQL `real` is a 4-byte float. Compare at that precision."""
    return struct.unpack("f", struct.pack("f", x))[0]


def _vector(v):
    if isinstance(v, str) and v.startswith("["):
        v = json.loads(v)
    if isinstance(v, (list, tuple)):
        return [f32(float(x)) for x in v]
    return v


def same_value(a, b, column):
    if column == "embedding":
        return _vector(a) == _vector(b)
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, float) or isinstance(b, float):
        numbers = isinstance(a, (int, float)) and isinstance(b, (int, float))
        return numbers and (a == b or f32(a) == f32(b))
    return a == b


def same_row(a, b, columns):
    return all(same_value(a[c], b[c], c) for c in columns)


def pristine(row):
    """True for an untouched profile made by a first sign-in (onboarding aside)."""
    try:
        data = json.loads(row["data"])
    except (TypeError, ValueError):
        return False
    if not isinstance(data, dict):
        return False

    def strip(d):
        return {k: v for k, v in d.items() if k != "onboarded"}

    return strip(data) == strip(DEFAULT_PROFILE)


def totals(rows):
    days = {}
    for row in rows:
        days.setdefault(row["date"], []).append(json.loads(row["data"]))
    return {
        day: {
            n: None
            if any(e["nutrients"][n] is None for e in entries)
            else round(sum(e["nutrients"][n] for e in entries), 3)
            for n in KEYS
        }
        for day, entries in days.items()
    }


# ---------------------------------------------------------- destination side


def keyof(t, row):
    return tuple(row[c] for c in t.key)


def rows_where(run, table, where, args):
    return [dict(r) for r in run(f"select * from {table} where {where}", tuple(args)).fetchall()]


def by_key(run, t, key):
    return rows_where(run, t.name, " and ".join(f"{c}=?" for c in t.key), key)


def check_columns(run, t):
    try:
        cursor = run(f"select * from {t.name} where 1=0")
    except Exception as e:  # noqa: BLE001 - reported, then the transaction rolls back
        raise MigrationError(f"The destination table {t.name} is not readable ({type(e).__name__}).") from None
    if {d[0] for d in cursor.description} != set(t.columns):
        raise MigrationError(f"{t.name} has different columns in the backup and the destination.")


def food_finder(run):
    def find(ids):
        found = set()
        for i in range(0, len(ids), 200):
            chunk = ids[i : i + 200]
            marks = ",".join("?" for _ in chunk)
            found |= {r["id"] for r in run(f"select id from foods where id in ({marks})", tuple(chunk)).fetchall()}
        return found

    return find


def insert(run, t, row, remote):
    marks = ",".join(
        f"cast(? as {CASTS[t.name, c]})" if remote and (t.name, c) in CASTS else "?"
        for c in t.columns
    )
    run(
        f"insert into {t.name} ({','.join(t.columns)}) values ({marks}) on conflict do nothing",
        tuple(row[c] for c in t.columns),
    )


def verify(run, plan, target):
    for t in plan:
        if t.shared:
            for row in t.rows:
                if not by_key(run, t, keyof(t, row)):
                    raise MigrationError(f"Verification failed: a referenced {t.name} row is missing.")
            continue
        got = {keyof(t, r): r for r in rows_where(run, t.name, "user_id=?", (target,))}
        want = {keyof(t, r): r for r in t.rows}
        if got.keys() != want.keys() or not all(same_row(got[k], want[k], t.columns) for k in want):
            raise MigrationError(f"Verification failed: {t.name} differs from the backup.")
    want_rows = next(t.rows for t in plan if t.name == "diary_entries")
    got_rows = rows_where(run, "diary_entries", "user_id=?", (target,))
    if len(got_rows) != len(want_rows) or totals(got_rows) != totals(want_rows):
        raise MigrationError("Verification failed: diary count or daily nutrition totals differ.")
    return len(totals(want_rows))


def migrate(run, plan, target, find_foods, catalog, *, remote=False):
    """Check, copy and verify. Raises MigrationError before or after writing; the
    caller's transaction then rolls back."""
    for t in plan:
        check_columns(run, t)

    missing = sorted(set(catalog) - find_foods(catalog))
    if missing:
        shown = ", ".join(missing[:10]) + (" …" if len(missing) > 10 else "")
        raise MigrationError(
            f"{len(missing)} food(s) used by this diary are not in the destination food catalog "
            f"({shown}). Seed the hosted catalog, then retry."
        )

    users = [t for t in plan if not t.shared]
    before = {t.name: rows_where(run, t.name, "user_id=?", (target,)) for t in users}
    replace_profile, conflicts = False, set()
    others_empty = not any(rows for name, rows in before.items() if name != "profiles")
    for t in users:
        expected = {keyof(t, r): r for r in t.rows}
        for row in before[t.name]:
            want = expected.get(keyof(t, row))
            if want is not None and same_row(row, want, t.columns):
                continue
            if t.name == "profiles" and pristine(row) and others_empty:
                replace_profile = True
                continue
            conflicts.add(t.name)
    if conflicts:
        raise MigrationError(
            "The destination account already has different data in "
            + ", ".join(sorted(conflicts))
            + ". Nothing was written. If the app was used with this account after a "
            "migration, that is expected: compare before deciding what to keep."
        )

    report = {"inserted": {}, "present": {}, "profile_replaced": replace_profile, "caches_kept": []}
    for t in plan:
        present = {keyof(t, r) for r in before.get(t.name, [])}
        added = kept = 0
        for row in t.rows:
            key = keyof(t, row)
            if t.shared:
                found = by_key(run, t, key)
                if found:
                    kept += 1
                    if not same_row(found[0], row, t.columns):
                        report["caches_kept"].append(t.name)
                    continue
            elif key in present:
                if t.name == "profiles" and replace_profile:
                    run("update profiles set data=? where user_id=?", (row["data"], target))
                    added += 1
                else:
                    kept += 1
                continue
            insert(run, t, row, remote)
            added += 1
        report["inserted"][t.name] = added
        report["present"][t.name] = kept
    report["days"] = verify(run, plan, target)
    return report


def open_trial():
    trial = sqlite3.connect(":memory:")
    trial.row_factory = sqlite3.Row
    trial.execute("pragma foreign_keys=on")
    trial.executescript((ROOT / "api/schema.sql").read_text().replace("VECTOR_TYPE", "text"))
    return trial


def run_trial(plan, target, catalog, source):
    find = food_finder(source.execute)
    with closing(open_trial()) as trial:
        first = migrate(trial.execute, plan, target, find, catalog)
        second = migrate(trial.execute, plan, target, find, catalog)
    if any(second["inserted"].values()):
        raise MigrationError("A retry would insert rows again. The import is not idempotent.")
    return first


def confirm_user(db, target, email):
    import httpx

    try:
        r = httpx.get(
            db.SUPA + "/auth/v1/admin/users/" + target,
            headers={"apikey": db.SERVICE, "Authorization": "Bearer " + db.SERVICE},
            timeout=10,
        )
    except httpx.RequestError:
        raise MigrationError("Couldn't reach Supabase Auth to confirm the target user.") from None
    if r.status_code == 404:
        raise MigrationError("No Supabase Auth user has the --target ID.")
    if r.status_code != 200:
        raise MigrationError(f"The Supabase Auth admin lookup failed (HTTP {r.status_code}).")
    body = r.json()
    user = body.get("user", body) if isinstance(body, dict) else {}
    if user.get("id") != target:
        raise MigrationError("Supabase Auth returned a different user than --target.")
    if (user.get("email") or "").strip().casefold() != email.strip().casefold():
        raise MigrationError("The --target user's email doesn't match --target-email.")


def run_remote(plan, target, catalog, email, commit):
    from api import db

    if db.LOCAL:
        raise MigrationError("Set the hosted DATABASE_URL and Supabase server settings first.")
    confirm_user(db, target, email)
    try:
        with db.transaction(target) as dest:
            run = dest.sql
            run("set local lock_timeout = '15s'")
            run("set local statement_timeout = '120s'")
            # The same per-account lock the API takes, so app requests for this
            # account wait until the migration commits or rolls back.
            run("select pg_advisory_xact_lock(hashtextextended(?,0))", (target,))
            if run("select 1 from deletion_requests where user_id=?", (target,)).fetchone():
                raise MigrationError("The target account has a pending deletion request.")
            report = migrate(run, plan, target, food_finder(run), catalog, remote=True)
            if not commit:
                raise _Rollback(report)
        return report, True
    except _Rollback as done:
        return done.args[0], False


# ---------------------------------------------------------------- interface


def short(uid):
    return uid[:8] + "…"


def show_plan(plan, src, dst, plan_id, catalog, left_out):
    print(f"Source account {short(src)}  ->  Supabase user {short(dst)}")
    for t in plan:
        if t.rows:
            label = " (shared cache, referenced rows only)" if t.shared else ""
            print(f"  {t.name:<18}{len(t.rows):>5} rows{label}")
    print(f"  catalog foods to check in destination: {len(catalog)}")
    if left_out:
        print(
            "  not migrated (set up separately): "
            + ", ".join(f"{k} {v}" for k, v in sorted(left_out.items()))
        )
    print(f"Plan checksum: {plan_id}")


def show_report(report):
    added = {k: v for k, v in report["inserted"].items() if v}
    print("  written: " + (", ".join(f"{k} {v}" for k, v in added.items()) or "nothing (already migrated)"))
    if report["profile_replaced"]:
        print("  replaced the empty default profile made by a first sign-in")
    if report["caches_kept"]:
        print(
            "  note: kept the destination's newer copy of "
            + ", ".join(sorted(set(report["caches_kept"])))
            + " rows (diary entries keep their own nutrition snapshot)"
        )


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n")[0],
        epilog=__doc__.split("\n", 2)[2],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("backup", type=Path, help="verified SQLite backup, opened read-only")
    parser.add_argument("--list-accounts", action="store_true", help="list accounts and exit")
    parser.add_argument("--source-user", type=UUID, help="account ID in the backup")
    parser.add_argument("--target", type=UUID, help="verified Supabase Auth user ID")
    parser.add_argument("--target-email", help="email of the --target user, confirmed remotely")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--rehearse", action="store_true", help="run against Supabase, then roll back")
    mode.add_argument("--apply", action="store_true", help="commit to the configured Supabase project")
    parser.add_argument("--expect-plan", help="plan checksum from the local trial; required with --apply")
    args = parser.parse_args(argv)

    if not args.backup.is_file():
        parser.error("The backup file doesn't exist.")
    remote = args.rehearse or args.apply
    if not args.list_accounts:
        if args.source_user is None or args.target is None:
            parser.error("--source-user and --target are required.")
        if args.source_user == args.target:
            parser.error("--target must be the Supabase user ID, not the local account ID.")
        if remote and not args.target_email:
            parser.error("--rehearse and --apply require --target-email.")
        if args.apply and not args.expect_plan:
            parser.error("--apply requires --expect-plan from a passing local trial.")

    try:
        with closing(open_backup(args.backup)) as source:
            if args.list_accounts:
                print("Accounts in this backup (most diary entries first):")
                for uid, a in accounts(source):
                    print(
                        f"  {uid}  {a.get('entries', 0)} diary entries over {a.get('dates', 0)} "
                        f"dates  profile: {'yes' if a.get('profile') else 'no'}"
                    )
                return 0
            src, dst = str(args.source_user), str(args.target)
            plan, catalog = collect(source, src, dst)
            plan_id = digest(plan)
            show_plan(plan, src, dst, plan_id, catalog, skipped(source, src))
            if args.expect_plan and args.expect_plan.strip().removeprefix("sha256:") != plan_id:
                raise MigrationError("The plan checksum differs from --expect-plan. Rerun the local trial.")
            if not remote:
                report = run_trial(plan, dst, catalog, source)
                show_report(report)
                print(
                    "Local trial passed twice; the retry wrote nothing. Verified exact rows and "
                    f"daily nutrition totals across {report['days']} days."
                )
                print("Catalog foods were checked against the backup. --rehearse checks Supabase.")
                return 0
        report, committed = run_remote(plan, dst, catalog, args.target_email, args.apply)
    except MigrationError as e:
        print("Stopped: " + str(e), file=sys.stderr)
        print("Nothing was committed.", file=sys.stderr)
        return 2
    show_report(report)
    print(
        ("Committed" if committed else "Rehearsal passed and was rolled back")
        + f". Verified exact rows and daily nutrition totals across {report['days']} days."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
