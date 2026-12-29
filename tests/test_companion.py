"""Simulated checks for the companion's rule-to-mailbox path."""
from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys

import pytest
from lupa import LuaRuntime

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import companion
import dev_cli


HEARTBEAT = {"session_id": "process", "world_session_id": "world-1", "ready": True}
EVENT = {"provider": "simulated", "id": "event-1", "type": "bits",
         "amount": 100, "broadcaster_id": "test"}


def add_rule(db, name, minimum, priority):
    rule = companion.validate_rule({"id": name, "type": "bits", "minimum": minimum,
                                    "priority": priority, "choices": [
                                        companion.starter_rules.SINGLE]})
    with db:
        db.execute("INSERT INTO rules VALUES (?, ?)", (name, json.dumps(rule)))


@pytest.mark.parametrize("minimum", [100, 150])
def test_existing_example_routes_to_scaled_encounter_unless_customized(tmp_path, minimum):
    path = tmp_path / "queue.db"
    example = json.loads((Path(companion.__file__).parent / "examples/bits-rule.json").read_text())
    legacy = dict(example, minimum=minimum, priority=0, choices=[
        {"effect": companion.LEGACY_EFFECT, "weight": 1, "params": {}}])
    with closing(companion.connect(path)) as db, db:
        db.execute("INSERT INTO rules VALUES (?, ?)", (legacy["id"], json.dumps(legacy)))
    with closing(companion.connect(path)) as db:
        [job], _ = companion.ingest(db, dict(EVENT, amount=minimum), HEARTBEAT)
        result = db.execute("SELECT effect, params, spawn_cost FROM jobs WHERE id=?", (job,)).fetchone()
        expected = {"effect": "spawn_hostile_group", "params": {"count": 1}, "weight": 1}
        assert example["choices"] == [expected]
        choice = expected if minimum == 100 else legacy["choices"][0]
        assert (result["effect"], json.loads(result["params"]), result["spawn_cost"]) == (
            choice["effect"], choice["params"], int(minimum == 100))
        if minimum != 100:
            assert job_state(db, job)[0] == "rejected"


def test_rule_priority_dedup_and_result_across_reopen(tmp_path, monkeypatch):
    monkeypatch.setattr(companion, "ready_status", lambda _: HEARTBEAT)
    path = tmp_path / "queue.db"
    with closing(companion.connect(path)) as db:
        add_rule(db, "low", 50, 1)
        add_rule(db, "target", 100, 2)
        add_rule(db, "over", 101, 3)
        [job], reason = companion.ingest(db, EVENT, HEARTBEAT)
        assert reason == "queued"
        assert db.execute("SELECT rule_id FROM jobs").fetchone()[0] == "target"
        companion.tick(db, tmp_path)
        assert json.loads((tmp_path / "command.json").read_text())["id"] == job
    with closing(companion.connect(path)) as db:
        assert companion.ingest(db, EVENT, HEARTBEAT) == ([], "duplicate_event")
        companion.publish(tmp_path / "result.json", {
            "v": 1, "id": job, "session_id": "process", "status": "succeeded", "code": "ok"})
        companion.collect(db, tmp_path)
        assert db.execute("SELECT state FROM jobs").fetchone()[0] == "succeeded"
        assert db.execute("SELECT job_id FROM results").fetchone()[0] == job
        assert not (tmp_path / "result.json").exists()


def test_no_dispatch_without_current_world(tmp_path, monkeypatch):
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        add_rule(db, "target", 100, 1)
        assert companion.ingest(db, EVENT, None) == ([], "world_not_ready")
        companion.ingest(db, {**EVENT, "id": "event-2"}, HEARTBEAT)
        monkeypatch.setattr(companion, "ready_status", lambda _: None)
        companion.tick(db, tmp_path)
        assert db.execute("SELECT state FROM jobs").fetchone()[0] == "queued"
        monkeypatch.setattr(companion, "ready_status",
                            lambda _: {**HEARTBEAT, "world_session_id": "world-2"})
        companion.tick(db, tmp_path)
        assert tuple(db.execute("SELECT state,reason FROM jobs").fetchone()) == (
            "cancelled", "session_changed")
        assert not (tmp_path / "command.json").exists()


def set_values(db, **values):
    with db:
        db.executemany("UPDATE settings SET value=? WHERE key=?",
                       [(value, key) for key, value in values.items()])


def job_state(db, job):
    return tuple(db.execute("SELECT state,reason FROM jobs WHERE id=?", (job,)).fetchone())


