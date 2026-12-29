import json, os, sys, time
from pathlib import Path
import pytest
from lupa import LuaRuntime
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.bridge_io import publish, read_status

@pytest.fixture
def bridge(tmp_path):
    lua=LuaRuntime(unpack_returned_tuples=True)
    j=lua.execute(Path('mod/PalChaos/Scripts/json.lua').read_text())
    m=lua.execute(Path('mod/PalChaos/Scripts/bridge.lua').read_text())
    b=m.new(str(tmp_path).replace('\\','/'),j,'session-test','test')
    scheduler=lua.eval('function(f) f() end')
    return tmp_path,b,scheduler

def command(**kw):
    c=dict(v=1,id='id-1',session_id='session-test',action='ping',params={},expires_at=int(time.time())+20); c.update(kw); return c

def run(bridge, data):
    p,b,s=bridge
    (p/'command.json').write_text(json.dumps(data),encoding='utf-8')
    b.poll(s)
    result=json.loads((p/'result.json').read_text()); (p/'result.json').unlink()
    return result

def test_ping_duplicate_and_status(bridge):
    p,b,s=bridge
    assert run(bridge,command())['status']=='succeeded'
    assert run(bridge,command())['code']=='duplicate'
    assert json.loads((p/'status.json').read_text())['ready'] is False

def test_deferred_effect_keeps_mailbox_until_verification(tmp_path):
    lua = LuaRuntime()
    scripts = Path('mod/PalChaos/Scripts')
    bridge = lua.execute((scripts / 'bridge.lua').read_text())
    codec = lua.execute((scripts / 'json.lua').read_text())
    guard, effects = lua.execute("""
        local calls = 0
        return {
            permits = function(id) return id == 'world' end,
            status = function() return {ready = true} end,
        }, {
            spawn_lucky = function()
                calls = calls + 1
                assert(calls == 1)
                local checks = 0
                return function()
                    checks = checks + 1
                    if checks == 2 then return true, 'matched attack' end
                end
            end,
        }
    """)
    instance = bridge.new(str(tmp_path).replace('\\', '/'), codec, 'session-test',
                          'test', guard, effects)
    schedule = lua.eval('function(callback) callback() end')
    request = tmp_path / 'command.json'
    result = tmp_path / 'result.json'
    publish(request, command(action='spawn_lucky', world_session_id='world'))
    for _ in range(2):
        instance.poll(schedule)
        assert request.exists()
        assert not result.exists()
    instance.poll(schedule)
    assert not request.exists()
    assert json.loads(result.read_text())['message'] == 'matched attack'

def test_rejections(bridge):
    for c,code in [(command(v=3),'invalid_version'),(command(session_id='other'),'invalid_session'),(command(expires_at=1),'expired'),(command(action='restore_health'),'unsupported')]:
        assert run(bridge,c)['code']==code


@pytest.mark.parametrize("hit", [True, False])
def test_world_change_preserves_only_recorded_spawn_hit(tmp_path, hit):
    lua = LuaRuntime()
    scripts = Path("mod/PalChaos/Scripts")
    codec = lua.execute((scripts / "json.lua").read_text())
    bridge = lua.execute((scripts / "bridge.lua").read_text())
    guard, effects = lua.eval("""function(hit)
        local guard = {ready = true, status = function() return {} end}
        guard.permits = function() return guard.ready end
        return guard, {spawn_hostile_group = function()
            return function(cancel, collect_evidence)
                assert(cancel and collect_evidence, 'world changed before the next normal poll')
                if hit then return true, 'confirmed hit' end
                return false, 'no damage'
            end
        end}
    end""")(hit)
    instance = bridge.new(tmp_path.as_posix(), codec, "session-test", "test", guard, effects)
    scheduler = lua.eval("function(callback) callback() end")
    publish(tmp_path / "command.json", command(action="spawn_hostile_group",
            world_session_id="world", params={"count": 1, "gift_band": 5}))
    instance.poll(scheduler)
    guard.ready = False
    instance.poll(scheduler)
    result = json.loads((tmp_path / "result.json").read_text())
    assert result["code"] == ("ok" if hit else "world_changed")
    assert result["status"] == ("succeeded" if hit else "unknown")

def test_malformed_and_oversize(bridge):
    p,b,s=bridge
    for raw,code in [('{','malformed'),('x'*8193,'oversized')]:
        (p/'command.json').write_text(raw); b.poll(s)
        assert json.loads((p/'result.json').read_text())['code']==code
        (p/'result.json').unlink()

def test_atomic_mailbox_never_overwrites(tmp_path):
    p=tmp_path/'command.json'; publish(p,{'x':1})
    with pytest.raises(FileExistsError): publish(p,{'x':2})
    assert json.loads(p.read_text())=={'x':1}

