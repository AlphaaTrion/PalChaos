"""Local PalChaos rules, durable queue, and single-flight bridge worker."""

from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time
import uuid

if __package__:
    from .bridge_io import publish, read_status
    from . import setup, starter_rules, twitch_eventsub
else:
    from bridge_io import publish, read_status
    import twitch_eventsub
    import starter_rules
    import setup

LEGACY_EFFECT = "spawn_test_lamball"
READ_HEARTBEAT = object()
DEFAULTS = {"queue_limit": 50, "ttl": 120, "global_gap": 30,
            "effect_gap": 3, "spawn_limit": starter_rules.MAX_GROUP, "spawn_window": 60}
EVENT_TYPES = {"bits", "subscription", "gift", "reward", "donation"}


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            provider TEXT, id TEXT, payload TEXT, received INTEGER, reason TEXT,
            PRIMARY KEY (provider, id)
        );
        CREATE INDEX IF NOT EXISTS events_by_time ON events(provider, received);
        CREATE TABLE IF NOT EXISTS rules (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, provider TEXT, event_id TEXT, rule_id TEXT,
            effect TEXT, created INTEGER, expires INTEGER, state TEXT, reason TEXT,
            session TEXT, world TEXT, dispatched INTEGER
        );
        CREATE TABLE IF NOT EXISTS results (job_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS twitch_connection (
            id INTEGER PRIMARY KEY CHECK (id=1), client_id TEXT NOT NULL, broadcaster TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value INTEGER NOT NULL);
    """)
    with db:
        db.executemany("INSERT OR IGNORE INTO settings VALUES (?, ?)", DEFAULTS.items())
    db.execute("BEGIN IMMEDIATE")
    with db:
        columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
        if "params" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN params TEXT NOT NULL DEFAULT '{}'")
        if "spawn_cost" not in columns:
            db.execute("ALTER TABLE jobs ADD COLUMN spawn_cost INTEGER NOT NULL DEFAULT 1")
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.execute("UPDATE settings SET value=? WHERE key='spawn_limit' AND value=5",
                       (DEFAULTS["spawn_limit"],))
            db.execute("PRAGMA user_version=1")
        # Keep the shipped rule ID so event history and cooldowns stay linked.
        row = db.execute("SELECT payload FROM rules WHERE id='bits-100-lamball'").fetchone()
        if row:
            rule = json.loads(row["payload"])
            legacy_example = {"id": "bits-100-lamball", "type": "bits", "minimum": 100,
                              "cooldown": 3, "priority": 0,
                              "choices": [{"effect": LEGACY_EFFECT, "params": {}, "weight": 1}]}
            if rule == legacy_example:
                rule["choices"] = [starter_rules.SINGLE]
                db.execute("UPDATE rules SET payload=? WHERE id='bits-100-lamball'", (json.dumps(rule),))
        if db.execute("PRAGMA user_version").fetchone()[0] < 2:
            installed = False
            for rule in starter_rules.legacy_rules():
                current = validate_rule(rule)
                row = db.execute("SELECT payload FROM rules WHERE id=?", (rule["id"],)).fetchone()
                if not row:
                    continue
                installed = True
                shipped = [current]
                if rule["type"] == "subscription":
                    count = {"1000": 1, "2000": 2, "3000": 4}[rule["tier"]]
                    shipped.append(dict(current, choices=[starter_rules.choice(starter_rules.SPAWN, count=count)]))
                elif rule["id"] in ("starter-gift-2", "starter-gift-5"):
                    legacy = dict(current, pool="regular" if current["minimum"] == 2 else "good")
                    del legacy["choices"]
                    shipped.append(legacy)
                if json.loads(row["payload"]) in shipped:
                    db.execute("DELETE FROM rules WHERE id=?", (rule["id"],))
            if installed:
                _insert_starter(db)
            db.execute("PRAGMA user_version=2")
        if db.execute("PRAGMA user_version").fetchone()[0] < 3:
            db.execute("UPDATE settings SET value=? WHERE key='global_gap' AND value=3",
                       (DEFAULTS["global_gap"],))
            db.execute("PRAGMA user_version=3")
        if db.execute("PRAGMA user_version").fetchone()[0] < 4:
            # Upgrade only previously shipped defaults. Keep custom rules intact.
            previous = {10: starter_rules.choice(starter_rules.SPAWN, count=1, level_mode="bonus10"),
                        15: starter_rules.choice("instant_death"), 20: starter_rules.choice("remove_party_pal")}
            for rule in starter_rules.rules():
                if rule["type"] != "gift" or rule["minimum"] not in previous:
                    continue
                current = validate_rule(rule)
                row = db.execute("SELECT payload FROM rules WHERE id=?", (rule["id"],)).fetchone()
                if row and json.loads(row[0]) == dict(current, choices=[previous[rule["minimum"]]]):
                    db.execute("UPDATE rules SET payload=? WHERE id=?", (json.dumps(current), rule["id"]))
            db.execute("PRAGMA user_version=4")
    return db


def normalize(raw):
    if not isinstance(raw, dict):
        raise ValueError("Expected a JSON event object")
    event = {}
    for key in ("provider", "id", "type", "broadcaster_id", "actor", "tier", "reward_id"):
        value = raw.get(key)
        if value is None and key in {"actor", "tier", "reward_id"}:
            event[key] = None
        elif not isinstance(value, str) or not value.strip() or len(value) > 200:
            raise ValueError(f"Invalid event field {key}")
        else:
            event[key] = value.strip()
    if event["type"] == "subscription" and event["provider"] in ("twitch", "simulated_twitch"):
        uid = raw.get("user_id")
        if uid is not None and (not isinstance(uid, str) or not uid.isascii() or not uid.isdecimal()):
            raise ValueError("Invalid Twitch subscriber ID")
        event.update(user_id=uid, is_resub=raw.get("is_resub", False))
        if type(event["is_resub"]) is not bool or event["tier"] not in starter_rules.TIERS:
            raise ValueError("Invalid Twitch subscription")
        if event["is_resub"]:
            months = raw.get("cumulative_months")
            if not uid or type(months) is not int or months < 1:
                raise ValueError("Invalid Twitch resubscription")
            event["cumulative_months"] = months
    event["amount"] = raw.get("amount", 1)
    if type(event["amount"]) is not int or not 1 <= event["amount"] <= 1_000_000:
        raise ValueError("Invalid event amount")
    if event["type"] not in EVENT_TYPES or (event["type"] == "reward" and not event["reward_id"]):
        raise ValueError("Invalid event type or missing reward ID")
    return event


def validate_rule(rule):
    if not isinstance(rule, dict):
        raise ValueError("Expected a JSON rule object")
    for key in ("id", "type"):
        if not isinstance(rule.get(key), str) or not rule[key].strip():
            raise ValueError(f"Invalid rule field {key}")
    if rule["type"] not in EVENT_TYPES:
        raise ValueError("Unsupported rule event type")
    if type(rule.get("enabled", True)) is not bool or type(rule.get("stack", False)) is not bool:
        raise ValueError("enabled and stack must be boolean")
    for key, default, minimum in (("minimum", 1, 1), ("cooldown", 0, 0), ("priority", 0, -1000000)):
        value = rule.setdefault(key, default)
        if type(value) is not int or not minimum <= value <= 1_000_000:
            raise ValueError(f"Invalid {key}")
    if rule["type"] == "reward" and (
        not isinstance(rule.get("reward_id"), str) or not rule["reward_id"].strip()
    ):
        raise ValueError("Reward rules require an exact reward ID")
    if "tier" in rule and (rule["type"] != "subscription" or not isinstance(rule["tier"], str)
                           or rule["tier"] not in starter_rules.TIERS):
        raise ValueError("Expected a direct subscription tier of 1000, 2000, or 3000")
    if "pool" in rule:
        if ("choices" in rule or not isinstance(rule["pool"], str)
                or rule["pool"] not in starter_rules.POOLS):
            raise ValueError("Expected exactly one named Mystery pool or a list of choices")
        return rule
    choices = rule.get("choices")
    if not isinstance(choices, list) or not 1 <= len(choices) <= 50:
        raise ValueError("Expected 1 to 50 weighted choices")
    for choice in choices:
        if (not isinstance(choice, dict) or type(choice.get("weight")) is not int
                or not 1 <= choice["weight"] <= 10000):
            raise ValueError("Expected a weighted effect choice")
        effect, params = choice.get("effect"), choice.get("params", {})
        if not starter_rules.valid_effect(effect, params):
            raise ValueError("Unsupported effect or invalid effect parameters")
    return rule


def install_starter(db):
    with db:
        _insert_starter(db)


def _insert_starter(db):
    db.executemany("INSERT OR IGNORE INTO rules VALUES (?, ?)",
                       ((rule["id"], json.dumps(validate_rule(rule))) for rule in starter_rules.rules()))


def settings(db):
    return dict(db.execute("SELECT key,value FROM settings"))


def ingest(db, raw, heartbeat, *, rules=None, live_starter=False):
    event = normalize(raw)
    now = int(time.time())
    with db:
        inserted = db.execute("INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, ?)",
                              (event["provider"], event["id"], json.dumps(event), now, None))
        if not inserted.rowcount:
            return [], "duplicate_event"
        # A returning viewer may produce both a subscription and a chat notice
        # with distinct message IDs. Only pair opposite kinds with an existing job.
        if event.get("user_id") and db.execute("""
                SELECT 1 FROM events WHERE provider=? AND received BETWEEN ? AND ?
                AND reason='queued' AND json_extract(payload, '$.type')='subscription'
                AND json_extract(payload, '$.broadcaster_id')=?
                AND json_extract(payload, '$.user_id')=? AND json_extract(payload, '$.tier')=?
                AND json_extract(payload, '$.is_resub')=? LIMIT 1
                """, (event["provider"], now - 120, now, event["broadcaster_id"],
                      event["user_id"], event["tier"], not event["is_resub"])).fetchone():
            db.execute("UPDATE events SET reason='paired_subscription' WHERE provider=? AND id=?",
                       (event["provider"], event["id"]))
            return [], "paired_subscription"
        reason = "world_not_ready"
        jobs = []
        if heartbeat:
            config = settings(db)
            if rules is None:
                rules = [json.loads(row[0]) for row in db.execute("SELECT payload FROM rules")]
            matches = sorted((rule for rule in rules if rule.get("enabled", True)
                              and rule["type"] == event["type"]
                              and event["amount"] >= rule["minimum"]
                              and ("tier" not in rule or rule["tier"] == event["tier"])
                              and (rule["type"] != "reward" or rule["reward_id"] == event["reward_id"])),
                             key=lambda rule: (-rule["priority"], -rule["minimum"], rule["id"]))
            reason = "no_matching_rule"
            pending = db.execute("""
                SELECT count(*) FROM jobs WHERE state='dispatched' OR (state='queued' AND expires>?)
                """, (now,)).fetchone()[0]
            selected = matches[:1] + [rule for rule in matches[1:] if rule.get("stack", False)]
            for rule in selected:
                if event["provider"] == "twitch" and rule.get("starter") and not live_starter:
                    reason = "starter_pending_live_validation"
                    continue
                if pending + len(jobs) >= config["queue_limit"]:
                    reason = "queue_full"
                    break
                if rule["cooldown"] and db.execute("""
                        SELECT 1 FROM jobs WHERE rule_id=? AND
                        ((state='queued' AND expires>?) OR dispatched>?) LIMIT 1
                        """, (rule["id"], now, now - rule["cooldown"])).fetchone():
                    reason = "rule_cooldown"
                    continue
                choices = starter_rules.POOLS[rule["pool"]] if "pool" in rule else rule["choices"]
                ticket = secrets.randbelow(sum(choice["weight"] for choice in choices))
                for choice in choices:
                    ticket -= choice["weight"]
                    if ticket < 0:
                        break
                job_id = str(uuid.uuid4())
                effect, params = choice["effect"], choice.get("params", {})
                cost = params["count"] if effect == starter_rules.SPAWN else int(effect in ("spawn_lucky", "wanted", "player_defeat"))
                supported = effect in (starter_rules.SPAWN, starter_rules.STAMINA, starter_rules.STAT,
                                       starter_rules.WEAPON, starter_rules.SUPPLIES, starter_rules.SPHERE)
                supported |= effect in starter_rules.SPECIAL_EFFECTS and (live_starter or event["provider"] in ("simulated", "simulated_twitch"))
                state, outcome = ("queued", None) if supported else ("rejected", "effect_unverified")
                db.execute("""INSERT INTO jobs (id,provider,event_id,rule_id,effect,created,expires,state,
                               reason,session,world,params,spawn_cost) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                           (job_id, event["provider"], event["id"], rule["id"], choice["effect"], now,
                            now + config["ttl"], state, outcome, heartbeat["session_id"],
                            heartbeat["world_session_id"], json.dumps(params), cost))
                jobs.append(job_id)
        if jobs:
            reason = "queued" if db.execute(
                "SELECT 1 FROM jobs WHERE provider=? AND event_id=? AND state='queued'",
                (event["provider"], event["id"]),
            ).fetchone() else "effect_unverified"
        db.execute("UPDATE events SET reason=? WHERE provider=? AND id=?",
                   (reason, event["provider"], event["id"]))
        return jobs, reason