def finish(db, directory, job):
    (directory / "command.json").unlink()
    companion.publish(directory / "result.json", {
        "v": 1, "id": job, "session_id": "process", "status": "succeeded", "code": "ok"})
    companion.collect(db, directory)


def test_queue_limit_counts_inflight_even_after_its_ttl(tmp_path, monkeypatch):
    now = 100
    monkeypatch.setattr(companion.time, "time", lambda: now)
    monkeypatch.setattr(companion, "ready_status", lambda _: HEARTBEAT)
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        add_rule(db, "target", 100, 1)
        set_values(db, queue_limit=1, ttl=2)
        [job], _ = companion.ingest(db, EVENT, HEARTBEAT)
        assert companion.ingest(db, {**EVENT, "id": "full"}, HEARTBEAT) == ([], "queue_full")
        companion.tick(db, tmp_path)
        now = 103
        assert companion.ingest(db, {**EVENT, "id": "inflight"}, HEARTBEAT) == ([], "queue_full")
        finish(db, tmp_path, job)
        assert companion.ingest(db, {**EVENT, "id": "space"}, HEARTBEAT)[1] == "queued"


def test_expiry_while_paused_and_while_game_unready(tmp_path, monkeypatch):
    now = 100
    monkeypatch.setattr(companion.time, "time", lambda: now)
    monkeypatch.setattr(companion, "ready_status", lambda _: None)
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        add_rule(db, "target", 100, 1)
        set_values(db, ttl=2)
        [first], _ = companion.ingest(db, EVENT, HEARTBEAT)
        [second], _ = companion.ingest(db, {**EVENT, "id": "paused"}, HEARTBEAT)
        now = 102
        companion.tick(db, tmp_path)
        assert job_state(db, first) == ("expired", "ttl")
        # Exercise expiry discovered at startup, without any worker ticks during pause.
        [paused], _ = companion.ingest(db, {**EVENT, "id": "paused-later"}, HEARTBEAT)
        now = 104
        companion.recover(db, tmp_path)
        assert job_state(db, second) == job_state(db, paused) == ("expired", "ttl")
        assert not (tmp_path / "command.json").exists()


@pytest.mark.parametrize(("limits", "gap"), [
    ({"global_gap": 3, "effect_gap": 1}, 3),
    ({"global_gap": 1, "effect_gap": 5}, 5),
    ({"global_gap": 1, "effect_gap": 1, "spawn_limit": 1, "spawn_window": 8}, 8),
])
def test_dispatch_limits_release_at_boundary(tmp_path, monkeypatch, limits, gap):
    now = 100
    monkeypatch.setattr(companion.time, "time", lambda: now)
    monkeypatch.setattr(companion, "ready_status", lambda _: HEARTBEAT)
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        add_rule(db, "target", 100, 1)
        set_values(db, **limits)
        [first], _ = companion.ingest(db, EVENT, HEARTBEAT)
        [second], _ = companion.ingest(db, {**EVENT, "id": "second"}, HEARTBEAT)
        companion.tick(db, tmp_path)
        finish(db, tmp_path, first)
        now += gap - 1
        companion.tick(db, tmp_path)
        assert job_state(db, second)[0] == "queued"
        assert not (tmp_path / "command.json").exists()
        now += 1
        companion.tick(db, tmp_path)
        assert json.loads((tmp_path / "command.json").read_text())["id"] == second


def test_rule_cooldown_uses_dispatch_time(tmp_path, monkeypatch):
    now = 100
    monkeypatch.setattr(companion.time, "time", lambda: now)
    monkeypatch.setattr(companion, "ready_status", lambda _: HEARTBEAT)
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        add_rule(db, "target", 100, 1)
        with db:
            rule = json.loads(db.execute("SELECT payload FROM rules").fetchone()[0])
            rule["cooldown"] = 5
            db.execute("UPDATE rules SET payload=?", (json.dumps(rule),))
        [job], _ = companion.ingest(db, EVENT, HEARTBEAT)
        assert companion.ingest(db, {**EVENT, "id": "queued"}, HEARTBEAT) == ([], "rule_cooldown")
        now = 110
        companion.tick(db, tmp_path)
        finish(db, tmp_path, job)
        now = 114
        assert companion.ingest(db, {**EVENT, "id": "cooling"}, HEARTBEAT) == ([], "rule_cooldown")
        now = 115
        assert companion.ingest(db, {**EVENT, "id": "ready"}, HEARTBEAT)[1] == "queued"