def test_result_blocks_command(bridge):
    p,b,s=bridge; (p/'result.json').write_text('{}'); (p/'command.json').write_text(json.dumps(command()))
    b.poll(s); assert (p/'command.json').exists()

def test_stale_status(tmp_path):
    p=tmp_path/'status.json'; p.write_text(json.dumps({'v':1,'heartbeat_at':1}))
    with pytest.raises(ValueError,match='stale'): read_status(p)

def test_bridge_arms_only_current_ready_session(tmp_path):
    lua = LuaRuntime(unpack_returned_tuples=True)
    json_module = lua.execute(Path('mod/PalChaos/Scripts/json.lua').read_text())
    bridge_module = lua.execute(Path('mod/PalChaos/Scripts/bridge.lua').read_text())
    session_module = lua.execute(Path('mod/PalChaos/Scripts/session.lua').read_text(encoding='utf-8-sig'))
    guard = session_module.new(lua.eval("function() return 'world-session' end"))
    instance = bridge_module.new(str(tmp_path).replace('\\', '/'), json_module, 'process-session', 'test', guard)
    schedule = lua.eval('function(callback) callback() end')
    request = dict(v=1, id='one', session_id='process-session', action='arm', params={},
                   world_session_id='world-session', expires_at=int(time.time())+20)
    (tmp_path/'command.json').write_text(json.dumps(request))
    instance.poll(schedule)
    assert json.loads((tmp_path/'result.json').read_text())['code'] == 'not_ready'
    (tmp_path/'result.json').unlink()
    guard.update(lua.table_from({'solo': True, 'world_key': 'world', 'player_key': 'pawn', 'player_valid': True}))
    request['id'] = 'two'
    (tmp_path/'command.json').write_text(json.dumps(request))
    instance.poll(schedule)
    assert json.loads((tmp_path/'result.json').read_text())['code'] == 'armed'
    guard.update(None)
    assert not guard.permits('world-session')


@pytest.mark.parametrize(("count", "fail_index", "player_level", "gift_band", "expected_level"), [
    (1, 0, 1, None, 5), (2, 0, 12, None, 12), (5, 0, 12, None, 12),
    (10, 0, 12, None, 12), (10, 2, 12, None, 12), (10, -2, 12, None, 12),
    (1, 0, 30, None, 30), (1, 0, 30, 2, 35), (1, 0, 30, 5, 40),
    (1, 0, 1, "match", 1), (5, 0, 54, "fixed15", 15), (1, 0, 61, "fixed15", 15),
    (1, 0, 72, "bonus10", 80), (1, 0, 15, "bonus10", 25),
    (1, 0, 72, 5, 75), (1, 0, 78, 5, 78),
])
def test_group_waits_for_each_member_and_never_repeats_partial(
        tmp_path, count, fail_index, player_level, gift_band, expected_level):
    lua = LuaRuntime()
    scripts = Path("mod/PalChaos/Scripts")
    game = lua.execute((scripts / "game.lua").read_text(encoding="utf-8-sig"))
    codec = lua.execute((scripts / "json.lua").read_text())
    bridge = lua.execute((scripts / "bridge.lua").read_text())
    guard, get_calls = lua.eval("""function(game, fail_index, player_level, gift_band, expected_level)
            function StaticFindObject()
                return {GetGameSetting=function(_, player)
                    assert(player and player.GetCharacterParameterComponent)
                    return {IsValid=function() return true end, CharacterMaxLevel=80}
                end}
            end
            local calls = 0
            local seen = {}
            local previous
            local function stub(index, count, species, level, evidence)
                assert(index == 1 or previous.ready)
                previous = evidence
                if gift_band == 2 then
                    assert(species == 'FlameBuffalo')
                elseif gift_band == 5 then
                    assert(species == 'ElecPanda')
                else
                    assert(species == 'Boar' or species == 'Kitsunebi' or species == 'Garm')
                end
                assert(level == expected_level)
                if index <= 3 then assert(not seen[species]) end
                seen[species] = true
            calls = calls + 1
            if index == -fail_index then return false, 'no walkable floor' end
            local checks = 0
            return function(cancel)
                if cancel then return false end
                checks = checks + 1
                if checks == 1 then return nil end
                evidence.spawned = index ~= fail_index
                evidence.ready = evidence.spawned
                evidence.targeted = index ~= fail_index
                if index == 1 then evidence.damage = 10 end
                return index ~= fail_index, 'evidence for Pal ' .. index
            end
        end
            assert(debug.setupvalue(game.spawn_lucky, 1, stub) == 'spawn_hostile_member')
            for index = 1, math.huge do
                local name = debug.getupvalue(game.spawn_hostile_group, index)
                if name == 'local_player' then
                    debug.setupvalue(game.spawn_hostile_group, index, function()
                        return nil, {GetCharacterParameterComponent = function()
                            return {IsValid = function() return true end,
                                    GetLevel = function() return player_level end}
                        end}
                    end)
                    break
                end
                assert(name, 'local_player upvalue missing')
            end
        return {permits = function(world) return world == 'world' end,
                status = function() return {ready = true} end}, function() return calls end
    end""")(game, fail_index, player_level, gift_band, expected_level)
    instance = bridge.new(tmp_path.as_posix(), codec, "session-test", "test", guard, game)
    scheduler = lua.eval("function(f) f() end")
    request = tmp_path / "command.json"
    result = tmp_path / "result.json"
    params = {"count": count}
    if gift_band:
        params["level_mode" if isinstance(gift_band, str) else "gift_band"] = gift_band
    publish(request, command(action="spawn_hostile_group", world_session_id="world", params=params))
    instance.poll(scheduler)
    instance.poll(scheduler)
    assert not result.exists()
    for _ in range(2 * count + 1):
        if result.exists():
            break
        instance.poll(scheduler)
    answer = json.loads(result.read_text())
    assert answer["status"] == ("unknown" if fail_index else "succeeded")
    if fail_index < 0:
        assert "Pal 2: no walkable floor" in answer["message"]
    assert get_calls() == (abs(fail_index) or count)
    assert not request.exists()
    result.unlink()
    assert run((tmp_path, instance, scheduler), command(
        action="spawn_hostile_group", world_session_id="world", params=params))["code"] == "duplicate"
    assert get_calls() == (abs(fail_index) or count)


