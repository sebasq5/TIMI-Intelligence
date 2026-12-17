"""Personal UI state, separate from financial and scientific storage."""
import json
import sqlite3
from contextlib import closing


class PersonalUI:
    def __init__(self, path):
        self.path = path
        path.touch(mode=0o600, exist_ok=True)
        with closing(sqlite3.connect(path)) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise RuntimeError("Unsupported UI database")
            if version < 1:
                if path.stat().st_size:
                    backup = path.with_suffix(".v0.bak")
                    backup.touch(mode=0o600, exist_ok=False)
                    with closing(sqlite3.connect(backup)) as target:
                        db.backup(target)
                db.executescript("""
                    BEGIN;
                    CREATE TABLE ui(owner TEXT, key TEXT, value TEXT, PRIMARY KEY(owner,key));
                    PRAGMA user_version=1;
                    COMMIT;
                """)

    def read(self, owner):
        with closing(sqlite3.connect(self.path)) as db:
            return {key: json.loads(value) for key, value in
                    db.execute("SELECT key,value FROM ui WHERE owner=?", (owner,))}

    def save(self, owner, key, value):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO ui VALUES (?,?,?)", (owner,key,json.dumps(value)))

    def clear_operation_times(self, owner):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM ui WHERE owner=? AND key='operation_times'", (owner,))

    def clear_habits(self, owner):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM ui WHERE owner=? AND key='habits'", (owner,))

    def clear_history(self, owner):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM ui WHERE owner=? AND key='history'", (owner,))


def statement_accounts(path, owner, records):
    """Only enrich audited rows. Never infer an account for a Gmail notice."""
    if not any(row["id"].startswith("pdf:") for row in records):
        return records
    with closing(sqlite3.connect(path)) as db:
        accounts = {f"pdf:{i}": account for i, account in db.execute(
            "SELECT id,masked_account FROM statement_movements WHERE owner_id=?", (owner,)
        )}
    return [dict(row, account=accounts.get(row["id"])) for row in records]


def valid_preferences(key, value):
    if not isinstance(value, dict):
        return False
    if key == "profile":
        goals = value.get("goals", [])
        routine = value.get("university_break")
        if routine is not None:
            import datetime
            try:
                start = datetime.time.fromisoformat(routine["start"])
                end = datetime.time.fromisoformat(routine["end"])
                days = routine["weekdays"]
                if not isinstance(routine, dict) or not isinstance(days, list) or not days or len(days) > 7 or not all(type(d) is int and 0 <= d <= 6 for d in days) or start >= end or start.tzinfo or end.tzinfo:
                    return False
            except (TypeError, ValueError, KeyError):
                return False
        return (isinstance(value.get("name", ""), str) and len(value.get("name", "")) <= 36
                and type(value.get("step", 0)) is int and 0 <= value.get("step", 0) <= 5
                and type(value.get("done", False)) is bool and isinstance(goals, list)
                and all(isinstance(g, str) for g in goals))
    if key != "history":
        return False
    if not value:
        return True
    threads = value.get("threads")
    if not isinstance(threads, list):
        return False
    for thread in threads:
        if not isinstance(thread, dict) or not isinstance(thread.get("id"), str):
            return False
        if not isinstance(thread.get("turns"), list):
            return False
        for turn in thread["turns"]:
            if not isinstance(turn, dict) or not all(isinstance(turn.get(k), str) for k in ("question","text")):
                return False
            chart = turn.get("chart", [])
            if not isinstance(chart, list) or not all(
                isinstance(pair, list) and len(pair)==2 and isinstance(pair[0], str)
                and type(pair[1]) is int for pair in chart
            ):
                return False
    return any(t["id"] == value.get("active") for t in threads)