@pytest.mark.parametrize("crash_point", ["before_publish", "after_publish", "after_result"])
def test_abrupt_exit_and_restart_never_reissues(tmp_path, crash_point):
    path = tmp_path / "queue.db"
    fixture = tmp_path / "event.json"
    original = {**EVENT, "id": "first"}
    fixture.write_text(json.dumps(original))
    with closing(companion.connect(path)) as db:
        add_rule(db, "target", 100, 1)
    # Abruptly terminate a separate worker at a chosen mailbox boundary.
    crashed = subprocess.run([sys.executable, "-c", """
import json, os, sys
from pathlib import Path
from app import companion

directory = Path(sys.argv[1])
point = sys.argv[2]
heartbeat = {"session_id": "process", "world_session_id": "world-1", "ready": True}
companion.ready_status = lambda _: heartbeat
real_publish = companion.publish

def crash_at_publish(path, payload):
    if point != "before_publish":
        real_publish(path, payload)
    if point == "after_result":
        path.unlink()
        real_publish(directory / "result.json", {
            "v": 1, "id": payload["id"], "session_id": "process",
            "status": "succeeded", "code": "ok"})
    os._exit(71)

with companion.connect(directory / "queue.db") as db:
    companion.ingest(db, json.loads((directory / "event.json").read_text()), heartbeat)
    companion.ingest(db, {"provider": "simulated", "id": "pending", "type": "bits",
                          "broadcaster_id": "test", "amount": 100}, heartbeat)
    companion.publish = crash_at_publish
    companion.tick(db, directory)
""", str(tmp_path), crash_point], timeout=15)
    assert crashed.returncode == 71
    mailbox = tmp_path / "command.json"
    original_mailbox = mailbox.read_bytes() if mailbox.exists() else None
    restarted = subprocess.run([sys.executable, "-m", "app.companion", "--db", str(path),
                                "--dir", str(tmp_path), "run", "--simulate", str(fixture)],
                               capture_output=True, text=True, timeout=15)
    assert restarted.returncode == 1
    assert json.loads(restarted.stdout)["reason"] == "duplicate_event"
    with closing(companion.connect(path)) as db:
        assert [tuple(row) for row in db.execute(
            "SELECT state,reason FROM jobs ORDER BY rowid"
        )] == [("succeeded", "ok") if crash_point == "after_result"
               else ("unknown", "worker_restart"), ("cancelled", "worker_restart")]
    assert (mailbox.read_bytes() if mailbox.exists() else None) == original_mailbox
    assert not (tmp_path / "result.json").exists()


@pytest.mark.parametrize(("session", "code", "terminal"), [
    ("process", "not_ready", ("rejected", "not_ready")),
    ("restarted-game", "invalid_session", ("unknown", "game_session_changed")),
])
def test_published_orphan_rejected_by_lua_in_new_session(tmp_path, monkeypatch, session, code, terminal):
    monkeypatch.setattr(companion, "ready_status", lambda _: HEARTBEAT)
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        add_rule(db, "target", 100, 1)
        [job], _ = companion.ingest(db, EVENT, HEARTBEAT)
        companion.tick(db, tmp_path)
        companion.recover(db, tmp_path)
        assert job_state(db, job) == ("unknown", "worker_restart")

        lua = LuaRuntime()
        scripts = Path("mod/PalChaos/Scripts")
        bridge = lua.execute((scripts / "bridge.lua").read_text())
        codec = lua.execute((scripts / "json.lua").read_text())
        guard, effects, calls = lua.execute("""
            local calls = 0
            return {
                status = function() return {ready=true, world_session_id='world-2'} end,
                permits = function(id) return id == 'world-2' end,
            }, {
                spawn_hostile_group = function() calls = calls + 1 end,
            }, function() return calls end
        """)
        instance = bridge.new(tmp_path.as_posix(), codec, session, "test", guard, effects)
        instance.poll(lua.eval("function(callback) callback() end"))
        assert json.loads((tmp_path / "result.json").read_text())["code"] == code
        companion.collect(db, tmp_path)
        assert job_state(db, job) == terminal
        assert calls() == 0
        assert not (tmp_path / "command.json").exists()
        assert not (tmp_path / "result.json").exists()