@pytest.mark.parametrize(("percent", "seconds", "reduced", "cancel"), [
    (25, 30, 90, False),
    (50, 120, 60, False),
    (50, 120, 60, True),
])
def test_stamina_modifier_restores_on_expiry_or_world_change(tmp_path, percent, seconds, reduced, cancel):
    lua = LuaRuntime(unpack_returned_tuples=True)
    scripts = Path("mod/PalChaos/Scripts")
    game = lua.execute((scripts / "game.lua").read_text(encoding="utf-8-sig"))
    codec = lua.execute((scripts / "json.lua").read_text())
    bridge = lua.execute((scripts / "bridge.lua").read_text())
    guard, set_time, maximum, refresh = lua.execute("""
        local time, ready = 100, true
        local component = {MaxSPBuffRate = 1, IsValid = function() return true end,
            GetFullName = function() return 'Component test.component' end,
            GetAddress = function() return 123 end,
            IsDead = function() return false end, IsDying = function() return false end,
            GetMaxSP = function(self) return 120 * self.MaxSPBuffRate end}
        local pawn = {IsValid = function() return true end,
            GetAddress = function() return 456 end,
            GetCharacterParameterComponent = function() return component end}
        FindAllOf = function()
            return {{Pawn = pawn, IsValid = function() return true end,
                IsLocalPlayerController = function() return true end,
                HasAuthority = function() return true end}}
        end
        StaticFindObject = function(path)
            if path == 'test.component' then return component end
            return {IsValid = function() return true end,
                Convert_FixedPoint64ToFloat = function(_, value) return value end,
                IsMultiplayer = function() return not ready end,
                GetRealTimeSeconds = function() return time end}
        end
        return {permits = function() return ready end, status = function() return {ready = ready} end},
            function(now, state) time, ready = now, state end,
            function() return component:GetMaxSP() end,
            function(rate) component.MaxSPBuffRate = rate end
    """)
    instance = bridge.new(tmp_path.as_posix(), codec, "session-test", "test", guard, game)
    scheduler = lua.eval("function(f) f() end")
    publish(tmp_path / "command.json", command(action="reduce_stamina", world_session_id="world",
                                                params={"percent": percent, "seconds": seconds}))
    instance.poll(scheduler)
    assert maximum() == reduced
    set_time(100 + seconds - .1, True)
    refresh(1)
    game.tick_effects()
    assert maximum() == reduced
    instance.poll(scheduler)
    assert maximum() == reduced
    refresh(0)
    game.tick_effects()
    assert maximum() == reduced
    assert json.loads((tmp_path / "result.json").read_text())["code"] == "ok"
    assert game.timed_effect_active()
    set_time(100 + seconds if not cancel else 100 + seconds - .05, not cancel)
    game.tick_effects()
    assert not game.timed_effect_active()
    assert maximum() == 120