def ready_status(directory, previous=None):
    try:
        status = read_status(directory / "status.json", max_age=2)
        if status.get("ready") is True and all(
            isinstance(status.get(key), str) and status[key] for key in ("session_id", "world_session_id")
        ):
            return status
    except FileNotFoundError:
        if previous is not None and abs(time.time() - previous["heartbeat_at"]) <= 2:
            return previous
    except (ValueError, AttributeError):
        pass
    return None


def collect(db, directory):
    path = directory / "result.json"
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, PermissionError):
        return
    if not isinstance(result, dict):
        raise RuntimeError("Invalid result retained for inspection")
    job = db.execute("SELECT * FROM jobs WHERE id=?", (result.get("id"),)).fetchone()
    state = result.get("status")
    # A replacement game process reports its own session when it rejects an
    # outstanding command. Even then the old process may have applied it.
    game_restarted = (state == "rejected" and result.get("code") == "invalid_session"
                      and isinstance(result.get("session_id"), str) and bool(result["session_id"]))
    if (result.get("v") != 1 or job is None
            or (result.get("session_id") != job["session"] and not game_restarted)
            or state not in {"succeeded", "failed", "rejected", "expired", "unknown"}):
        raise RuntimeError("Unmatched or invalid result retained for inspection")
    with db:
        already_saved = db.execute("SELECT 1 FROM results WHERE job_id=?", (job["id"],)).fetchone()
        if not already_saved:
            if job["state"] not in {"dispatched", "unknown"}:
                raise RuntimeError("Unexpected job state. Result retained for inspection")
            db.execute("INSERT INTO results VALUES (?, ?)", (job["id"], json.dumps(result)))
            if game_restarted and result["session_id"] != job["session"]:
                state, reason = "unknown", "game_session_changed"
            else:
                reason = result.get("code")
            db.execute("UPDATE jobs SET state=?, reason=? WHERE id=?", (state, reason, job["id"]))
    path.unlink()


