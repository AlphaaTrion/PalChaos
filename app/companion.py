"""Local PalChaos rules, durable queue, and single-flight bridge worker."""

import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time
import uuid

if __package__:
    from .bridge_cli import publish, read_status
    from . import setup, starter_rules, twitch_eventsub
else:
    from bridge_cli import publish, read_status
    import twitch_eventsub
    import starter_rules
    import setup

EFFECT = "spawn_test_lamball"
READ_HEARTBEAT = object()
DEFAULTS = {"queue_limit": 50, "ttl": 120, "global_gap": 3,
            "effect_gap": 3, "spawn_limit": max(starter_rules.TIERS.values()), "spawn_window": 60}
EVENT_TYPES = {"bits", "subscription", "gift", "reward", "donation"}


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            provider TEXT, id TEXT, payload TEXT, received INTEGER, reason TEXT,
            PRIMARY KEY (provider, id)
        );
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
                              "choices": [{"effect": EFFECT, "params": {}, "weight": 1}]}
            if rule == legacy_example:
                rule["choices"] = [starter_rules.SINGLE]
                db.execute("UPDATE rules SET payload=? WHERE id='bits-100-lamball'", (json.dumps(rule),))
        for rule in starter_rules.rules():
            current = validate_rule(rule)
            if rule["type"] == "subscription":
                old_count = {"1000": 1, "2000": 2, "3000": 4}[rule["tier"]]
                legacy = dict(current, choices=[starter_rules.choice(starter_rules.SPAWN, count=old_count)])
            elif rule["id"] in ("starter-gift-2", "starter-gift-5"):
                legacy = dict(current, pool="regular" if current["minimum"] == 2 else "good")
                del legacy["choices"]
            else:
                continue
            row = db.execute("SELECT payload FROM rules WHERE id=?", (current["id"],)).fetchone()
            if row and json.loads(row["payload"]) == legacy:
                db.execute("UPDATE rules SET payload=? WHERE id=?", (json.dumps(current), current["id"]))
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
        if not ((effect == EFFECT and params == {}) or starter_rules.valid_effect(effect, params)):
            raise ValueError("Unsupported effect or invalid effect parameters")
    return rule


def install_starter(db):
    with db:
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
                cost = params["count"] if effect == starter_rules.SPAWN else int(effect == EFFECT)
                supported = effect in (EFFECT, starter_rules.SPAWN, starter_rules.STAMINA, starter_rules.STAT,
                                       starter_rules.WEAPON, starter_rules.SUPPLIES)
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
    except FileNotFoundError:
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
    now = int(time.time())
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
        if (directory / "command.json").exists() or db.execute(
            "SELECT 1 FROM jobs WHERE state='dispatched' OR dispatched>? LIMIT 1",
            (now - config["global_gap"],)
        ).fetchone():
            return
        job = db.execute("SELECT * FROM jobs WHERE state='queued' ORDER BY created,rowid LIMIT 1").fetchone()
        if not job:
            return
        if job["spawn_cost"] > config["spawn_limit"]:
            db.execute("UPDATE jobs SET state='rejected', reason='spawn_budget' WHERE id=?", (job["id"],))
            return
        if db.execute("SELECT 1 FROM jobs WHERE (effect=? OR (spawn_cost>0 AND ?>0)) AND dispatched>?",
                      (job["effect"], job["spawn_cost"], now - config["effect_gap"])).fetchone():
            return
        reserved = db.execute("SELECT coalesce(sum(spawn_cost),0) FROM jobs WHERE dispatched>?",
                              (now - config["spawn_window"],)).fetchone()[0]
        if job["spawn_cost"] and reserved + job["spawn_cost"] > config["spawn_limit"]:
            return
        db.execute("UPDATE jobs SET state='dispatched', dispatched=? WHERE id=?", (now, job["id"]))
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


def free_test_event(broadcaster, reward_id=None):
    kind = setup.REWARD_EVENT if reward_id else "channel.cheer"
    data = {"broadcaster_user_id": broadcaster, "is_anonymous": True}
    if reward_id:
        data["reward"] = {"id": reward_id}
    else:
        data["bits"] = 100
    return twitch_eventsub.notification({
        "metadata": {"message_id": "setup-" + str(uuid.uuid4()), "message_type": "notification",
                     "subscription_type": kind, "subscription_version": "1"},
        "payload": {"subscription": {"type": kind, "version": "1",
                                     "condition": {"broadcaster_user_id": broadcaster}},
                    "event": data},
    }, mocked=True)


def wait_for_solo_world(directory, seconds=90):
    print("Load PalChaos Test or another solo world with multiplayer OFF. Waiting for PalChaos…", flush=True)
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        heartbeat = ready_status(directory)
        if heartbeat:
            return heartbeat
        time.sleep(.2)
    raise RuntimeError("No ready solo world. Load the world, confirm PalChaos is installed, and rerun setup --test-only.")