@pytest.mark.parametrize("selected", range(1, 6))
def test_permanent_upgrade_adds_one_native_point_without_spending_or_capping(selected):
    lua = LuaRuntime(unpack_returned_tuples=True)
    game = lua.execute(Path("mod/PalChaos/Scripts/game.lua").read_text(encoding="utf-8-sig"))
    read = lua.execute("""
        local values = {100000, 100000, 100000, 100000, 100000}
        local names = {'StatusPointName_AddMaxHP', 'StatusPointName_AddMaxSP',
            'StatusPointName_AddPower', 'StatusPointName_AddWorkSpeed',
            'StatusPointName_AddMaxInventoryWeight'}
        local define = {IsValid = function() return true end}
        for index, name in ipairs(names) do define[name] = function() return index end end
        local parameter = {IsValid = function() return true end,
            GetStatusPoint = function(_, key) return values[key] end,
            SetStatusPoint = function(_, key, points) values[key] = points end,
            GetUnusedStatusPoint = function() return 0 end}
        FindAllOf = function()
            return {{IsValid = function() return true end, HasAuthority = function() return true end,
                IsLocalPlayerController = function() return true end, Pawn = {
                    IsValid = function() return true end,
                    GetCharacterParameterComponent = function()
                        return {IsValid = function() return true end,
                            GetIndividualParameter = function() return parameter end}
                    end}}}
        end
        define.UpdatePlayerCharacterParameter = function() end
        StaticFindObject = function() return define end
        math.random = function(size) assert(size == 5); return selected end
        return function(index) return values[index] end
    """)
    lua.globals().selected = selected
    for increment in (1, 2):
        success, _ = game.upgrade_random_stat()
        assert success
        assert [read(index) for index in range(1, 6)] == [
            100000 + (increment if selected == index else 0) for index in range(1, 6)
        ]


@pytest.mark.parametrize(("level", "expected"), [
    (1, "WeakerBow"), (6, "WeakerBow"), (7, "Bow_Triple"),
    (9, "Bow_Triple"), (10, "BowGun"), (24, "BowGun"), (25, "HandGun_Default"),
    (41, "HandGun_Default"), (42, "AssaultRifle_Default1"),
    (63, "AssaultRifle_Default1"), (64, "SkyBow"), (74, "SkyBow"),
    (75, "ElectricArcAssaultRifle"), (85, "ElectricArcAssaultRifle"),
])
def test_weapon_reward_uses_native_unlock_boundary_and_preflights_inventory(level, expected):
    lua = LuaRuntime(unpack_returned_tuples=True)
    game = lua.execute(Path("mod/PalChaos/Scripts/game.lua").read_text(encoding="utf-8-sig"))
    set_space, granted = lua.execute("""
        local function valid() return true end
        local levels = {Battle_RangeWeapon_Bow1=3, Battle_RangeWeapon_Bow3=10,
            Battle_RangeWeapon_BowGun=13, Battle_RangeWeapon_HandGun=28,
            Battle_RangeWeapon_AssaultRifle=45, SkyBow=67, ElectricArcAssaultRifle=78}
        local counts, equipped, issued = {}, {}, {}
        local spaces, auto_equip = 1, false
        local inventory = {IsValid=valid}
        local slot = {IsEmpty=valid}
        local array = {ForEach=function(_, call)
            for i=1,spaces do call(i, {get=function() return slot end}) end
        end}
        local container = {IsValid=valid, GetAddress=function() return 123 end, ItemSlotArray=array}
        function inventory:TryGetContainerFromStaticItemID(_, out)
            out.OutContainer = container
            return true
        end
        function inventory:TryGetContainerFromInventoryType(_, out)
            out.OutContainer = {IsValid=valid, ItemSlotArray={ForEach=function(_, call)
                    if auto_equip then call(1, {get=function() return slot end}) end
                end},
                GetItemStackCount64=function(_, id) return equipped[id] or 0 end}
            return true
        end
        function inventory:AddItem_ServerInternal(id, count)
            local target = auto_equip and count == 1 and equipped or counts
            target[id] = (target[id] or 0) + count
            issued[#issued+1] = id
        end
        local pawn = {IsValid=valid, GetCharacterParameterComponent=function()
            return {IsValid=valid, GetLevel=function() return player_level end}
        end}
        local player = {IsValid=valid, IsLocalPlayerController=valid, HasAuthority=valid, Pawn=pawn,
            PlayerState={IsValid=valid, GetInventoryData=function() return inventory end,
                GetTechnologyData=function()
                    return {IsValid=valid, GetTechlonogyBaseData=function(_, id)
                        return {LevelCap=levels[id]}
                    end}
                end}}
        FindAllOf = function() return {player} end
        FName = function(id) return id end
        StaticFindObject = function()
            return {IsValid=valid, GetItemIDManager=function()
                return {IsValid=valid, GetStaticItemData=function()
                    return {IsValid=valid, GetMaxStackCount=function() return 999 end}
                end}
            end, CountLocalPlayerInventoryItemNum64=function(_, _, id) return counts[id] or 0 end}
        end
        return function(value, equip) spaces, auto_equip = value, equip end,
            function() return issued[1], issued[2] end
    """)
    lua.globals().player_level = level
    success, _ = game.grant_level_weapon()
    assert not success and granted() == (None, None)
    local_auto_equip = level % 2 == 0
    set_space(1 if local_auto_equip else 2, local_auto_equip)
    success, _ = game.grant_level_weapon()
    weapon, ammo = granted()
    assert success and weapon == expected and ammo