def tick(db, directory, heartbeat=READ_HEARTBEAT):
    collect(db, directory)
    dispatch_time = time.time()
    now = int(dispatch_time)
    if heartbeat is READ_HEARTBEAT:
        heartbeat = ready_status(directory)
    config = settings(db)
    with db:
        db.execute("UPDATE jobs SET state='expired', reason='ttl' WHERE state='queued' AND expires<=?", (now,))
        db.execute("""UPDATE jobs SET state='unknown', reason='result_timeout'
                      WHERE state='dispatched' AND dispatched + 40 +
                      CASE
                          WHEN effect=? THEN coalesce(json_extract(params, '$.seconds'), 0)
                          WHEN effect=? AND spawn_cost>4 THEN 15
                          ELSE 0 END <=?""",
                   (starter_rules.STAMINA, starter_rules.SPAWN, now))
        if not heartbeat:
            return
        session, world = heartbeat["session_id"], heartbeat["world_session_id"]
        db.execute("""UPDATE jobs SET state='cancelled', reason='session_changed'
                      WHERE state='queued' AND (session<>? OR world<>?)""", (session, world))
        busy = db.execute("SELECT 1 FROM jobs WHERE state='dispatched' LIMIT 1").fetchone()
        if not busy and (directory / "command.json").exists():
            return  # An orphaned command must not keep the queue alive.
        # Renew waiting jobs while this world is ready, including during long
        # effects. Unready worlds and paused workers still age out normally.
        db.execute("""UPDATE jobs SET expires=? WHERE state='queued' AND expires<=?""",
                   (now + config["ttl"], now + config["ttl"] // 2))
        if busy or db.execute("SELECT 1 FROM jobs WHERE dispatched>? LIMIT 1",
                              (dispatch_time - config["global_gap"],)).fetchone():
            return
        job = db.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY rowid LIMIT 1").fetchone()
        if not job:
            return
        if job["spawn_cost"] > config["spawn_limit"]:
            db.execute("UPDATE jobs SET state='rejected', reason='spawn_budget' WHERE id=?", (job["id"],))
            return
        if db.execute("SELECT 1 FROM jobs WHERE (effect=? OR (spawn_cost>0 AND ?>0)) AND dispatched>?",
                      (job["effect"], job["spawn_cost"], dispatch_time - config["effect_gap"])).fetchone():
            return
        reserved = db.execute("SELECT coalesce(sum(spawn_cost),0) FROM jobs WHERE dispatched>?",
                              (dispatch_time - config["spawn_window"],)).fetchone()[0]
        if job["spawn_cost"] and reserved + job["spawn_cost"] > config["spawn_limit"]:
            return
        db.execute("UPDATE jobs SET state='dispatched', dispatched=? WHERE id=?", (dispatch_time, job["id"]))
    # Journal before publication. A crash in this window leaves an unknown outcome and no replay.
    try:
        publish(directory / "command.json", {"v": 1, "id": job["id"], "session_id": session,
                "world_session_id": world, "action": job["effect"], "params": json.loads(job["params"]),
                "expires_at": min(now + 15, job["expires"])})
    except OSError:
        with db:
            db.execute("UPDATE jobs SET state='unknown', reason='publication_error' WHERE id=?", (job["id"],))
        raise


def recover(db, directory):
    with db:
        db.execute("UPDATE jobs SET state='expired', reason='ttl' WHERE state='queued' AND expires<=?",
                   (int(time.time()),))
        db.execute("UPDATE jobs SET state='cancelled', reason='worker_restart' WHERE state='queued'")
        db.execute("UPDATE jobs SET state='unknown', reason='worker_restart' WHERE state='dispatched'")
    collect(db, directory)


def run(db, directory, *, twitch=None, pilot_reward=None, live_starter=False):
    session_rules = None
    if live_starter:
        if twitch is None or pilot_reward:
            raise ValueError("Live starter effects require a dedicated Twitch session.")
        install_starter(db)
        stored = (json.loads(row[0]) for row in db.execute("SELECT payload FROM rules"))
        session_rules = [validate_rule(rule) for rule in stored if rule.get("starter")]
    elif pilot_reward:
        session_rules = [validate_rule({"id": "pilot-reward", "type": "reward", "reward_id": pilot_reward,
                                      "choices": [starter_rules.choice(starter_rules.SUPPLIES)]})]
    # The lock lives alongside the mailbox, so workers using different databases cannot share it.
    with closing(sqlite3.connect(directory / "companion-lock.db", timeout=0)) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        heartbeat = None
        recover(db, directory)

        def receive(event):
            nonlocal heartbeat
            heartbeat = ready_status(directory, heartbeat)
            jobs, reason = ingest(db, event, heartbeat, rules=session_rules, live_starter=live_starter)
            for job in jobs:
                row = db.execute("SELECT rule_id,effect,params FROM jobs WHERE id=?", (job,)).fetchone()
                print(f"{row['rule_id']} -> {row['effect']} {row['params']}", flush=True)
            print(json.dumps({"event": event["id"], "jobs": jobs, "reason": reason}), flush=True)

        try:
            while True:
                if twitch is not None:
                    twitch.poll(receive)
                heartbeat = ready_status(directory, heartbeat)
                tick(db, directory, heartbeat)
                time.sleep(.1)
        finally:
            if twitch is not None:
                twitch.close()


if __name__ == "__main__":
    if __package__:
        from .dev_cli import main
    else:
        from dev_cli import main
    raise SystemExit(main())