def run(db, directory, fixture=None, *, twitch_fixture=False, twitch=None, free_test_for=None,
        free_test_spawn=False, pilot_reward=None, live_starter=False):
    session_rules = None
    if live_starter:
        if twitch is None or pilot_reward or fixture is not None or free_test_for is not None:
            raise ValueError("Live starter effects require a dedicated Twitch session.")
        session_rules = [validate_rule(rule) for rule in starter_rules.rules()]
    elif pilot_reward:
        session_rules = [validate_rule({"id": "pilot-reward", "type": "reward", "reward_id": pilot_reward,
                                      "choices": [starter_rules.choice(starter_rules.SUPPLIES)]})]
    # The lock lives alongside the mailbox, so workers using different databases cannot share it.
    with closing(sqlite3.connect(directory / "companion-lock.db", timeout=0)) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        heartbeat = None
        one_shot = fixture is not None or free_test_for is not None
        if free_test_for is not None:
            collect(db, directory)
            if (directory / "command.json").exists() or db.execute(
                "SELECT 1 FROM jobs WHERE state='dispatched' OR (state='queued' AND expires>?)",
                (int(time.time()),)
            ).fetchone():
                raise RuntimeError("An effect is already pending. Let it finish in the companion before testing.")
            heartbeat = wait_for_solo_world(directory)
            outcome = (starter_rules.choice(starter_rules.SPAWN, count=1) if free_test_spawn
                       else starter_rules.choice(starter_rules.SUPPLIES))
            rule = validate_rule({"id": "setup-free-test", "type": "bits", "choices": [outcome]})
            job_ids, reason = ingest(db, free_test_event(free_test_for, pilot_reward), heartbeat,
                                     rules=session_rules if session_rules is not None else [rule])
            if not job_ids:
                raise RuntimeError(f"Free test could not queue ({reason}).")
            if free_test_spawn:
                print("Free test queued one hostile Pal. Wait for its hit in your solo world.", flush=True)
            else:
                print("Free test queued an exploration kit. Check your inventory for the confirmed grant.", flush=True)
        else:
            recover(db, directory)
        if fixture is not None:
            event = json.loads(fixture.read_text(encoding="utf-8"))
            if twitch_fixture:
                event = twitch_eventsub.notification(event, mocked=True)
                if event is None:
                    raise ValueError("Fixture does not contain a supported Twitch notification")
            else:
                event = normalize(event)
                event["provider"] = "simulated"
            job_ids, reason = ingest(db, event, ready_status(directory))
            print(json.dumps({"event": event["id"], "jobs": job_ids, "reason": reason}), flush=True)
            if not job_ids:
                return 1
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
                if one_shot:
                    rows = [db.execute("SELECT state,reason,effect,params FROM jobs WHERE id=?", (job_id,)).fetchone()
                            for job_id in job_ids]
                    if all(row["state"] not in {"queued", "dispatched"} for row in rows):
                        for job_id, row in zip(job_ids, rows):
                            result = db.execute("SELECT payload FROM results WHERE job_id=?", (job_id,)).fetchone()
                            if result and row["reason"] != "game_session_changed":
                                print(result[0])
                            else:
                                print(json.dumps({"id": job_id, **dict(row), "params": json.loads(row["params"])}))
                        return int(any(row["state"] != "succeeded" for row in rows))
                time.sleep(.1)
        finally:
            if twitch is not None:
                twitch.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    base = Path(os.environ.get("LOCALAPPDATA", ".")) / "PalChaos"
    parser.add_argument("--db", type=Path, default=base / "companion.db")
    parser.add_argument("--dir", type=Path, default=base / "bridge")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    guide = sub.add_parser("setup", help="Connect your Twitch channel and run a free in-game test")
    guide.add_argument("--spawn", action="store_true", help="Test a hostile spawn instead of an exploration kit")
    guide.add_argument("--pilot-reward-id", help="Use this custom Channel Points reward for the pilot")
    guide.add_argument("--pilot", action="store_true", help="Check Channel Points access and list custom reward IDs")
    guide.add_argument("--game-folder", type=Path, help="Palworld install folder if Steam detection fails")
    guide.add_argument("--client-id", default=setup.SHARED_CLIENT_ID, help="Override the shared PalChaos Client ID")
    mode = guide.add_mutually_exclusive_group()
    mode.add_argument("--test-only", action="store_true", help="Run the free test without contacting Twitch")
    mode.add_argument("--reconnect", action="store_true", help="Authorize a different account or renew consent")
    sub.add_parser("install-starter", help="Install the starter rules for local mock testing")
    rule = sub.add_parser("rule")
    rule.add_argument("file", type=Path)
    setting = sub.add_parser("set")
    setting.add_argument("key", choices=DEFAULTS)
    setting.add_argument("value", type=int)
    worker = sub.add_parser("run", help="Explicitly resume dispatch. Ctrl+C pauses dispatch.")
    source = worker.add_mutually_exclusive_group()
    source.add_argument("--simulate", type=Path)
    source.add_argument("--mock-twitch", type=Path, help="Read an EventSub notification fixture")
    source.add_argument("--twitch-client-id", help="Connect to Twitch EventSub")
    source.add_argument("--connected", action="store_true", help="Listen using the account saved by setup")
    worker.add_argument("--pilot-reward-id", help="With --connected, dispatch only this test reward")
    authorize = sub.add_parser("twitch-auth", help="Authorize a public Twitch client using Device Code Grant")
    authorize.add_argument("client_id")
    for command in (worker, authorize):
        command.add_argument("--twitch-event", action="append", choices=twitch_eventsub.SUBSCRIPTIONS,
                             help="Enable an EventSub subscription. Defaults to channel.cheer.")
    args = parser.parse_args()
    try:
        pilot_reward = getattr(args, "pilot_reward_id", None)
        if pilot_reward is not None:
            pilot_reward = str(uuid.UUID(pilot_reward))
            if args.command == "setup" and args.spawn:
                raise ValueError("The pilot reward grants an exploration kit. Omit --spawn.")
            if args.command == "run" and not args.connected:
                raise ValueError("The live pilot requires --connected.")
        if args.command in {"run", "twitch-auth"}:
            kinds = tuple(dict.fromkeys(args.twitch_event or ["channel.cheer"]))
        if args.command == "twitch-auth":
            oauth = twitch_eventsub.OAuth(args.client_id, [twitch_eventsub.SUBSCRIPTIONS[kind] for kind in kinds],
                                         twitch_eventsub.credential_store())
            oauth.authorize()
            print(f"Twitch authorization verified for broadcaster {oauth.broadcaster}.")
            return 0
        args.db.parent.mkdir(parents=True, exist_ok=True)
        with closing(connect(args.db)) as db:
            if args.command == "setup":
                args.dir.mkdir(parents=True, exist_ok=True)
                if args.test_only:
                    if args.pilot:
                        raise ValueError("--pilot lists rewards on Twitch. Use --pilot-reward-id for the offline test.")
                    saved = db.execute("SELECT broadcaster FROM twitch_connection WHERE id=1").fetchone()
                    broadcaster = saved["broadcaster"] if saved else "0"
                else:
                    setup.install_game_mod(args.game_folder)
                    broadcaster = setup.connect_twitch(db, args.client_id, args.reconnect,
                                                      pilot=args.pilot or bool(pilot_reward))
                install_starter(db)
                return run(db, args.dir, free_test_for=broadcaster, free_test_spawn=args.spawn,
                           pilot_reward=pilot_reward)
            elif args.command == "install-starter":
                install_starter(db)
            elif args.command == "rule":
                value = validate_rule(json.loads(args.file.read_text(encoding="utf-8")))
                with db:
                    db.execute("INSERT OR REPLACE INTO rules VALUES (?, ?)", (value["id"], json.dumps(value)))
            elif args.command == "set":
                if not 1 <= args.value <= 86400:
                    raise ValueError("Setting must be between 1 and 86400")
                with db:
                    db.execute("UPDATE settings SET value=? WHERE key=?", (args.value, args.key))
            elif args.command == "status":
                print(json.dumps({"settings": settings(db),
                      "jobs": [dict(row) for row in db.execute("SELECT * FROM jobs ORDER BY rowid DESC LIMIT 50")],
                      "events": [dict(row) for row in db.execute("SELECT * FROM events ORDER BY rowid DESC LIMIT 50")]},
                      indent=2))
            else:
                args.dir.mkdir(parents=True, exist_ok=True)
                twitch = None
                if args.connected:
                    if args.twitch_event:
                        raise ValueError("--connected uses the Cheers, subs, and gifts selected by setup.")
                    twitch = setup.connected_client(db, pilot=bool(pilot_reward))
                elif args.twitch_client_id:
                    twitch = twitch_eventsub.live_client(args.twitch_client_id, kinds)
                return run(db, args.dir, args.mock_twitch or args.simulate,
                           twitch_fixture=args.mock_twitch is not None, twitch=twitch, pilot_reward=pilot_reward)
    except KeyboardInterrupt:
        print("Dispatch paused.")
    except (OSError, ValueError, sqlite3.Error, RuntimeError) as error:
        parser.exit(1, f"Companion error: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