def test_exploration_kit_reserves_shared_slots_and_confirms_every_item():
    lua = LuaRuntime(unpack_returned_tuples=True)
    game = lua.execute(Path("mod/PalChaos/Scripts/game.lua").read_text(encoding="utf-8-sig"))
    set_slots, counts = lua.execute("""
        local amounts = {Baked_Berries=7, Potion=0, PalSphere=0}
        local empty = 1
        local function valid() return true end
        local stack = {IsEmpty=function() return false end, GetStackCount=function() return 7 end,
            GetItemId=function()
                return {StaticId={ToString=function() return 'Baked_Berries' end}}
            end}
        local blank = {IsEmpty=valid}
        local container = {IsValid=valid, GetAddress=function() return 123 end,
            GetItemStackCount64=function(_, id) return amounts[id] end,
            ItemSlotArray={ForEach=function(_, visit)
                visit(1, {get=function() return stack end})
                for i=1,empty do visit(i+1, {get=function() return blank end}) end
            end}}
        local inventory = {IsValid=valid, TryGetContainerFromStaticItemID=function(_, _, out)
            out.OutContainer = container
            return true
        end, AddItem_ServerInternal=function(_, id, count) amounts[id] = amounts[id] + count end}
        FindAllOf = function() return {{IsValid=valid, IsLocalPlayerController=valid,
            HasAuthority=valid, Pawn={IsValid=valid}, PlayerState={IsValid=valid,
                GetInventoryData=function() return inventory end}}} end
        StaticFindObject = function() return {IsValid=valid, GetItemIDManager=function()
            return {IsValid=valid, GetStaticItemData=function()
                return {IsValid=valid, GetMaxStackCount=function() return 999 end}
            end}
        end} end
        FName = function(id) return id end
        return function(n) empty = n end, function()
            return amounts.Baked_Berries, amounts.Potion, amounts.PalSphere
        end
    """)
    success, _ = game.grant_exploration_kit()
    assert not success and counts() == (7, 0, 0)
    set_slots(2)
    success, _ = game.grant_exploration_kit()
    assert success and counts() == (27, 5, 10)

@pytest.mark.parametrize(('spawned', 'targeted', 'hits', 'cancel', 'expected'), [
    (5, 5, 1, False, True),
    (5, 4, 1, True, False),
    (4, 4, 1, True, False),
    (5, 5, 0, True, False),
    (5, 5, 1, True, True),
])
@pytest.mark.parametrize('knockback', [False, True])
def test_group_reports_distinct_evidence_counts(spawned, targeted, hits, cancel, expected, knockback):
    lua = LuaRuntime(unpack_returned_tuples=True)
    game = lua.execute(Path('mod/PalChaos/Scripts/game.lua').read_text(encoding='utf-8-sig'))
    setup = lua.eval('''function(game, spawned, targeted, hits, knockback)
        local function stub(index, count, species, level, evidence)
            if knockback and index == 2 then
                knockback = false
                evidence.wait_for_ground = true
                return false, 'player must be standing on the ground'
            end
            return function(cancel)
                if not cancel then
                    evidence.spawned = index <= spawned
                    evidence.ready = evidence.spawned
                    evidence.targeted = index <= targeted
                    if index <= hits then evidence.damage = 1 end
                end
                return nil
            end
        end
        assert(debug.setupvalue(game.spawn_lucky, 1, stub) == 'spawn_hostile_member')
        for i = 1, math.huge do
            local name = debug.getupvalue(game.spawn_hostile_group, i)
            if name == 'local_player' then
                debug.setupvalue(game.spawn_hostile_group, i, function()
                    return nil, {GetCharacterParameterComponent = function()
                        return {IsValid = function() return true end, GetLevel = function() return 5 end}
                    end}
                end)
                break
            end
            assert(name)
        end
        return game.spawn_hostile_group({count = 5})
    end''')
    poll = setup(game, spawned, targeted, hits, knockback)
    for _ in range(5 + int(knockback)):
        result = poll(False, False)
        if result and result[0] is not None:
            break
    else:
        result = poll(True, True)
    assert result[0] is expected
    assert f'Spawned {spawned}/5; targeted player {targeted}/5; confirmed hits {hits}/5' in result[1]


