"""Source-only developer CLI and local event fixtures."""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

if __package__:
    from . import companion as runtime
else:
    import companion as runtime

setup, starter_rules, twitch_eventsub = runtime.setup, runtime.starter_rules, runtime.twitch_eventsub
DEFAULTS = runtime.DEFAULTS
connect, install_starter, validate_rule = runtime.connect, runtime.install_starter, runtime.validate_rule
settings, normalize, ingest = runtime.settings, runtime.normalize, runtime.ingest
collect, recover = runtime.collect, runtime.recover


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
        heartbeat = runtime.ready_status(directory)
        if heartbeat:
            return heartbeat
        time.sleep(.2)
    raise RuntimeError("No ready solo world. Load the world, confirm PalChaos is installed, and rerun setup --test-only.")


def run(db, directory, fixture=None, *, twitch_fixture=False, twitch=None, free_test_for=None,
        free_test_spawn=False, pilot_reward=None, live_starter=False):
    session_rules = None
    if fixture is None and free_test_for is None:
        return runtime.run(db, directory, twitch=twitch, pilot_reward=pilot_reward, live_starter=live_starter)
    if pilot_reward:
        session_rules = [validate_rule({"id": "pilot-reward", "type": "reward", "reward_id": pilot_reward,
                                      "choices": [starter_rules.choice(starter_rules.SUPPLIES)]})]
    # The lock lives alongside the mailbox, so workers using different databases cannot share it.
    with closing(sqlite3.connect(directory / "companion-lock.db", timeout=0)) as lock:
        lock.execute("BEGIN EXCLUSIVE")
        heartbeat = None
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
            job_ids, reason = ingest(db, event, runtime.ready_status(directory))
            print(json.dumps({"event": event["id"], "jobs": job_ids, "reason": reason}), flush=True)
            if not job_ids:
                return 1
        while True:
            heartbeat = runtime.ready_status(directory, heartbeat)
            runtime.tick(db, directory, heartbeat)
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