def test_committed_result_survives_crash_before_mailbox_cleanup(tmp_path, monkeypatch):
    monkeypatch.setattr(companion, "ready_status", lambda _: HEARTBEAT)
    path = tmp_path / "queue.db"
    result_path = tmp_path / "result.json"
    with closing(companion.connect(path)) as db:
        add_rule(db, "target", 100, 1)
        [job], _ = companion.ingest(db, EVENT, HEARTBEAT)
        companion.tick(db, tmp_path)
        (tmp_path / "command.json").unlink()
        companion.publish(result_path, {
            "v": 1, "id": job, "session_id": "process", "status": "succeeded", "code": "ok"})

        def interrupted_cleanup(self):
            assert self == result_path
            raise InterruptedError("process stopped before mailbox cleanup")

        with monkeypatch.context() as cleanup:
            cleanup.setattr(Path, "unlink", interrupted_cleanup)
            with pytest.raises(InterruptedError):
                companion.collect(db, tmp_path)
        assert result_path.exists()
    with closing(companion.connect(path)) as db:
        companion.recover(db, tmp_path)
        assert job_state(db, job) == ("succeeded", "ok")
        assert db.execute("SELECT count(*) FROM results").fetchone()[0] == 1
        assert not result_path.exists()


def test_highest_threshold_rule_does_not_fall_through_on_cooldown(tmp_path):
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        add_rule(db, "fallback", 50, 1)
        add_rule(db, "target", 100, 2)
        with db:
            rule = json.loads(db.execute("SELECT payload FROM rules WHERE id='target'").fetchone()[0])
            rule["cooldown"] = 5
            db.execute("UPDATE rules SET payload=? WHERE id='target'", (json.dumps(rule),))
        assert companion.ingest(db, EVENT, HEARTBEAT)[1] == "queued"
        assert companion.ingest(db, {**EVENT, "id": "second"}, HEARTBEAT) == ([], "rule_cooldown")
        assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 1