@pytest.mark.parametrize("setting", ["true", "nil", "0", '"false"', "false"])
def test_defeat_requires_explicit_non_hardcore(setting):
    lua = LuaRuntime(unpack_returned_tuples=True)
    game = lua.execute(Path("mod/PalChaos/Scripts/game.lua").read_text(encoding="utf-8-sig"))
    lua.globals().game = game
    lua.execute("""
        kills = 0
        local yes = function() return true end
        local component = {IsValid=yes, IsDead=function() return kills > 0 end,
                           IsDying=function() return false end}
        local pawn = {IsValid=yes, GetCharacterParameterComponent=function() return component end}
        local controller = {IsValid=yes, IsLocalPlayerController=yes, HasAuthority=yes,
                            Pawn=pawn, SelfKillPlayer=function() kills=kills+1 end}
        function FindAllOf() return {controller} end
        function StaticFindObject()
            return {GetOptionWorldSettings=function() return {bHardcore=""" + setting + """} end}
        end
        function game.spawn_hostile_group(params)
            assert(params.count == 1 and params.level_mode == 'bonus10')
            return 'fallback'
        end
    """)
    result = game.player_defeat()
    assert lua.globals().kills == int(setting == "false")
    if setting == "false":
        assert result(True)[0] is True
    elif setting == "true":
        assert result == "fallback"
    else:
        assert result[0] is False


@pytest.mark.parametrize("expire", ["time", "death", "travel", "multiplayer"])
def test_movement_refresh_and_cleanup(expire):
    lua = LuaRuntime(unpack_returned_tuples=True)
    game = lua.execute(Path("mod/PalChaos/Scripts/game.lua").read_text())
    lua.execute("""
        now, reason = 0, ''
        local function yes() return true end
        local flags = {IsValid=yes}
        for _, row in ipairs({{'SetMoveDisableFlag','IsMoveDisabled'},
            {'SetJumpDisableFlag','IsJumpDisabled'}, {'SetStepDisableFlag','IsStepDisabled'},
            {'SetDisableRide','IsDisableRide'}}) do
            flags[row[1]] = function(_, key, on)
                assert(key == 'PalChaosImmobilize')
                flags[row[2]] = function() return on end
            end
        end
        function locked(on)
            return flags:IsMoveDisabled()==on and flags:IsJumpDisabled()==on
                and flags:IsStepDisabled()==on and flags:IsDisableRide()==on
        end
        function FName(key) return key end
        local pawn = {IsValid=yes, GetAddress=function() return 1 end,
            CharacterMovement=flags, ['Rider Component']=flags,
            GetCharacterParameterComponent=function() return {IsValid=yes,
                IsDead=function() return reason=='death' end, IsDying=function() return false end} end}
        controller = {IsValid=yes, IsLocalPlayerController=yes, HasAuthority=yes, Pawn=pawn}
        function FindAllOf() return {controller} end
        function StaticFindObject() return {GetRealTimeSeconds=function() return now end,
            IsMultiplayer=function() return reason=='multiplayer' end} end
    """)
    assert game.immobilize()[0]
    lua.globals().now = 20
    assert game.immobilize()[0]
    lua.globals().now = 49
    game.tick_effects()
    assert lua.globals().locked(True)
    lua.globals().reason = expire
    lua.execute("if reason=='travel' then controller.Pawn=nil elseif reason=='time' then now=50 end")
    game.tick_effects()
    assert lua.globals().locked(False) and not game.timed_effect_active()


