-- Game-thread observation and effects for the local solo player.
local M = {}
local stamina_tick, movement_tick, movement_refresh

function M.tick_effects()
    if movement_tick then movement_tick() end
    if stamina_tick then stamina_tick() end
end

function M.timed_effect_active()
    return stamina_tick ~= nil or movement_tick ~= nil
end

-- While mounted the controller possesses the Pal. The rider still identifies
-- the same player session and owns the player's stats and party.
local function player_character(controller)
    if controller.IsRiding and controller:IsRiding() and controller.GetRiderCharacter then
        return controller:GetRiderCharacter()
    end
    return controller.Pawn
end

function M.observe()
    local ok, observation = pcall(function()
        local controllers = FindAllOf('PlayerController') or {}
        local found
        for _, controller in ipairs(controllers) do
            if controller:IsValid() and controller:IsLocalPlayerController() then
                if found then return nil end
                local pawn = player_character(controller)
                if not pawn or not pawn:IsValid() then return nil end
                local parameters = pawn:GetCharacterParameterComponent()
                if not parameters or not parameters:IsValid()
                    or parameters:IsDead() ~= false or parameters:IsDying() ~= false then
                    return nil
                end
                local controller_world = controller:GetWorld()
                local pawn_world = pawn:GetWorld()
                if not controller_world:IsValid() or not pawn_world:IsValid() then return nil end
                local world_name = controller_world:GetFullName()
                if world_name ~= pawn_world:GetFullName() then return nil end
                local utility = StaticFindObject('/Script/Pal.Default__PalUtility')
                if not utility:IsValid() or utility:IsMultiplayer(pawn) ~= false then return nil end
                found = {solo = true, world_key = world_name, player_valid = true,
                    player_key = pawn:GetFullName()}
            end
        end
        return found
    end)
    if ok then return observation end
    return nil
end

local function local_player()
    local controllers = FindAllOf('PlayerController') or {}
    for _, controller in ipairs(controllers) do
        if controller:IsValid() and controller:IsLocalPlayerController() then
            local pawn = player_character(controller)
            if not pawn or not pawn:IsValid() then return nil end
            return controller, pawn
        end
    end
end

-- These are the normal player point keys exposed by PalDefine.
local player_stats = {
    {'Health', 'StatusPointName_AddMaxHP'},
    {'Stamina', 'StatusPointName_AddMaxSP'},
    {'Attack', 'StatusPointName_AddPower'},
    {'Work Speed', 'StatusPointName_AddWorkSpeed'},
    {'Weight', 'StatusPointName_AddMaxInventoryWeight'},
}

local function player_stat_points()
    local controller, pawn = local_player()
    if not controller or controller:HasAuthority() ~= true then return nil end
    local component = pawn:GetCharacterParameterComponent()
    if not component or not component:IsValid() then return nil end
    local parameter = component:GetIndividualParameter()
    local define = StaticFindObject('/Script/Pal.Default__PalDefine')
    if not parameter or not parameter:IsValid() or not define:IsValid() then return nil end
    local names, points = {}, {}
    for index, stat in ipairs(player_stats) do
        names[index] = define[stat[2]](define)
        points[index] = parameter:GetStatusPoint(names[index])
        if math.type(points[index]) ~= 'integer' then return nil end
    end
    return parameter, names, points, pawn, component
end

