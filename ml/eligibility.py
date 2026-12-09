"""Verify current shared-scan consent before a private export or a training pass."""

import hashlib
import json
from uuid import UUID

from api import db


def shared_record(row):
    from api.recognition import storage

    if row["source"] != "shared_scan":
        return None
    if db.LOCAL:
        raise ValueError("Local demonstration scans are ineligible.")
    uid, sid = str(UUID(row["contributor_id"])), str(UUID(row["scan_id"]))
    with db.transaction(uid) as con:
        scan = con.one(
            "select s.data,s.photo_ref,p.data as profile from scans s join profiles p on p.user_id=s.user_id where s.user_id=? and s.id=? for update of p",
            (uid, sid),
        )
        if not scan or not json.loads(scan["profile"])["share_photos"] or not scan["photo_ref"]:
            raise ValueError("Shared scan withdrawn or absent.")
        data = json.loads(scan["data"])
        if data["fixture"] or data.get("chosen") != row["label"] or data["route"] == "nonfood":
            raise ValueError("Ineligible feedback or synthetic scan.")
        if row.get("decision") == "corrected" and not data.get("corrected"):
            raise ValueError("Invalid correction flag.")
        blob = storage("GET", scan["photo_ref"])
        if row.get("sha256") and hashlib.sha256(blob).hexdigest() != row["sha256"]:
            raise ValueError("Shared image differs from source.")
        return blob


def recheck(rows):
    for r in rows:
        if r["source"] == "shared_scan":
            shared_record(r)