@pytest.mark.parametrize("mode", ["summoned", "riding", "random", "missing", "empty", "blocked", "wrong_ai", "timeout", "standby", "inactive_ai", "spawn_error", "no_group", "refused", "changed_group", "not_wild"])
def test_party_release_uses_original_individual(mode):
    lua = LuaRuntime(unpack_returned_tuples=True)
    game = lua.execute(Path("mod/PalChaos/Scripts/game.lua").read_text(encoding="utf8"))
    lua.globals().mode = mode
    lua.execute("""
        local function yes() return true end
        local function no() return false end
        local obj = {IsValid=yes, HasAuthority=yes, IsLocalPlayerController=yes,
            IsRiding=function() return mode=='riding' end, IsMultiplayer=no,
            GetAddress=function() return 123 end, GetFullName=function() return 'Actor world' end,
            IsMovingOnGround=yes, K2_FindFloor=function(_,_,f) f.bWalkableFloor=true f.bBlockingHit=true end,
            K2_GetActorLocation=function() return {X=0,Y=0,Z=0} end,
            GetActorForwardVector=function() return {X=1,Y=0} end,
            GetMaxOtomoNum=function() return 5 end, IsLocked=no, IsDead=no, IsDying=no,
            IsOtomo=no,IsPlayersOtomo=no,CanDropOtomoPal_ForLocalPlayer=yes,
            GetLevel=function() return 6 end, ToString=function() return mode=='wrong_ai' and 'other' or 'BP_MonsterAIController_Wild_C' end,
            SaveParameter={OwnerPlayerUId={A=2,B=3,C=4,D=5},IsPlayer=false}}
        obj.CharacterMovement,obj.Pawn,obj.Controller=obj,obj,obj
        for _,k in ipairs({'GetWorld','GetClass','GetFName','GetOtomoHolderComponent','GetCharacterManager',
            'TryGetIndividualParameter','GetOtomoIndividualCharacterSlot','GetCharacterParameterComponent',
            'GetIndividualParameter','GetHandle','GetCharacterID'}) do obj[k]=function() return obj end end
        local live=mode=='summoned'
        occupied=mode~='empty'
        function obj:GetOtomoIndividualHandle(i) if occupied and i==4 then return self end end
        function obj:TryGetSpawnedOtomoHandle()
            if mode=='missing' then return {IsValid=yes,GetAddress=function() return 345 end} end
            if live then return self end
        end
        function obj:InactivateCurrentOtomo() live=false end
        function obj:TryGetIndividualActor() if live or spawned or (mode=='standby' and occupied) then return self end end
        function obj:GetSlotId() return {SlotIndex=4} end
        function obj:Tmp_EmptySlot(id) assert(not spawned and id.SlotIndex==4) occupied=mode=='blocked' end
        function obj:SpawnCharacterByHandle(h,opts) assert(h==obj and not occupied and opts.ControllerClass==obj)
            if mode=='spawn_error' then error('spawn failed') end
            spawned=true end
        function obj:DespawnCharacterByHandle(h) assert(h==obj) spawned=false end
        function obj:AddOtomoHandleToFreeSlot(h) assert(h==obj and self.SaveParameter.OwnerPlayerUId.A==2) occupied=true return true end
        function obj:IsInactiveOtomo() return not live end
        function obj:SetActiveAI(v) active=v end
        function obj:IsActiveAI() return active and mode~='inactive_ai' end
        function obj:PlayDefaultAction() assert(active) playing=true end
        function obj:GetAIActionComponent() return self end
        action={IsValid=yes,InitEnd=true,SpawnedPosition={},SpawnerLocation={},IsTickStop=true,
            GetClass=function(self) return self end,GetFName=function(self) return self end,
            ToString=function() return 'BP_AIAction_WildLife_C' end}
        function obj:GetCurrentAction_BP() if playing then return action end end
        local neutral={A=9,B=8,C=7,D=6}
        local guild={A=2,B=1,C=4,D=3}
        local resident={IsValid=yes,IsDead=no,GetGroupType=function() return 1 end,
            GetGroupId=function() return neutral end}
        local animal={IsValid=yes,HasAuthority=yes,GetIndividualParameter=function() return resident end,
            GetCharacterParameterComponent=function(self) return self end}
        function obj:GetGroupType() return transferred and 1 or 4 end
        function RegisterHook(path,fn) if path:find('OnDamage') then hit=fn end end
        function ExecuteInGameThread(fn) fn() end
        function obj:AddTargetPlayer_ForEnemy(player) assert(player==self) end
        function obj:ForceBattleStartToTarget(player) assert(player==self) retaliation=(retaliation or 0)+1 end
        function strike(amount,other)
            local attacker=other and {IsValid=yes,GetFullName=function() return 'Other' end} or obj
            hit(nil,{get=function() return {Attacker=attacker,Defender=obj,ActualDamage=amount} end})
        end
        obj.SaveParameter.SlotId={SlotIndex=4,ContainerId={ID={A=9,B=8,C=7,D=6}}}
        obj.SaveParameter.OldOwnerPlayerUIds={guild,Empty=function(self) assert(transferred) self[1]=nil end}
        function obj:IsWildNPC(actor)
            checkedWild=true
            local slot=self.SaveParameter.SlotId
            return actor==obj and mode~='not_wild' and transferred and slot.SlotIndex==-1
                and slot.ContainerId.ID.A==0 and #self.SaveParameter.OldOwnerPlayerUIds==0
        end
        function obj:GetGroupId() return transferred and neutral or guild end
        function obj:GetWildGroupGuid() if mode=='changed_group' and spawned then return guild end return neutral end
        function obj:GetDistanceTo() return 100 end
        function obj:IsSpawned() return mode~='no_group' end
        function obj:AddGroupCharacterByGroupId(h,id)
            assert(h==obj and id.A==9 and not occupied and playing and not action.IsTickStop)
            assert(self.SaveParameter.OwnerPlayerUId.A==0)
            transferred=mode~='refused'
        end
        function FindAllOf(kind)
            if kind=='BP_MonsterAIController_Wild_C' then return {{IsValid=yes,Pawn=animal}} end
            return {obj}
        end
        function StaticFindObject() return obj end
        pal=obj
    """)
    result = game.release_pal()
    if mode in ("empty", "missing", "riding", "no_group"):
        assert result[0] is False and not lua.globals().spawned
        return
    for tick in range(6):
        outcome = result(mode == "timeout" and tick == 2 or tick == 5)
        if outcome is not None:
            break
    state = lua.globals()
    if mode == "not_wild":
        assert outcome[0] is False and state.checkedWild and not state.occupied
    elif mode in ("blocked", "wrong_ai", "timeout", "inactive_ai", "spawn_error", "refused", "changed_group"):
        assert outcome[0] is False
        assert state.occupied and not state.spawned
        assert state.pal.SaveParameter.OwnerPlayerUId.A == 2
        assert len(state.pal.SaveParameter.OldOwnerPlayerUIds) == 1
    else:
        assert outcome[0] is True and state.checkedWild
        assert not state.occupied and state.spawned and state.playing and state.transferred
        assert state.pal.SaveParameter.OwnerPlayerUId.A == 0
        assert state.action.SpawnedPosition.X == state.action.SpawnerLocation.X == 0
        assert state.action.WalkingRadius > 0 and not state.action.IsTickStop
        state.strike(0, False)
        state.strike(10, True)
        assert not state.retaliation
        state.strike(10, False)
        state.strike(10, False)
        assert state.retaliation == 1