function M.upgrade_random_stat()
    local parameter, names, before, pawn = player_stat_points()
    if not parameter then return false, 'player stat points unavailable' end
    local selected = math.random(#player_stats)
    local point = before[selected]
    -- The native setter accepts an int32. Avoid overflow at its representation limit.
    if point >= 2147483647 then return false, 'native stat counter exhausted' end
    local utility = StaticFindObject('/Script/Pal.Default__PalUtility')
    if not utility:IsValid() then return false, 'player stat refresh unavailable' end
    local unused = parameter:GetUnusedStatusPoint()
    parameter:SetStatusPoint(names[selected], point + 1)
    utility:UpdatePlayerCharacterParameter(pawn)
    for index, name in ipairs(names) do
        local expected = before[index] + (index == selected and 1 or 0)
        if parameter:GetStatusPoint(name) ~= expected then
            return false, 'native stat point change could not be confirmed'
        end
    end
    if parameter:GetUnusedStatusPoint() ~= unused then
        return false, 'native unused stat point balance changed'
    end
    local message = string.format('%s normal stat points %d -> %d', player_stats[selected][1], point, point + 1)
    print('[PalChaos] ' .. message .. '\n')
    return true, message
end

local function authoritative_inventory(controller)
    if controller:HasAuthority() ~= true then return nil end
    local state = controller.PlayerState
    if not state or not state:IsValid() then return nil end
    local inventory = state:GetInventoryData()
    if inventory and inventory:IsValid() then return inventory end
end

-- Crafting unlock levels come from the running game's technology data.
-- The shortlist covers early bows, firearms, and endgame weapons.
local weapon_rewards = {
    {name = 'Old Bow', item = 'WeakerBow', ammo = 'Arrow', tech = 'Battle_RangeWeapon_Bow1', rounds = 15},
    {name = 'Three Shot Bow', item = 'Bow_Triple', ammo = 'Arrow', tech = 'Battle_RangeWeapon_Bow3', rounds = 15},
    {name = 'Crossbow', item = 'BowGun', ammo = 'Arrow', tech = 'Battle_RangeWeapon_BowGun', rounds = 15},
    {name = 'Handgun', item = 'HandGun_Default', ammo = 'HandgunBullet', tech = 'Battle_RangeWeapon_HandGun', rounds = 24},
    {name = 'Assault Rifle', item = 'AssaultRifle_Default1', ammo = 'AssaultRifleBullet', tech = 'Battle_RangeWeapon_AssaultRifle', rounds = 60},
    {name = 'Mechanical Bow', item = 'SkyBow', ammo = 'SkyBowArrow', tech = 'SkyBow', rounds = 15},
    {name = 'Plasma Rifle', item = 'ElectricArcAssaultRifle', ammo = 'ElectricArcAssaultRifleBullet',
        tech = 'ElectricArcAssaultRifle', rounds = 30},
}

local function weapon_choices(technology, manager, level)
    local chosen
    for _, reward in ipairs(weapon_rewards) do
        local recipe = technology:GetTechlonogyBaseData(FName(reward.tech))
        local unlock = recipe.LevelCap
        if unlock > 0 and unlock <= level + 3 and (not chosen or unlock >= chosen.unlock) then
            local item, ammo = FName(reward.item), FName(reward.ammo)
            local item_data, ammo_data = manager:GetStaticItemData(item), manager:GetStaticItemData(ammo)
            if item_data and item_data:IsValid() and ammo_data and ammo_data:IsValid() then
                chosen = {reward = reward, unlock = unlock, item = item, ammo = ammo,
                    ammo_stack = ammo_data:GetMaxStackCount()}
            end
        end
    end
    return chosen
end

local function has_weapon_reward_space(inventory, loadout, choice)
    local weapon_out, ammo_out = {}, {}
    if inventory:TryGetContainerFromStaticItemID(choice.item, weapon_out) ~= true
        or inventory:TryGetContainerFromStaticItemID(choice.ammo, ammo_out) ~= true then
        return false
    end
    local weapons, ammo = weapon_out.OutContainer, ammo_out.OutContainer
    if not weapons or not weapons:IsValid() or not ammo or not ammo:IsValid() then return false end
    local weapon_slots, ammo_slots, ammo_room = 0, 0, 0
    weapons.ItemSlotArray:ForEach(function(_, value)
        if value:get():IsEmpty() then weapon_slots = weapon_slots + 1 end
    end)
    ammo.ItemSlotArray:ForEach(function(_, value)
        local slot = value:get()
        if slot:IsEmpty() then
            ammo_slots = ammo_slots + 1
        elseif slot:GetItemId().StaticId:ToString() == choice.reward.ammo then
            ammo_room = ammo_room + math.max(0, choice.ammo_stack - slot:GetStackCount())
        end
    end)
    local loadout_slot = false
    loadout.ItemSlotArray:ForEach(function(_, value)
        if value:get():IsEmpty() then
            loadout_slot = true
            return true
        end
    end)
    if not loadout_slot and weapons:GetAddress() == ammo:GetAddress() then
        ammo_slots = ammo_slots - 1
    end
    return (loadout_slot or weapon_slots > 0) and ammo_room + ammo_slots * choice.ammo_stack >= choice.reward.rounds
end

function M.grant_level_weapon()
    local controller, pawn = local_player()
    if not controller then return false, 'local player unavailable' end
    local inventory = authoritative_inventory(controller)
    if not inventory then return false, 'authoritative inventory unavailable' end
    local component = pawn:GetCharacterParameterComponent()
    local utility = StaticFindObject('/Script/Pal.Default__PalUtility')
    local item_utility = StaticFindObject('/Script/Pal.Default__PalItemUtility')
    local technology = controller.PlayerState:GetTechnologyData()
    if not component:IsValid() or not utility:IsValid() or not item_utility:IsValid()
        or not technology:IsValid() then return false, 'weapon reward data unavailable' end
    local manager = utility:GetItemIDManager(pawn)
    if not manager:IsValid() then return false, 'item database unavailable' end
    local level = component:GetLevel()
    local choice = weapon_choices(technology, manager, level)
    if not choice then return false, 'no compatible weapon in the player level range' end
    local out = {}
    -- EPalPlayerInventoryType::WeaponLoadout. Palworld can auto-equip a new grant.
    if inventory:TryGetContainerFromInventoryType(3, out) ~= true
        or not out.OutContainer or not out.OutContainer:IsValid() then
        return false, 'weapon loadout unavailable'
    end
    local loadout = out.OutContainer
    if not has_weapon_reward_space(inventory, loadout, choice) then
        return false, 'inventory needs room for the weapon and starter ammunition'
    end
    local function weapon_count()
        return item_utility:CountLocalPlayerInventoryItemNum64(pawn, choice.item)
            + loadout:GetItemStackCount64(choice.item)
    end
    local before = weapon_count()
    local rounds_before = item_utility:CountLocalPlayerInventoryItemNum64(pawn, choice.ammo)
    inventory:AddItem_ServerInternal(choice.item, 1, false, 0, true)
    if weapon_count() ~= before + 1 then
        return false, 'weapon delivery could not be confirmed'
    end
    inventory:AddItem_ServerInternal(choice.ammo, choice.reward.rounds, false, 0, true)
    local added = item_utility:CountLocalPlayerInventoryItemNum64(pawn, choice.ammo) - rounds_before
    local detail = string.format('Level %d received %s (technology level %d) and %d/%d %s',
        level, choice.reward.name, choice.unlock, added, choice.reward.rounds, choice.reward.ammo)
    print('[PalChaos] ' .. detail .. '\n')
    return added == choice.reward.rounds, detail
end

local exploration_kit = {
    {id = 'Baked_Berries', name = 'Baked Berries', count = 20},
    {id = 'Potion', name = 'Recovery Meds', count = 5},
    {id = 'PalSphere', name = 'Pal Spheres', count = 10},
}

local function exploration_inventory(controller, pawn, items)
    local inventory = authoritative_inventory(controller)
    local utility = StaticFindObject('/Script/Pal.Default__PalUtility')
    if not inventory or not utility:IsValid() then return nil end
    local manager = utility:GetItemIDManager(pawn)
    if not manager or not manager:IsValid() then return nil end
    local entries, containers = {}, {}
    for index, item in ipairs(items or exploration_kit) do
        local id = FName(item.id)
        local static = manager:GetStaticItemData(id)
        local out = {}
        if not static or not static:IsValid()
            or not inventory:TryGetContainerFromStaticItemID(id, out)
            or not out.OutContainer or not out.OutContainer:IsValid() then return nil end
        local stack = static:GetMaxStackCount()
        if type(stack) ~= 'number' or stack < 1 then return nil end
        local container = out.OutContainer
        local address = container:GetAddress()
        local group = containers[address]
        if not group then
            group = {container = container, items = {}, empty = 0, needed = 0}
            containers[address] = group
        end
        local entry = {item = item, id = id, container = container, stack = stack, room = 0}
        group.items[item.id] = entry
        entries[index] = entry
    end
    return inventory, entries, containers
end

local function grant_items(items)
    local controller, pawn = local_player()
    if not controller then return false, 'local player unavailable' end
    local inventory, entries, containers = exploration_inventory(controller, pawn, items)
    if not inventory then return false, 'exploration item inventory unavailable' end
    for _, group in pairs(containers) do
        group.container.ItemSlotArray:ForEach(function(_, value)
            local slot = value:get()
            if slot:IsEmpty() then
                group.empty = group.empty + 1
            else
                local entry = group.items[slot:GetItemId().StaticId:ToString()]
                if entry then
                    entry.room = entry.room + math.max(0, entry.stack - slot:GetStackCount())
                end
            end
        end)
        for _, entry in pairs(group.items) do
            group.needed = group.needed + math.ceil(math.max(0, entry.item.count - entry.room) / entry.stack)
        end
        if group.needed > group.empty then
            return false, 'inventory needs room for the full exploration kit'
        end
    end
    for _, entry in ipairs(entries) do
        entry.before = entry.container:GetItemStackCount64(entry.id)
    end
    local confirmed, details = true, {}
    for index, entry in ipairs(entries) do
        inventory:AddItem_ServerInternal(entry.id, entry.item.count, false, 0, true)
        local after = entry.container:GetItemStackCount64(entry.id)
        confirmed = confirmed and after - entry.before == entry.item.count
        details[index] = string.format('%s %d -> %d (+%d expected)', entry.item.name,
            entry.before, after, entry.item.count)
    end
    local result = table.concat(details, ', ')
    print('[PalChaos] item grant: ' .. result .. '\n')
    return confirmed, result
end

function M.grant_exploration_kit()
    return grant_items(exploration_kit)
end

local spheres = {PalSphere=true, PalSphere_Mega=true, PalSphere_Giga=true, PalSphere_Tera=true,
    PalSphere_Master=true, PalSphere_Legend=true, PalSphere_Ultimate=true, PalSphere_Exotic=true}

function M.grant_sphere(params)
    if not spheres[params.item] then return false, 'unknown sphere' end
    return grant_items({{id=params.item, name=params.item, count=1}})
end

local refresh_stamina
function M.reduce_stamina(params)
    local controller, pawn = local_player()
    if not controller or controller:HasAuthority() ~= true then
        return false, 'authoritative local player unavailable'
    end
    local component = pawn:GetCharacterParameterComponent()
    local fixed = StaticFindObject('/Script/Pal.Default__FixedPoint64MathLibrary')
    local clock = StaticFindObject('/Script/Engine.Default__GameplayStatics')
    if not component or not component:IsValid() or not fixed:IsValid() or not clock:IsValid() then
        return false, 'stamina component or utilities unavailable'
    end
    local function maximum(target)
        return fixed:Convert_FixedPoint64ToFloat(target:GetMaxSP())
    end
    local base_rate, before = component.MaxSPBuffRate, maximum(component)
    if type(base_rate) ~= 'number' or base_rate <= 0 or type(before) ~= 'number' or before <= 0 then
        return false, 'invalid stamina baseline: rate=' .. tostring(base_rate) .. ', max=' .. tostring(before)
    end
    local component_name = component:GetFullName()
    local component_path = component_name:match('^%S+ (.+)$')
    if not component_path then return false, 'cannot resolve stamina component for cleanup' end
    local address = component:GetAddress()
    local utility = StaticFindObject('/Script/Pal.Default__PalUtility')
    if not utility:IsValid() or utility:IsMultiplayer(pawn) ~= false then
        return false, 'solo player unavailable'
    end
    local pawn_address = pawn:GetAddress()
    local started = clock:GetRealTimeSeconds(pawn)
    if stamina_tick then
        return refresh_stamina(address, pawn_address, params.percent, started)
    end
    local fraction = 1 - params.percent / 100
    component.MaxSPBuffRate = base_rate * fraction
    local applied_rate = component.MaxSPBuffRate
    local measured, reduced = pcall(maximum, component)
    if not measured or type(reduced) ~= 'number' or math.abs(reduced - before * fraction) > 0.01 then
        component.MaxSPBuffRate = base_rate
        return false, 'native max stamina did not reflect the modifier: ' .. tostring(reduced)
    end
    print(string.format('[PalChaos] max stamina %.3f -> %.3f for %d seconds\n', before, reduced, params.seconds))
    local last, samples, refreshes = reduced, 1, 0
    local lowest, highest = reduced, reduced
    local completed, detail
    local function resolve()
        local target = StaticFindObject(component_path)
        if target and target:IsValid() and target:GetAddress() == address then return target end
    end
    local function restore(target)
        stamina_tick, refresh_stamina = nil, nil
        if target and (target.MaxSPBuffRate == applied_rate or target.MaxSPBuffRate == 0) then
            target.MaxSPBuffRate = base_rate
        end
    end
    local function update(cancel)
        if completed ~= nil then return completed, detail end
        local target = resolve()
        if cancel or not target or not controller:IsValid() then
            restore(target)
            return false, 'removed stamina modifier after session or player change'
        end
        local player = player_character(controller)
        if not player or not player:IsValid() or player:GetAddress() ~= pawn_address
            or target:IsDead() ~= false or target:IsDying() ~= false
            or utility:IsMultiplayer(player) ~= false then
            restore(target)
            return false, 'original solo player unavailable during stamina debuff'
        end
        local elapsed = clock:GetRealTimeSeconds(player) - started
        if elapsed >= params.seconds then
            restore(target)
            local restored = maximum(target)
            detail = string.format('Max stamina %.3f -> %.3f, %.3f before restoration to %.3f after %.3f seconds (%d samples, range %.3f–%.3f, %d refreshes)',
                before, reduced, last, restored, elapsed, samples, lowest, highest, refreshes)
            print('[PalChaos] ' .. detail .. '\n')
            return math.abs(restored * fraction - last) <= 0.01, detail
        end
        local current_rate = target.MaxSPBuffRate
        if current_rate ~= applied_rate then
            -- Palworld rebuilds this transient rate during gameplay. A reset
            -- can expose a zero intermediate value, so keep the last valid rate.
            if type(current_rate) == 'number' and current_rate > 0 then
                base_rate = current_rate
            end
            target.MaxSPBuffRate = base_rate * fraction
            applied_rate = target.MaxSPBuffRate
            refreshes = refreshes + 1
        end
        last = maximum(target)
        lowest, highest = math.min(lowest, last), math.max(highest, last)
        samples = samples + 1
        return nil
    end
    local function poll(cancel)
        completed, detail = update(cancel)
        return completed, detail
    end
    stamina_tick = poll
    refresh_stamina = function(id, owner, percent, now)
        if id ~= address or owner ~= pawn_address or percent ~= params.percent then
            return false, 'different stamina modifier active'
        end
        started = now
        return true, 'Stamina timer refreshed for ' .. params.seconds .. ' seconds'
    end
    return true, string.format('Max stamina %.3f -> %.3f for %d seconds', before, reduced, params.seconds)
end

-- Use one named flag per control. Other game systems own their own flags.
function M.immobilize()
    local controller, pawn = local_player()
    if not controller or not controller:HasAuthority() then return false, 'no solo player' end
    local clock = StaticFindObject('/Script/Engine.Default__GameplayStatics')
    local started = clock:GetRealTimeSeconds(pawn)
    local address = pawn:GetAddress()
    if movement_tick then return movement_refresh(address, started) end
    local movement, rider = pawn.CharacterMovement, pawn['Rider Component']
    if not movement or not movement:IsValid() or not rider or not rider:IsValid() then
        return false, 'movement or rider unavailable'
    end
    local key = FName('PalChaosImmobilize')
    local function apply(on)
        movement:SetMoveDisableFlag(key, on)
        movement:SetJumpDisableFlag(key, on)
        movement:SetStepDisableFlag(key, on)
        rider:SetDisableRide(key, on)
    end
    local function flags()
        return movement:IsMoveDisabled() and movement:IsJumpDisabled()
            and movement:IsStepDisabled() and rider:IsDisableRide()
    end
    local function clear()
        if movement:IsValid() then
            movement:SetMoveDisableFlag(key, false)
            movement:SetJumpDisableFlag(key, false)
            movement:SetStepDisableFlag(key, false)
        end
        if rider:IsValid() then rider:SetDisableRide(key, false) end
        movement_tick, movement_refresh = nil, nil
    end
    local ok, active = pcall(function() apply(true) return flags() end)
    if not ok or not active then
        clear()
        return false, 'movement flags unavailable: ' .. tostring(active)
    end
    movement_refresh = function(owner, now)
        if owner ~= address then return false, 'player changed' end
        started = now
        return true, 'Immobilization refreshed for 30 seconds'
    end
    movement_tick = function()
        local current = controller:IsValid() and player_character(controller)
        if not pawn:IsValid() or not current or not current:IsValid()
                or current:GetAddress() ~= address then clear() return end
        local component = pawn:GetCharacterParameterComponent()
        if not component:IsValid() or component:IsDead() or component:IsDying()
            or StaticFindObject('/Script/Pal.Default__PalUtility'):IsMultiplayer(pawn) then
            clear()
            return
        end
        local elapsed = clock:GetRealTimeSeconds(pawn) - started
        if elapsed >= 30 then
            clear()
            print(string.format('[PalChaos] Movement restored after %.3fs. Disabled move=%s jump=%s step=%s ride=%s\n',
                elapsed, tostring(movement:IsMoveDisabled()), tostring(movement:IsJumpDisabled()),
                tostring(movement:IsStepDisabled()), tostring(rider:IsDisableRide())))
        elseif not flags() then apply(true) end
    end
    return true, 'Movement, jump, step and ride flags set for 30 seconds'
end

-- Damage tracking retains only actor names and copied damage evidence between polls.
local watched = {}
local damage_hook_ready
local released = {}

local function track_release(actor, handle)
    local path=handle:GetFullName():match('^%S+ (.+)$')
    if not path then return end
    for name,entry in pairs(released) do
        local previous=StaticFindObject(entry.path)
        if not previous or not previous:IsValid() or previous:GetAddress()~=entry.address then
            released[name]=nil
        end
    end
    released[actor:GetFullName()]={path=path,address=handle:GetAddress()}
end

-- Damage callbacks can run twice for a hit. Defer targeting until damage
-- processing finishes and recheck ownership in case the Pal was captured.
local function retaliate(name, attacker, entry)
    if entry.pending or (entry.last and os.time()-entry.last<2) then return end
    entry.pending=true
    ExecuteInGameThread(function()
        entry.pending=false
        local controller,player=local_player()
        if not controller or not controller:HasAuthority() or player:GetFullName()~=attacker then return end
        local utility=StaticFindObject('/Script/Pal.Default__PalUtility')
        if utility:IsMultiplayer(player)~=false then return end
        local h=StaticFindObject(entry.path)
        if not h or not h:IsValid() or h:GetAddress()~=entry.address then released[name]=nil return end
        local a=h:TryGetIndividualActor()
        if not a or not a:IsValid() or a:GetFullName()~=name or not a:HasAuthority()
            or not utility:IsWildNPC(a) then released[name]=nil return end
        local cp,ai=a:GetCharacterParameterComponent(),a.Controller
        if not cp:IsValid() or cp:IsDead() or cp:IsDying() or cp:IsOtomo() or cp:IsPlayersOtomo()
            or (cp.Trainer and cp.Trainer:IsValid()) or cp:GetIndividualParameter():GetGroupType()~=1
            or not ai:IsValid() or ai:GetClass():GetFName():ToString()~='BP_MonsterAIController_Wild_C' then return end
        entry.last=os.time()
        if not ai:IsActiveAI() then ai:SetActiveAI(true) end
        ai:AddTargetPlayer_ForEnemy(player)
        ai:ForceBattleStartToTarget(player)
        print('[PalChaos] Released Pal retaliating after player damage: '..name..'\n')
    end)
end
local hostile_pals = {'Boar', 'Kitsunebi', 'Garm'} -- Rushoar, Foxparks, Direhowl
-- These two base assets produced normal-variant actors in the live character manager.
local normal_actor_class = {FlameBuffalo = 'BP_FlameBuffalo_Normal_C', ElecPanda = 'BP_ElecPanda_Normal_C'}
local wild_controller_class = '/Game/Pal/Blueprint/Controller/Monster/BP_MonsterAIController_Wild.BP_MonsterAIController_Wild_C'

local function register_damage_hook()
    if damage_hook_ready then return true end
    local function observe_damage(source, damage_parameter)
        if not next(watched) and not next(released) then return end
        local read, evidence, damage = pcall(function()
            local result = damage_parameter:get()
            local attacker, defender = result.Attacker, result.Defender
            if attacker:IsValid() and defender:IsValid() then
                local name=defender:GetFullName()
                local entry=released[name]
                if entry and result.ActualDamage>0 then retaliate(name,attacker:GetFullName(),entry) end
                local record = watched[attacker:GetFullName()]
                if record and defender:GetFullName() == record.defender then
                    return record, result.ActualDamage
                end
            end
        end)
        if read and evidence and type(damage) == 'number' and damage > 0 and not evidence.damage then
            evidence.damage = damage
            print(string.format('[PalChaos] %s recorded %d damage from %s to %s\n',
                source, damage, evidence.attacker, evidence.defender))
        end
    end

    local ok, err = pcall(RegisterHook, '/Script/Pal.PalHate:AttackSuccessEvent',
        function(_, damage) observe_damage('AttackSuccessEvent', damage) end)
    if not ok then return false, tostring(err) end
    pcall(RegisterHook, '/Script/Pal.PalCharacterParameterComponent:OnDamage',
        function(_, damage) observe_damage('OnDamage', damage) end)
    damage_hook_ready = true
    return true
end

local setup_path = '/Script/Pal.PalUtility:GetInitializedCharacterSaveParemter'
local setup_callback
local setup_hook_ready

local function with_native_save(utility, pawn, species, level, consume)
    if not setup_hook_ready then
        RegisterHook(setup_path, function() end, function(context, result, _, _, _, _, _, output)
            if setup_callback and result:get() == true then setup_callback(context, output) end
        end)
        setup_hook_ready = true
    end

    local utility_name = utility:GetFullName()
    local consumed
    local entered = false
    setup_callback = function(context, output)
        if entered or context:get():GetFullName() ~= utility_name then return end
        entered = true
        consumed = table.pack(pcall(function()
            local save = output:get()
            assert(type(save) == 'userdata', 'native save struct wrapper unavailable')
            return consume(save)
        end))
    end
    local ok, initialized = pcall(function()
        -- UE4SS requires an out table for the outer call. The post-hook consumes
        -- the native output while its call frame is alive.
        return utility:GetInitializedCharacterSaveParemter(pawn, FName(species), FName('None'),
            level, {A = 0, B = 0, C = 0, D = 0}, {}, true, false)
    end)
    setup_callback = nil
    if not ok then return nil, tostring(initialized) end
    if not initialized then return nil, 'character database rejected ' .. species end
    if not consumed then return nil, 'native save post-hook did not run' end
    if not consumed[1] then return nil, tostring(consumed[2]) end
    return consumed[2], consumed[3]
end

local function spawn_hostile_member(index, count, species, level, group_evidence, lucky)
    local controller, pawn = local_player()
    if not controller or controller:HasAuthority() ~= true then
        return false, 'authoritative local player unavailable'
    end
    local movement = pawn.CharacterMovement
    if not movement or not movement:IsValid() or not movement:IsMovingOnGround() then
        if group_evidence and index > 1 then group_evidence.wait_for_ground = true end
        return false, 'player must be standing on the ground'
    end
    local expected_class = 'BP_' .. species .. '_C'
    local class_path = string.format('/Game/Pal/Blueprint/Character/Monster/PalActorBP/%s/BP_%s.%s',
        species, species, expected_class)
    local class = StaticFindObject(class_path)
    if not class or not class:IsValid() then
        LoadAsset(class_path)
        class = StaticFindObject(class_path)
        if not class or not class:IsValid() then return false, species .. ' class did not load' end
    end
    local wild_controller = StaticFindObject(wild_controller_class)
    if not wild_controller or not wild_controller:IsValid() then
        LoadAsset(wild_controller_class)
        wild_controller = StaticFindObject(wild_controller_class)
        if not wild_controller or not wild_controller:IsValid() then return false, 'wild controller class did not load' end
    end
    local utility = StaticFindObject('/Script/Pal.Default__PalUtility')
    local manager = utility:GetCharacterManager(pawn)
    if not manager or not manager:IsValid() then return false, 'character manager unavailable' end
    local database = utility:GetDatabaseCharacterParameter(pawn)
    if not database or not database:IsValid() then return false, 'character database unavailable' end
    local position, forward = pawn:K2_GetActorLocation(), pawn:GetActorForwardVector()
    local rotation = pawn:K2_GetActorRotation()
    local player_name = pawn:GetFullName()
    local world_name = pawn:GetWorld():GetFullName()
    if not lucky then
        local hook_ok, err = register_damage_hook()
        if not hook_ok then return false, 'attack evidence hook unavailable: ' .. err end
    end
    local angle = math.rad((index - 1) * 360 / count)
    local radius = count > 4 and 650 or 450
    local direction_x = math.cos(angle) * forward.X - math.sin(angle) * forward.Y
    local direction_y = math.sin(angle) * forward.X + math.cos(angle) * forward.Y
    local location = {X = position.X + radius * direction_x,
        Y = position.Y + radius * direction_y, Z = position.Z + 100}
    if group_evidence then
        local found = false
        for _, offset in ipairs({
            {0, radius, 0}, {0, radius - 100, 0}, {0, radius + 100, 0},
            {-12, radius, 0}, {12, radius, 0},
            {0, radius, -100}, {0, radius, 100},
            {-12, radius - 100, -100}, {12, radius - 100, -100},
            -- Knockback near a ledge can leave the entire preferred arc over water.
            {-45, 450, 0}, {45, 450, 0}, {-90, 450, 0}, {90, 450, 0},
            {-135, 450, 0}, {135, 450, 0}, {180, 450, 0},
            {0, 320, 0}, {90, 320, 0}, {-90, 320, 0}, {180, 320, 0},
        }) do
            local side, distance, height = math.rad(offset[1]), offset[2], offset[3]
            local candidate = {
                X = position.X + distance * (math.cos(side) * direction_x - math.sin(side) * direction_y),
                Y = position.Y + distance * (math.sin(side) * direction_x + math.cos(side) * direction_y),
                Z = position.Z + height,
            }
            local floor = {}
            movement:K2_FindFloor(candidate, floor)
            if floor.bBlockingHit == true and floor.bWalkableFloor == true then
                location = {X = candidate.X, Y = candidate.Y, Z = candidate.Z + 100}
                found = true
                break
            end
        end
        if not found then return false, 'no walkable floor for placement of ' .. species end
    end
    local handle, reason = with_native_save(utility, pawn, species, level, function(save)
        if save.CharacterID:ToString():lower() ~= species:lower() or save.Level ~= level or save.IsPlayer ~= false then
            return nil, 'native save identity did not match the requested ' .. species
        end
        print('[PalChaos] database post-hook received a live ' .. species .. ' save struct\n')
        print(string.format('[PalChaos] native save skills equipped=%d mastered=%d\n',
            #save.EquipWaza, #save.MasteredWaza))
        save.CharacterClass = class
        -- Partner skill initialization indexes per-rank arrays with Rank - 1.
        local original_rank = save.Rank
        if lucky then
            save.IsRarePal = true
            if save.IsRarePal ~= true then return nil, 'native Lucky flag unavailable' end
        end
        save.Rank = 1
        if save.Rank ~= 1 then return nil, 'native save rank was not set' end
        print(string.format('[PalChaos] native save rank %s -> %d\n', tostring(original_rank), save.Rank))
        local hp_value = database:GetHPBySaveParameter(save)
        local fixed_point = StaticFindObject('/Script/Pal.Default__FixedPoint64MathLibrary')
        if type(hp_value) ~= 'number' or hp_value <= 0 or not fixed_point:IsValid() then
            return nil, 'native save did not yield positive HP'
        end
        local maximum_hp = fixed_point:Convert_IntToFixedPoint64(hp_value)
        save.Hp = maximum_hp
        save.MaxHP = maximum_hp
        print('[PalChaos] creating individual with native save struct\n')
        return manager:CreateIndividual(save, nil)
    end)
    if reason then return false, reason end
    if not handle or not handle:IsValid() then return false, 'character manager returned no valid handle' end
    local handle_name = handle:GetFullName()
    local handle_address = handle:GetAddress()
    local handle_path = handle_name:match('^%S+ (.+)$')
    print('[PalChaos] create returned handle ' .. handle_name .. '\n')
    if not handle_path then return false, 'could not parse returned handle name' end
    local handle_deadline = os.time() + 5
    local spawn_deadline
    local attack_deadline, target_confirmed, evidence
    local actor_status
    local function stop_watching()
        if evidence then watched[evidence.attacker] = nil end
    end
    local function place(current_handle, live_manager)
        live_manager:SpawnCharacterByHandle(current_handle, {
            SpawnLocation = location,
            SpawnRotation = {Pitch = 0, Yaw = rotation.Yaw + 180 + math.deg(angle), Roll = 0},
            SpawnScale = {X = 1, Y = 1, Z = 1},
            ControllerClass = wild_controller,
            -- Palworld dereferences the native spawn result without a null check.
            -- Try collision adjustment, but don't let collision alone cancel creation.
            SpawnCollisionHandlingOverride = 2, -- AdjustIfPossibleButAlwaysSpawn
            bNeedAdjustToFloor = true,
        }, nil)
        print('[PalChaos] SpawnCharacterByHandle returned\n')
        spawn_deadline = os.time() + 5
    end
    return function(cancel, collect_evidence)
        -- Damage already attributed to the original pawn remains valid after defeat.
        if not group_evidence and (not cancel or collect_evidence) and evidence and evidence.damage then
            local detail = string.format('%s resolved to %s and hit the local player for %d (native damage units)',
                handle_name, evidence.attacker, evidence.damage)
            stop_watching()
            return true, detail
        end
        if cancel then
            stop_watching()
            return false, group_evidence and 'verification stopped after the world changed'
                or 'no confirmed damage before the world changed'
        end
        local _, player = local_player()
        if not player or player:GetFullName() ~= player_name then
            stop_watching()
            return false, 'local pawn changed'
        end
        local current_handle = StaticFindObject(handle_path)
        if current_handle and current_handle:IsValid() and current_handle:GetAddress() ~= handle_address then
            current_handle = nil
        end
        if not spawn_deadline then
            if not current_handle or not current_handle:IsValid() then
                for _, candidate in ipairs(FindAllOf('PalIndividualCharacterHandle') or {}) do
                    if candidate:IsValid() and candidate:GetAddress() == handle_address
                        and candidate:GetFullName() == handle_name then
                        current_handle = candidate
                        print('[PalChaos] recovered exact handle through object enumeration\n')
                        break
                    end
                end
                if not current_handle or not current_handle:IsValid() then
                    if os.time() < handle_deadline then return nil end
                    if group_evidence then group_evidence.missing_before_placement = true end
                    return false, 'created handle was absent before native placement'
                end
            end
            local live_manager = utility:GetCharacterManager(player)
            if not live_manager or not live_manager:IsValid() then return false, 'character manager changed' end
            print('[PalChaos] created handle survived to placement: ' .. handle_name .. '\n')
            place(current_handle, live_manager)
        end
        local actor = current_handle and current_handle:IsValid() and current_handle:TryGetIndividualActor()
        if actor and not actor:IsValid() then actor = nil end
        if attack_deadline then
            local ai = actor and actor.Controller
            if ai and ai:IsValid() then
                local hate = ai:GetHateSystem()
                local target = hate and hate:IsValid() and hate:FindMostHateTarget()
                target_confirmed = target_confirmed or (target and target:IsValid()
                    and target:GetFullName() == player_name)
                if group_evidence and target_confirmed then group_evidence.targeted = true end
            end
            if os.time() >= attack_deadline then
                local name = evidence.attacker
                stop_watching()
                return false, name .. ': player target observed=' .. tostring(not not target_confirmed)
                    .. '; damage confirmed=' .. tostring(not not evidence.damage)
            end
            return nil
        end
        if actor then
            local name = actor:GetFullName()
            local parameters = actor:GetCharacterParameterComponent()
            local ai, actor_movement = actor.Controller, actor.CharacterMovement
            local distance = player:GetDistanceTo(actor)
            local same_world = actor:GetWorld():GetFullName() == world_name
            local authority = actor:HasAuthority()
            local class_name = actor:GetClass():GetFName():ToString()
            local valid_parameters = parameters and parameters:IsValid()
            local actor_level = valid_parameters and parameters:GetLevel()
            local alive = valid_parameters and parameters:IsDead() == false
            local trainer = valid_parameters and parameters.Trainer
            local owned = trainer and trainer:IsValid()
            local grounded = actor_movement and actor_movement:IsValid() and actor_movement:IsMovingOnGround()
            local eligible = same_world and authority and (class_name == expected_class or class_name == normal_actor_class[species])
                and actor_level == level and alive and not owned and distance >= 150 and distance <= 1200
            if group_evidence and eligible then group_evidence.spawned = true end
            local ai_name = ai and ai:IsValid() and ai:GetClass():GetFName():ToString()
            local status = string.format('%s at %.0f cm, authority=%s, same world=%s, level=%s, alive=%s, trainer=%s, ground=%s, controller=%s',
                name, distance, tostring(authority), tostring(same_world), tostring(actor_level),
                tostring(alive), tostring(owned), tostring(grounded), tostring(ai_name))
            if not grounded and actor_movement and actor_movement:IsValid() then
                status = status .. string.format(', movement mode=%s, vertical velocity=%.0f',
                    tostring(actor_movement.MovementMode), actor_movement.Velocity.Z)
            end
            if not actor_status then print('[PalChaos] spawn readiness: ' .. status .. '\n') end
            actor_status = status
            if lucky then
                local static = actor.StaticCharacterParameterComponent
                if valid_parameters and same_world and authority and actor_level == level and alive and not owned
                    and static and static:IsValid() and static:IsRarePal() then
                    return true, handle_name .. ' resolved to Lucky ' .. name .. ' at level ' .. level
                end
            elseif eligible and grounded and ai_name == 'BP_MonsterAIController_Wild_C' then
                evidence = group_evidence or {}
                evidence.attacker, evidence.defender = name, player_name
                watched[name] = evidence
                ai:AddTargetPlayer_ForEnemy(player)
                ai:ForceBattleStartToTarget(player)
                if group_evidence then group_evidence.ready = true end
                attack_deadline = os.time() + 20
                print(string.format('[PalChaos] handle %s resolved to %s at %.0f cm\n',
                    handle_name, name, distance))
                return nil
            end
        end
        if os.time() >= spawn_deadline then
            return false, handle_name .. (actor_status and ': readiness checks failed for ' .. actor_status
                or ': no live actor resolved within five seconds')
        end
        return nil
    end
end

function M.spawn_lucky()
    return spawn_hostile_member(1, 1, 'SkyDragon', 5, {}, true)
end

function M.spawn_hostile_group(params)
    local count = params.count
    local _, player = local_player()
    local component = player and player:GetCharacterParameterComponent()
    if not component or not component:IsValid() then return false, 'player level unavailable' end
    local player_level = component:GetLevel()
    if type(player_level) ~= 'number' or player_level < 1 then return false, 'player level unavailable' end
    local level = math.max(5, player_level)
    local roster = hostile_pals
    if params.level_mode == 'match' then
        level = player_level
    elseif params.level_mode == 'fixed15' then
        level = 15
    elseif params.level_mode == 'bonus10' then
        local settings = StaticFindObject('/Script/Pal.Default__PalUtility'):GetGameSetting(player)
        if not settings or not settings:IsValid() then return false, 'game settings unavailable' end
        local cap = settings.CharacterMaxLevel
        if type(cap) ~= 'number' or cap < player_level then return false, 'invalid level cap' end
        level = math.min(cap, player_level + 10)
    elseif params.gift_band == 2 then
        roster = {'FlameBuffalo'} -- Arsox
        level = math.max(player_level, math.min(75, level + 5))
    elseif params.gift_band == 5 then
        roster = {'ElecPanda'} -- Grizzbolt
        level = math.max(player_level, math.min(75, level + 10))
    end
    local first = math.random(#roster)
    local members, outcomes, records, retried = {}, {}, {}, {}
    local ground_retries = 0
    local next_index = 1
    local function start_member(index)
        local species = roster[(first + index - 2) % #roster + 1]
        records[index] = {}
        local ok, check, reason = pcall(spawn_hostile_member, index, count, species, level, records[index])
        if ok and type(check) == 'function' then
            members[index] = check
        else
            outcomes[index] = tostring(ok and reason or check)
        end
    end
    start_member(next_index)
    next_index = next_index + 1
    return function(cancel, collect_evidence)
        for index, check in pairs(members) do
            local ok, confirmed, detail = pcall(check, cancel, collect_evidence)
            if cancel or not ok or confirmed ~= nil then
                if not ok then pcall(check, true) end
                members[index] = nil
                outcomes[index] = tostring(ok and detail or confirmed)
            end
        end
        if cancel and not collect_evidence then return false end
        -- Native placement is asynchronous. Let the previous actor resolve and
        -- initialize its wild controller before creating another handle.
        local previous = next_index - 1
        -- Knockback can briefly lift the player during a group encounter.
        -- Only retry before handle creation, with a shared limit for the group.
        if not cancel and records[previous].wait_for_ground and ground_retries < 10 then
            ground_retries = ground_retries + 1
            outcomes[previous] = nil
            start_member(previous)
            return nil
        end
        if not cancel and records[previous].missing_before_placement and not retried[previous] then
            retried[previous], outcomes[previous] = true, nil
            print('[PalChaos] replacing a handle that disappeared before any placement call\n')
            start_member(previous)
            return nil
        end
        if not cancel and next_index <= count and records[previous].ready then
            start_member(next_index)
            next_index = next_index + 1
            return nil
        end
        local spawned, targeted, hits = 0, 0, 0
        for _, record in ipairs(records) do
            if record.spawned then spawned = spawned + 1 end
            if record.targeted then targeted = targeted + 1 end
            if record.damage then hits = hits + 1 end
        end
        local passed = spawned == count and targeted == count and hits > 0
        if not passed and not cancel and next(members) then return nil end
        for _, check in pairs(members) do pcall(check, true) end
        members = {}
        local details = {}
        for index = 1, count do
            if outcomes[index] then details[#details + 1] = 'Pal ' .. index .. ': ' .. outcomes[index] end
        end
        local summary = string.format('Spawned %d/%d; targeted player %d/%d; confirmed hits %d/%d',
            spawned, count, targeted, count, hits, count)
        if #details > 0 then summary = summary .. '. ' .. table.concat(details, ' | ') end
        return passed, summary
    end
end

local function bonus_hostile()
    return M.spawn_hostile_group({count=1, level_mode='bonus10'})
end

function M.player_defeat()
    local controller, pawn = local_player()
    if not controller or not controller:HasAuthority() then return false, 'no local authority' end
    local utility = StaticFindObject('/Script/Pal.Default__PalUtility')
    local settings = utility:GetOptionWorldSettings(pawn)
    if not settings or type(settings.bHardcore) ~= 'boolean' then
        return false, 'cannot confirm Hardcore setting'
    end
    if settings.bHardcore then return bonus_hostile() end
    local component = pawn:GetCharacterParameterComponent()
    if not component:IsValid() or component:IsDead() or component:IsDying() then
        return false, 'player unavailable'
    end
    local deadline = os.time() + 5
    controller:SelfKillPlayer()
    return function(cancel)
        if component:IsValid() and (component:IsDead() or component:IsDying()) then
            return true, 'Player defeat confirmed in non-Hardcore world'
        end
        if cancel or os.time() >= deadline then return false, 'player defeat unconfirmed' end
    end
end

local function valid(obj) return obj and obj:IsValid() end

local function release_floor(pawn)
    local movement = pawn.CharacterMovement
    if not valid(movement) or not movement:IsMovingOnGround() then return end
    local pos, front = pawn:K2_GetActorLocation(), pawn:GetActorForwardVector()
    for _, yaw in ipairs({0, 45, -45, 90, -90, 180}) do
        local c, s = math.cos(math.rad(yaw)), math.sin(math.rad(yaw))
        local loc = {X=pos.X+450*(front.X*c-front.Y*s), Y=pos.Y+450*(front.Y*c+front.X*s), Z=pos.Z}
        local floor = {}
        movement:K2_FindFloor(loc, floor)
        if floor.bBlockingHit and floor.bWalkableFloor then loc.Z=loc.Z+100 return loc end
    end
end

local function same_guid(a,b)
    return a.A==b.A and a.B==b.B and a.C==b.C and a.D==b.D
end

-- Match a live neutral wildlife group to its own spawner.
local function release_group(pawn)
    local groups={}
    for _,ai in ipairs(FindAllOf('BP_MonsterAIController_Wild_C') or {}) do
        if valid(ai) and valid(ai.Pawn) and ai.Pawn:HasAuthority() then
            local cp=ai.Pawn:GetCharacterParameterComponent()
            if valid(cp) then
                local p=cp:GetIndividualParameter()
                if valid(p) and p:GetGroupType()==1 and not p:IsDead() then
                    local id=p:GetGroupId()
                    groups[table.concat({id.A,id.B,id.C,id.D},',')]=true
                end
            end
        end
    end
    local best,group,distance
    for _,sp in ipairs(FindAllOf('PalNPCSpawnerBase') or {}) do
        if valid(sp) and sp:HasAuthority() and sp:IsSpawned() then
            local id=sp:GetWildGroupGuid()
            if groups[table.concat({id.A,id.B,id.C,id.D},',')] and not same_guid(id,{A=0,B=0,C=0,D=0}) then
                local d=sp:GetDistanceTo(pawn)
                if not distance or d<distance then
                    best,group,distance=sp,{A=id.A,B=id.B,C=id.C,D=id.D},d
                end
            end
        end
    end
    return best,group
end

local function transfer_to_wild(sp,group,handle)
    if not valid(sp) or not sp:IsSpawned() or not same_guid(group,sp:GetWildGroupGuid()) then return false end
    sp:AddGroupCharacterByGroupId(handle,group,'Wild')
    return true
end

function M.release_pal()
    local controller, pawn = local_player()
    if not controller or not controller:HasAuthority() then return false, 'no local authority' end
    local utility = StaticFindObject('/Script/Pal.Default__PalUtility')
    local player = StaticFindObject('/Script/Pal.Default__PalPlayerUtility')
    if utility:IsMultiplayer(pawn) ~= false or not player:CanDropOtomoPal_ForLocalPlayer(pawn) then
        return false, 'party release unavailable'
    end
    if controller:IsRiding() then return false, 'dismount before releasing a Pal' end
    local party, manager = utility:GetOtomoHolderComponent(pawn), utility:GetCharacterManager(pawn)
    if not valid(party) or not valid(manager) then return false, 'party unavailable' end
    local summoned, eligible, chosen = party:TryGetSpawnedOtomoHandle(), {}
    local count = party:GetMaxOtomoNum()
    if count < 1 or count > 100 then return false, 'invalid party size' end
    for i=0,count-1 do
        local h = party:GetOtomoIndividualHandle(i)
        if valid(h) then
            local p = h:TryGetIndividualParameter()
            if valid(p) and not p:IsDead() and p.SaveParameter.IsPlayer == false then
                eligible[#eligible+1]=i
                if valid(summoned) and summoned:GetAddress()==h:GetAddress() then chosen=i end
            end
        end
    end
    if #eligible==0 or (valid(summoned) and not chosen) then return false, 'no eligible party Pal' end
    chosen=chosen or eligible[math.random(#eligible)]
    local handle=party:GetOtomoIndividualHandle(chosen)
    local param=handle:TryGetIndividualParameter()
    local slot=party:GetOtomoIndividualCharacterSlot(chosen)
    if not valid(slot) or slot:IsLocked() then return false, 'party slot locked' end
    local species, level=param:GetCharacterID():ToString(),param:GetLevel()
    local loc=release_floor(pawn)
    if not loc then return false, 'no safe release ground' end
    local wild=StaticFindObject(wild_controller_class)
    if not valid(wild) then LoadAsset(wild_controller_class) wild=StaticFindObject(wild_controller_class) end
    if not valid(wild) then return false, 'wild controller unavailable' end
    local sp,group=release_group(pawn)
    if not sp then return false,'no active wildlife group nearby' end
    local hooked,err=register_damage_hook()
    if not hooked then return false,err end
    local old=param.SaveParameter.OwnerPlayerUId
    local uid={A=old.A,B=old.B,C=old.C,D=old.D}
    local addr, playerAddr=handle:GetAddress(),pawn:GetAddress()
    local deadline, staged, detached=os.time()+12,false,false
    local started,requested=false,false
    if valid(summoned) then party:InactivateCurrentOtomo() end
    -- Party slots keep a standby actor even after recall. Let the holder retire
    -- that actor before spawning the same individual under the wild controller.
    local function step(cancel)
        local _, current=local_player()
        if cancel or not valid(current) or current:GetAddress()~=playerAddr or not valid(party)
            or not valid(handle) or not valid(param) or not valid(manager) then return false, 'release interrupted' end
        local member=party:GetOtomoIndividualHandle(chosen)
        local actor=handle:TryGetIndividualActor()
        if not detached then
            if not valid(member) or member:GetAddress()~=addr or not valid(slot) or slot:IsLocked()
                or slot:GetHandle():GetAddress()~=addr or param:IsDead() then return false,'party changed' end
            if valid(party:TryGetSpawnedOtomoHandle()) then return nil end
            if valid(actor) and not actor:GetCharacterParameterComponent():IsInactiveOtomo() then return nil end
            local id=slot:GetSlotId()
            if id.SlotIndex~=chosen then return false,'slot identity mismatch' end
            print('[PalChaos] Releasing original '..species..' '..handle:GetFullName()..'\n')
            party:Tmp_EmptySlot(id)
            if valid(party:GetOtomoIndividualHandle(chosen)) then return false,'party slot still occupied' end
            detached=true
            local owner=param.SaveParameter.OwnerPlayerUId
            owner.A,owner.B,owner.C,owner.D=0,0,0,0
            return nil
        end
        if not staged then
            if valid(actor) then return nil end
            staged=true
            manager:SpawnCharacterByHandle(handle,{SpawnLocation=loc,SpawnRotation={Pitch=0,Yaw=0,Roll=0},
                SpawnScale={X=1,Y=1,Z=1},ControllerClass=wild,SpawnCollisionHandlingOverride=2,bNeedAdjustToFloor=true},nil)
            return nil
        end
        if not valid(actor) or not valid(actor.Controller) then return nil end
        local cp=actor:GetCharacterParameterComponent()
        if not valid(cp) or not actor:HasAuthority() or cp:IsDead() or cp:IsDying()
            or actor:GetWorld():GetFullName()~=current:GetWorld():GetFullName()
            or cp:GetIndividualParameter():GetAddress()~=param:GetAddress()
            or actor.Controller:GetClass():GetFName():ToString()~='BP_MonsterAIController_Wild_C' then
            return false, 'wild actor verification failed'
        end
        if valid(member) or valid(cp.Trainer) or cp:IsPlayersOtomo() or cp:IsOtomo()
            or not same_guid(param.SaveParameter.OwnerPlayerUId,{A=0,B=0,C=0,D=0}) then return nil end
        local ai=actor.Controller
        if not started then
            ai:SetActiveAI(true)
            ai:PlayDefaultAction()
            started=true
            return nil
        end
        if requested then
            if param:GetGroupType()~=1 or not same_guid(param:GetGroupId(),group) then return nil end
            -- Emptying the party slot leaves a saved container link and former
            -- owners. Clear these only after the neutral transfer has committed.
            local save=param.SaveParameter
            local savedSlot=save.SlotId
            local container=savedSlot.ContainerId.ID
            container.A,container.B,container.C,container.D=0,0,0,0
            savedSlot.SlotIndex=-1
            if #save.OldOwnerPlayerUIds>0 then save.OldOwnerPlayerUIds:Empty() end
            if not utility:IsWildNPC(actor) then return nil end
            track_release(actor,handle)
            return true, 'Released original '..species..' level '..level..' as wild, slot '..chosen
        end
        if not ai:IsActiveAI() then return nil end
        local action=ai:GetAIActionComponent():GetCurrentAction_BP()
        if not valid(action) or action:GetClass():GetFName():ToString()~='BP_AIAction_WildLife_C'
            or not action.InitEnd then return nil end
        -- A manually spawned individual has no world spawner to supply a home
        -- position or walking radius. Use the actual collision-adjusted location.
        local pos=actor:K2_GetActorLocation()
        for _,key in ipairs({'SpawnedPosition','SpawnerLocation'}) do
            local origin=action[key]
            origin.X,origin.Y,origin.Z=pos.X,pos.Y,pos.Z
        end
        action.WalkingRadius=1800
        action.IsTickStop=false
        -- Transfer only after the original actor is roaming and ownership is clear.
        if not transfer_to_wild(sp,group,handle) then return false,'wildlife group changed' end
        requested=true
        return nil
    end
    return function(cancel)
        local ok, done, detail=pcall(step,cancel)
        if ok and done==true then return true,detail end
        if ok and done==nil and os.time()<deadline then return nil end
        -- Never put an already transferred wild individual back into the guild.
        if requested and valid(param) and param:GetGroupType()==1 and same_guid(param:GetGroupId(),group) then
            return false,'wildlife transfer completed, final observation interrupted'
        end
        if detached and valid(manager) and valid(handle) and valid(party) then
            if staged and valid(handle:TryGetIndividualActor()) then manager:DespawnCharacterByHandle(handle,nil) end
            local owner=param.SaveParameter.OwnerPlayerUId
            owner.A,owner.B,owner.C,owner.D=uid.A,uid.B,uid.C,uid.D
            for i=0,count-1 do
                local h=party:GetOtomoIndividualHandle(i)
                if valid(h) and h:GetAddress()==addr then return false,'Pal returned to party' end
            end
            if not party:AddOtomoHandleToFreeSlot(handle) then return false,'party recovery failed' end
        end
        return false, ok and (detail or 'release timed out') or tostring(done)
    end
end

-- The security system deduplicates incidents involving the same officer.
-- Report one at a time and stop as soon as the game increases its response.
local function response_level(spawner)
    local level = 0
    if spawner and spawner:IsValid() then
        spawner.SpawnedPoliceWantedLevels:ForEach(function(_, value)
            level = math.max(level, value:get())
        end)
    end
    return level
end

local function next_officer(spawner, attempted)
    local officer
    if spawner and spawner:IsValid() then
        spawner.SpawnedPolices:ForEach(function(key)
            local handle = key:get()
            if officer or not handle:IsValid() then return end
            local actor = handle:TryGetIndividualActor()
            if actor and actor:IsValid() and not attempted[actor:GetFullName()] then
                officer = actor
            end
        end)
    end
    return officer
end

function M.wanted()
    local controller, pawn = local_player()
    if not controller or not controller:HasAuthority() then return false, 'no local authority' end
    local utility = StaticFindObject('/Script/Pal.Default__PalUtility')
    local law = StaticFindObject('/Script/Pal.Default__PalWorldSecurityUtility')
    local security = utility:GetWorldSecuritySystem(pawn)
    local handle = pawn:GetCharacterParameterComponent().IndividualHandle
    if not security:IsValid() or not handle:IsValid() then return false, 'security unavailable' end
    local function spawner() return security:GetPoliceSpawner(handle:GetIndividualID()) end
    local prior = law:IsWantedCharacter(pawn)
    local previous = prior and response_level(spawner()) or 0
    if previous >= 5 then return bonus_hostile() end
    if prior and previous == 0 then return false, 'PIDF level unavailable' end
    local class = prior and 'BP_WorldSecurityLaw_KillPolice_C' or 'BP_WorldSecurityLaw_AreaInvasion_C'
    local trigger
    security.Laws:ForEach(function(_, entry)
        local instance = entry:get()
        if instance:IsValid() and instance:GetClass():GetFName():ToString() == class then
            trigger = instance
        end
    end)
    if not trigger then return false, 'PIDF law unavailable' end
    local function report()
        if law:IsCriminalCharacter(pawn) then security:ReportCriminal(handle, handle) end
    end
    if not prior then
        local area = {A=math.random(1,0x7fffffff), B=math.random(1,0x7fffffff), C=12345, D=54321}
        trigger:OnNotifiedEvent(pawn, area)
        local ok, err = pcall(report)
        trigger:OnNotifiedEventEnd(pawn, area)
        if not ok then error(err) end
    end
    local attempted, deadline = {}, os.time() + 12
    return function(cancel)
        if cancel or not pawn:IsValid() or not handle:IsValid() or not security:IsValid()
            or not trigger:IsValid() then return false, 'player or security system changed' end
        if law:IsWantedCharacter(pawn) then
            local police = spawner()
            local current = response_level(police)
            if current > previous then
                return true, string.format('Active PIDF response, level %d -> %d', previous, current)
            end
            if prior and current == previous and os.time() < deadline then
                local officer = next_officer(police, attempted)
                if officer then
                    attempted[officer:GetFullName()] = true
                    -- Notify the law only. No health or death changes to the officer.
                    trigger:OnNotifiedEvent({LastDamage=1, LastAttacker=pawn, SelfActor=officer})
                    report()
                end
            end
        end
        if os.time() >= deadline then return false, 'PIDF increase unconfirmed' end
    end
end

return M