@pytest.mark.parametrize(("kind", "amount", "tier", "effect", "params"), [
    ("bits", 49, None, None, None),
    *[("bits", n, None, "grant_sphere", {"item": "PalSphere_Giga"}) for n in (50, 99)],
    *[("bits", n, None, "grant_exploration_kit", {}) for n in (100, 199)],
    *[("bits", n, None, "reduce_stamina", {"percent": 50, "seconds": 120}) for n in (200, 499)],
    *[("bits", n, None, "immobilize", {}) for n in (500, 999)],
    *[("bits", n, None, "wanted", {}) for n in (1000, 1500)],
    *[("gift", n, "1000", "spawn_hostile_group", {"count": 5, "level_mode": "fixed15"}) for n in (1, 2, 4)],
    *[("gift", n, "1000", "spawn_lucky", {}) for n in (5, 9)],
    *[("gift", n, "1000", "spawn_hostile_group", {"count": 1, "level_mode": "fixed15"}) for n in (10, 14)],
    *[("gift", n, "1000", "player_defeat", {}) for n in (15, 19)],
    *[("gift", n, "1000", "release_pal", {}) for n in (20, 100)],
    *[("subscription", 1, tier, "spawn_hostile_group", {"count": 1, "level_mode": "match"})
      for tier in ("1000", "2000", "3000")],
])
def test_starter_rule_boundaries(tmp_path, monkeypatch, kind, amount, tier, effect, params):
    monkeypatch.setattr(companion.secrets, "randbelow", lambda size: size // 2)
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        companion.install_starter(db)
        companion.install_starter(db)
        event = {**EVENT, "type": kind, "amount": amount, "tier": tier}
        jobs, reason = companion.ingest(db, event, HEARTBEAT)
        assert companion.ingest(db, event, HEARTBEAT) == ([], "duplicate_event")
        if effect is None:
            assert (jobs, reason) == ([], "no_matching_rule")
            return
        assert len(jobs) == 1
        job = db.execute("SELECT * FROM jobs WHERE id=?", (jobs[0],)).fetchone()
        assert job["effect"] == effect and json.loads(job["params"]) == params
        assert job["state"] == "queued"



def test_gift_migration_preserves_customized_rules(tmp_path):
    path = tmp_path / "queue.db"
    with closing(companion.connect(path)) as db, db:
        db.execute("PRAGMA user_version=1")
        for amount, pool, cooldown in [(2, "regular", 0), (5, "good", 30)]:
            rule = {"id": f"starter-gift-{amount}", "type": "gift", "minimum": amount,
                    "priority": 200000 + amount, "starter": True, "pool": pool, "cooldown": cooldown}
            db.execute("INSERT INTO rules VALUES (?, ?)", (rule["id"], json.dumps(rule)))
    with closing(companion.connect(path)) as db:
        rules = {row["id"]: json.loads(row["payload"]) for row in db.execute("SELECT * FROM rules")}
        assert "starter-gift-2" not in rules
        assert rules["starter-gift-5"] == rule


def test_bits_mystery_pool_weights(tmp_path, monkeypatch):
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        for rule in companion.starter_rules.legacy_rules():
            db.execute("INSERT INTO rules VALUES (?, ?)", (rule["id"], json.dumps(companion.validate_rule(rule))))
        for bits, total, cases in (
            (750, 100, [(0, "upgrade_random_stat"), (19, "upgrade_random_stat"),
                           (20, "spawn_hostile_group"), (59, "spawn_hostile_group"),
                           (60, "reduce_stamina"), (99, "reduce_stamina")]),
            (1500, 3, [(0, "upgrade_random_stat"), (1, "grant_level_weapon"),
                          (2, "grant_exploration_kit")]),
        ):
            for ticket, expected in cases:
                calls = []

                def draw(size):
                    calls.append(size)
                    return ticket

                monkeypatch.setattr(companion.secrets, "randbelow", draw)
                [job], _ = companion.ingest(db, {
                    **EVENT, "id": f"bits-{bits}-{ticket}", "type": "bits", "amount": bits,
                }, HEARTBEAT)
                assert db.execute("SELECT effect FROM jobs WHERE id=?", (job,)).fetchone()[0] == expected
                assert calls == [total]


def test_group_reserves_individual_spawn_budget(tmp_path, monkeypatch):
    now = 100
    monkeypatch.setattr(companion.time, "time", lambda: now)
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        companion.install_starter(db)
        jobs = []
        db.execute("UPDATE settings SET value=5 WHERE key='spawn_limit'")
        for tier in ("3000", "2000"):
            [job], _ = companion.ingest(db, {
                **EVENT, "id": tier, "type": "gift", "tier": tier, "amount": 1,
            }, HEARTBEAT)
            jobs.append(job)
        companion.tick(db, tmp_path, HEARTBEAT)
        assert json.loads((tmp_path / "command.json").read_text())["params"] == {"count": 5, "level_mode": "fixed15"}
        finish(db, tmp_path, jobs[0])
        now += 3
        companion.tick(db, tmp_path, HEARTBEAT)
        assert job_state(db, jobs[1])[0] == "queued"
        now += 57
        companion.tick(db, tmp_path, HEARTBEAT)
        assert json.loads((tmp_path / "command.json").read_text())["params"] == {"count": 5, "level_mode": "fixed15"}


def test_legacy_subscription_and_default_budget_upgrade_once(tmp_path):
    path = tmp_path / "queue.db"
    with closing(companion.connect(path)) as db, db:
        db.execute("PRAGMA user_version=0")
        db.execute("UPDATE settings SET value=5 WHERE key='spawn_limit'")
        for tier, count, cooldown in [("3000", 4, 0), ("2000", 2, 6)]:
            rule = companion.validate_rule({
                "id": f"starter-sub-{tier}", "type": "subscription", "tier": tier,
                "priority": 200001, "starter": True, "cooldown": cooldown,
                "choices": [companion.starter_rules.choice("spawn_hostile_group", count=count)],
            })
            db.execute("INSERT INTO rules VALUES (?, ?)", (rule["id"], json.dumps(rule)))
    with closing(companion.connect(path)) as db, db:
        rules = {row["id"]: json.loads(row["payload"]) for row in db.execute("SELECT * FROM rules")}
        assert rules["starter-sub-3000"]["choices"][0]["params"] == {"count": 1, "level_mode": "match"}
        assert rules["starter-sub-2000"] == rule
        assert companion.settings(db)["spawn_limit"] == 10
        db.execute("UPDATE settings SET value=5 WHERE key='spawn_limit'")
    with closing(companion.connect(path)) as db:
        assert companion.settings(db)["spawn_limit"] == 5


def test_starter_rejects_live_delivery_until_validated(tmp_path, monkeypatch):
    def unexpected_draw(size):
        pytest.fail("Unverified live preset should not roll")
    monkeypatch.setattr(companion.secrets, "randbelow", unexpected_draw)
    with closing(companion.connect(tmp_path / "queue.db")) as db:
        companion.install_starter(db)
        assert companion.ingest(db, {**EVENT, "provider": "twitch", "amount": 1500}, HEARTBEAT) == (
            [], "starter_pending_live_validation")


@pytest.mark.parametrize("reward_id", [None, "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"])
def test_guided_free_test_uses_mock_event_and_ignores_live_rules(tmp_path, monkeypatch, reward_id):
    monkeypatch.setattr(dev_cli, "wait_for_solo_world", lambda _: HEARTBEAT)
    monkeypatch.setattr(companion, "ready_status", lambda *_: HEARTBEAT)
    real_tick = companion.tick

    def complete(db, directory, heartbeat):
        real_tick(db, directory, heartbeat)
        command = json.loads((directory / "command.json").read_text())
        assert command["action"] == "grant_exploration_kit"
        finish(db, directory, command["id"])

    monkeypatch.setattr(companion, "tick", complete)
    with closing(companion.connect(tmp_path / "setup.db")) as db:
        live_rule = companion.validate_rule({"id": "live", "type": "bits", "stack": True,
                                             "choices": [companion.starter_rules.SINGLE]})
        db.execute("INSERT INTO rules VALUES (?, ?)", ("live", json.dumps(live_rule)))
        db.commit()
        companion.install_starter(db)
        assert dev_cli.run(db, tmp_path, free_test_for="12345", pilot_reward=reward_id) == 0
        assert [tuple(row) for row in db.execute("SELECT rule_id, effect, state FROM jobs")] == [
            ("pilot-reward" if reward_id else "setup-free-test", "grant_exploration_kit", "succeeded")
        ]
        event = json.loads(db.execute("SELECT payload FROM events").fetchone()[0])
        assert (event["provider"], event["broadcaster_id"]) == ("simulated_twitch", "12345")
        assert event["reward_id"] == reward_id


@pytest.mark.parametrize("kind,amount,tier,effect,params", [
    ("channel.cheer", 500, None, "immobilize", {}),
    ("channel.cheer", 1000, None, "wanted", {}),
    ("channel.subscription.gift", 5, "1000", "spawn_lucky", {}),
    ("channel.subscription.gift", 15, "1000", "player_defeat", {}),
    ("channel.subscription.gift", 20, "1000", "release_pal", {}),
    ("channel.cheer", 50, None, "grant_sphere", {"item": "PalSphere"}),
    ("channel.cheer", 100, None, "grant_exploration_kit", {}),
    ("channel.cheer", 200, None, "reduce_stamina", {"percent": 50, "seconds": 120}),
    *[("channel.subscription.message", 1, tier, "spawn_hostile_group", {"count": 1, "level_mode": "match"})
      for tier in ("1000", "2000", "3000")],
    *[("channel.subscribe", 1, tier, "spawn_hostile_group", {"count": 1, "level_mode": "match"})
      for tier in ("1000", "2000", "3000")],
    *[("channel.subscription.gift", n, "1000", "spawn_hostile_group", {"count": 5, "level_mode": "fixed15"})
      for n in (1, 2, 4)],
    ("channel.subscription.gift", 10, "1000", "spawn_hostile_group", {"count": 1, "level_mode": "fixed15"}),
])
def test_live_starter_dispatches_once(tmp_path, monkeypatch, kind, amount, tier, effect, params):
    frame = json.loads(Path("app/examples/twitch-cheer.json").read_text())
    frame["metadata"]["subscription_type"] = kind
    frame["payload"]["subscription"]["type"] = kind
    if kind == "channel.subscription.message":
        assert kind in companion.setup.EVENTS
        frame = json.loads(Path("app/examples/twitch-resub.json").read_text())
        frame["payload"]["event"]["tier"] = tier
    else:
        frame["payload"]["event"].update(bits=amount, total=amount, tier=tier, is_gift=False)
    event = companion.twitch_eventsub.notification(frame, broadcaster="100001")
    monkeypatch.setattr(companion, "ready_status", lambda *_: HEARTBEAT)
    monkeypatch.setattr(companion.secrets, "randbelow", lambda n: n - 1 if amount == 1500 else 0)

    class Twitch:
        sent = False

        def poll(self, emit):
            if self.sent:
                raise KeyboardInterrupt
            self.sent = True
            emit(event)
            emit(event)

        def close(self):
            pass

    with closing(companion.connect(tmp_path / "live.db")) as db:
        with pytest.raises(KeyboardInterrupt):
            companion.run(db, tmp_path, twitch=Twitch(), live_starter=True)
        command = json.loads((tmp_path / "command.json").read_text())
        assert command["action"] == effect
        assert command.get("params", {}) == params
        assert db.execute("SELECT count(*) FROM jobs WHERE provider='twitch'").fetchone()[0] == 1


def test_live_pilot_dispatches_only_the_selected_reward_once(tmp_path, monkeypatch):
    reward = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    monkeypatch.setattr(companion, "ready_status", lambda *_: HEARTBEAT)
    with closing(companion.connect(tmp_path / "pilot.db")) as db:
        class Twitch:
            def poll(self, emit):
                if (tmp_path / "command.json").exists():
                    payload = json.loads((tmp_path / "command.json").read_text())
                    assert payload["action"] == "grant_exploration_kit"
                    finish(db, tmp_path, payload["id"])
                    raise KeyboardInterrupt
                event = {**EVENT, "provider": "twitch", "type": "reward", "reward_id": reward}
                emit(dict(event, id="unrelated", reward_id="other"))
                emit(event)
                emit(event)

            def close(self):
                pass

        with pytest.raises(KeyboardInterrupt):
            companion.run(db, tmp_path, twitch=Twitch(), pilot_reward=reward)
        assert [tuple(row) for row in db.execute("SELECT event_id, state FROM jobs")] == [
            (EVENT["id"], "succeeded"),
        ]


def test_guided_connection_keeps_broadcasters_local(tmp_path, monkeypatch):
    from types import SimpleNamespace

    calls = []

    def client(client_id, kinds):
        oauth = SimpleNamespace(broadcaster=None, login=None)

        def authorize(show, *, open_browser):
            oauth.broadcaster, oauth.login = next(accounts)
            calls.append(("authorize", client_id))
        oauth.authorize = authorize
        return SimpleNamespace(oauth=oauth, connection_errors=(OSError,),
                               open=lambda url, subscribe: calls.append((kinds, subscribe)),
                               close=lambda: None)

    accounts = iter([("111", "first"), ("222", "second")])
    monkeypatch.setattr(companion.setup.twitch_eventsub, "live_client", client)
    with closing(companion.connect(tmp_path / "first.db")) as first, closing(
        companion.connect(tmp_path / "second.db")
    ) as second:
        shared = companion.setup.SHARED_CLIENT_ID
        assert companion.setup.connect_twitch(first, shared) == "111"
        assert companion.setup.connect_twitch(second, shared) == "222"
        assert companion.setup.connected_client(first).oauth.broadcaster == "111"
        assert companion.setup.connected_client(second).oauth.broadcaster == "222"
    assert calls == [("authorize", shared), (companion.setup.EVENTS, True)] * 2


@pytest.mark.parametrize("kind,amount", [("bits", 500), ("bits", 1000), ("gift", 5),
                                          ("gift", 15), ("gift", 20)])
def test_special_effects_queue_in_live_mode(tmp_path, kind, amount):
    with closing(companion.connect(tmp_path / "test.db")) as db:
        companion.install_starter(db)
        event = dict(EVENT, provider="twitch", type=kind, amount=amount, tier="1000")
        [job], reason = companion.ingest(db, event, HEARTBEAT, live_starter=True)
        assert reason == "queued"
        assert db.execute("SELECT state FROM jobs WHERE id=?", (job,)).fetchone()[0] == "queued"


def test_all_sphere_tickets(tmp_path, monkeypatch):
    from collections import Counter
    with closing(companion.connect(tmp_path / "test.db")) as db:
        companion.install_starter(db)
        counts = Counter()
        for ticket in range(100):
            monkeypatch.setattr(companion.secrets, "randbelow", lambda size: ticket)
            [job], _ = companion.ingest(db, dict(EVENT, amount=50, id=str(ticket)), HEARTBEAT)
            params = db.execute("SELECT params FROM jobs WHERE id=?", (job,)).fetchone()[0]
            counts[json.loads(params)["item"]] += 1
            db.execute("UPDATE jobs SET state='succeeded' WHERE id=?", (job,))
        assert counts == dict(zip(companion.starter_rules.SPHERES, [25, 20, 16, 14, 10, 7, 5, 3]))


@pytest.mark.parametrize("resub_first", [True, False])
def test_paired_subscription_notices(tmp_path, monkeypatch, resub_first):
    frame = json.loads(Path("app/examples/twitch-resub.json").read_text())
    frame["payload"]["event"]["message"]["text"] = "another month!"
    resub = companion.twitch_eventsub.notification(frame)
    frame["metadata"].update(message_id="direct", subscription_type="channel.subscribe")
    frame["payload"]["subscription"]["type"] = "channel.subscribe"
    frame["payload"]["event"]["is_gift"] = False
    direct = companion.twitch_eventsub.notification(frame)
    first, second = (resub, direct) if resub_first else (direct, resub)
    now = 500
    monkeypatch.setattr(companion.time, "time", lambda: now)
    with closing(companion.connect(tmp_path / "pairs.db")) as db:
        companion.install_starter(db)

        def send(event):
            return companion.ingest(db, event, HEARTBEAT, live_starter=True)[1]

        assert send(first) == "queued"
        assert send(second) == "paired_subscription"
        assert send(second) == "duplicate_event"
        saved = json.loads(db.execute("SELECT payload FROM events WHERE id=?", (resub["id"],)).fetchone()[0])
        assert saved["is_resub"] and saved["cumulative_months"] == 12 and saved["amount"] == 1
        assert "another month!" not in json.dumps(saved)
        assert send(dict(second, id="other", user_id="678")) == "queued"
        assert send(dict(second, id="upgrade", tier="2000")) == "queued"
        assert send(dict(second, id="channel", broadcaster_id="100002")) == "queued"
        now += 121
        assert send(dict(second, id="later")) == "queued"


@pytest.mark.parametrize("old,expected", [(3, 30), (17, 17)])
def test_queue_gap_migrates_only_once(tmp_path, old, expected):
    path = tmp_path / "queue.db"
    with closing(companion.connect(path)) as db:
        db.execute("PRAGMA user_version=2")
        set_values(db, global_gap=old)
    with closing(companion.connect(path)) as db:
        assert companion.settings(db)["global_gap"] == expected
        set_values(db, global_gap=3)
    with closing(companion.connect(path)) as db:
        assert companion.settings(db)["global_gap"] == 3


def test_full_live_burst_keeps_order_past_ttl(tmp_path, monkeypatch):
    now = 100.75
    monkeypatch.setattr(companion.time, "time", lambda: now)
    with closing(companion.connect(tmp_path / "burst.db")) as db:
        companion.install_starter(db)
        jobs = []
        events = [dict(type="gift", amount=1), dict(type="subscription", tier="1000", amount=1),
                  dict(type="bits", amount=100), dict(type="bits", amount=100)]
        for index in range(50):
            event = dict(EVENT, **events[index % len(events)], provider="twitch", id=str(index))
            [job], reason = companion.ingest(db, event, HEARTBEAT, live_starter=True)
            assert reason == "queued"
            jobs.append(job)
        assert companion.ingest(db, event, HEARTBEAT, live_starter=True)[1] == "duplicate_event"
        assert companion.ingest(db, dict(event, id="overflow"), HEARTBEAT, live_starter=True)[1] == "queue_full"
        for index, job in enumerate(jobs):
            if index:
                now += 29.75
                companion.tick(db, tmp_path, HEARTBEAT)
                assert not (tmp_path / "command.json").exists()
                now += .25
            companion.tick(db, tmp_path, HEARTBEAT)
            assert json.loads((tmp_path / "command.json").read_text())["id"] == job
            finish(db, tmp_path, job)
        assert db.execute("SELECT count(*) FROM jobs WHERE state='succeeded'").fetchone()[0] == 50


def test_long_stamina_effect_holds_queue(tmp_path, monkeypatch):
    now = 100
    monkeypatch.setattr(companion.time, "time", lambda: now)
    with closing(companion.connect(tmp_path / "slow.db")) as db:
        companion.install_starter(db)
        [first], _ = companion.ingest(db, dict(EVENT, amount=200), HEARTBEAT)
        [second], _ = companion.ingest(db, dict(EVENT, id="next", amount=100), HEARTBEAT)
        companion.tick(db, tmp_path, HEARTBEAT)
        for now in (130, 160, 190, 220):
            companion.tick(db, tmp_path, HEARTBEAT)
            assert job_state(db, second)[0] == "queued"
        finish(db, tmp_path, first)
        companion.tick(db, tmp_path, HEARTBEAT)
        assert json.loads((tmp_path / "command.json").read_text())["id"] == second

def test_upgrade_previously_shipped_gift_rules(tmp_path):
    path = tmp_path / "upgrade.db"
    with closing(companion.connect(path)) as db:
        companion.install_starter(db)
        for minimum, old in [(10, companion.starter_rules.choice("spawn_hostile_group", count=1, level_mode="bonus10")),
                             (15, companion.starter_rules.choice("instant_death")),
                             (20, companion.starter_rules.choice("remove_party_pal"))]:
            key = f"starter-gift-{minimum}"
            rule = json.loads(db.execute("SELECT payload FROM rules WHERE id=?", (key,)).fetchone()[0])
            rule["choices"] = [old]
            db.execute("UPDATE rules SET payload=? WHERE id=?", (json.dumps(rule), key))
        db.execute("PRAGMA user_version=3")
        db.commit()
    with closing(companion.connect(path)) as db:
        for expected in companion.starter_rules.rules():
            saved = db.execute("SELECT payload FROM rules WHERE id=?", (expected["id"],)).fetchone()[0]
            assert json.loads(saved) == companion.validate_rule(expected)