@pytest.mark.parametrize("level", [0, 4, 5])
def test_wanted_bonus_requires_confirmed_cap(level):
    lua = LuaRuntime(unpack_returned_tuples=True)
    game = lua.execute(Path("mod/PalChaos/Scripts/game.lua").read_text(encoding="utf-8-sig"))
    lua.globals().game = game
    lua.globals().level = level
    lua.execute("""
        local function yes() return true end
        local handle = {IsValid=yes, GetIndividualID=function() return 1 end}
        local pawn = {IsValid=yes, GetCharacterParameterComponent=function()
            return {IndividualHandle=handle}
        end}
        function FindAllOf()
            return {{IsValid=yes, IsLocalPlayerController=yes, HasAuthority=yes, Pawn=pawn}}
        end
        local police = {IsValid=yes, SpawnedPoliceWantedLevels={ForEach=function(_, visit)
            visit(1, {get=function() return level end})
        end}, SpawnedPolices={ForEach=function() end}}
        local law = {IsValid=yes, GetClass=function(self) return self end,
            GetFName=function(self) return self end,
            ToString=function() return 'BP_WorldSecurityLaw_KillPolice_C' end}
        local security = {IsValid=yes, GetPoliceSpawner=function() return police end,
            Laws={ForEach=function(_, visit) visit(1, {get=function() return law end}) end}}
        function StaticFindObject()
            return {IsWantedCharacter=yes, GetWorldSecuritySystem=function() return security end}
        end
        now = 100
        os.time = function() return now end
        spawns = 0
        game.spawn_hostile_group = function(params)
            assert(params.count == 1 and params.level_mode == 'bonus10')
            spawns = spawns + 1
            return true, 'bonus'
        end
    """)
    result = game.wanted()
    if level == 4:
        lua.globals().now = 113
        assert result(False) == (False, "PIDF increase unconfirmed")
    elif level == 0:
        assert result == (False, "PIDF level unavailable")
    else:
        assert result == (True, "bonus")
    assert lua.globals().spawns == int(level == 5)

def test_lucky_quivern_is_fixed_level_five():
    lua = LuaRuntime()
    game = lua.execute(Path("mod/PalChaos/Scripts/game.lua").read_text())
    lua.eval("""function(game)
        local calls = 0
        local function spawn(index, count, species, level, evidence, lucky)
            calls = calls + 1
            assert(index == 1 and count == 1 and species == 'SkyDragon')
            assert(level == 5 and lucky == true)
            return true
        end
        assert(debug.setupvalue(game.spawn_lucky, 1, spawn) == 'spawn_hostile_member')
        assert(game.spawn_lucky() and calls == 1)
    end""")(game)
