-- Read-only candidate detector. Call on the game thread; keep no UObject values.
local M = {}
local stamina_tick

function M.tick_stamina()
    if stamina_tick then stamina_tick() end
end

function M.stamina_active()
    return stamina_tick ~= nil
end

function M.observe()
    local ok, observation = pcall(function()
        local controllers = FindAllOf('PlayerController') or {}
        local found
        for _, controller in ipairs(controllers) do
            if controller:IsValid() and controller:IsLocalPlayerController() then
                if found then return nil end
                local pawn = controller.Pawn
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
            local pawn = controller.Pawn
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

function M.inspect_stat_points()
    local parameter, _, points, pawn, component = player_stat_points()
    if not parameter then return false, 'player stat points unavailable' end
    local parts = {}
    for index, stat in ipairs(player_stats) do
        parts[index] = stat[1] .. '=' .. points[index]
    end
    local fixed = StaticFindObject('/Script/Pal.Default__FixedPoint64MathLibrary')
    return true, pawn:GetFullName() .. ' points [' .. table.concat(parts, ', ')
        .. '] max HP=' .. fixed:Convert_FixedPoint64ToFloat(component:GetMaxHP())
        .. ', max stamina=' .. fixed:Convert_FixedPoint64ToFloat(component:GetMaxSP())
        .. ', defense=' .. parameter:GetDefense() .. ', unused=' .. parameter:GetUnusedStatusPoint()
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

local function wood_inventory()
    local controller, pawn = local_player()
    if not controller then return nil end
    local utility = StaticFindObject('/Script/Pal.Default__PalItemUtility')
    if not utility or not utility:IsValid() then return nil end
    return controller, pawn, utility, FName('Wood')
end

local function authoritative_inventory(controller)
    if controller:HasAuthority() ~= true then return nil end
    local state = controller.PlayerState
    if not state or not state:IsValid() then return nil end
    local inventory = state:GetInventoryData()
    if inventory and inventory:IsValid() then return inventory end
end

function M.inspect_test_wood()
    local controller, pawn, utility, id = wood_inventory()
    if not controller then return false, 'inventory unavailable' end
    local count = utility:CountLocalPlayerInventoryItemNum64(pawn, id)
    local cheat = controller.CheatManager
    return true, 'Wood count=' .. tostring(count) .. ' (' .. type(count)
        .. '), controller=' .. controller:GetFullName()
        .. ', cheat manager valid=' .. tostring(cheat ~= nil and cheat:IsValid())
        .. ', authoritative inventory valid=' .. tostring(authoritative_inventory(controller) ~= nil)
end

-- Experimental: report success only after the inventory count changes.
function M.grant_test_wood()
    local controller, pawn, utility, id = wood_inventory()
    if not controller then return false, 'inventory unavailable' end
    local before = utility:CountLocalPlayerInventoryItemNum64(pawn, id)
    if type(before) ~= 'number' then return false, 'inventory count is not numeric' end
    local inventory = authoritative_inventory(controller)
    if not inventory then return false, 'authoritative inventory unavailable' end
    local result = inventory:AddItem_ServerInternal(id, 1, false, 0, true)
    local after = utility:CountLocalPlayerInventoryItemNum64(pawn, id)
    print('[PalChaos] test Wood count before=' .. tostring(before) .. ' (' .. type(before)
        .. ') after=' .. tostring(after) .. ' (' .. type(after)
        .. ') AddItem result=' .. tostring(result) .. '\n')
    if type(after) == 'number' and after == before + 1 then
        return true, 'Wood count increased by one'
    end
    return false, 'inventory change could not be confirmed'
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

local function exploration_inventory(controller, pawn)
    local inventory = authoritative_inventory(controller)
    local utility = StaticFindObject('/Script/Pal.Default__PalUtility')
    if not inventory or not utility:IsValid() then return nil end
    local manager = utility:GetItemIDManager(pawn)
    if not manager or not manager:IsValid() then return nil end
    local entries, containers = {}, {}
    for index, item in ipairs(exploration_kit) do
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

function M.inspect_exploration_kit()
    local controller, pawn = local_player()
    if not controller then return false, 'local player unavailable' end
    local _, entries = exploration_inventory(controller, pawn)
    if not entries then return false, 'exploration item inventory unavailable' end
    local counts = {}
    for index, entry in ipairs(entries) do
        counts[index] = entry.item.name .. '=' .. entry.container:GetItemStackCount64(entry.id)
    end
    return true, table.concat(counts, ', ')
end

function M.grant_exploration_kit()
    local controller, pawn = local_player()
    if not controller then return false, 'local player unavailable' end
    local inventory, entries, containers = exploration_inventory(controller, pawn)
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
    print('[PalChaos] exploration kit: ' .. result .. '\n')
    return confirmed, result
end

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
        stamina_tick = nil
        if target and (target.MaxSPBuffRate == applied_rate or target.MaxSPBuffRate == 0) then
            target.MaxSPBuffRate = base_rate
        end
    end
    local function update(cancel)
        if completed ~= nil then return completed, detail end
        local target = resolve()
        if cancel or not target then
            restore(target)
            return false, 'removed stamina modifier after session or player change'
        end
        local player = controller.Pawn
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
    return poll
end

-- The probe retains only actor names and copied damage evidence between polls.
local watched = {}
local damage_hook_ready
local hostile_pals = {'Boar', 'Kitsunebi', 'Garm'} -- Rushoar, Foxparks, Direhowl
-- These two base assets produced normal-variant actors in the live character manager.
local normal_actor_class = {FlameBuffalo = 'BP_FlameBuffalo_Normal_C', ElecPanda = 'BP_ElecPanda_Normal_C'}
local wild_controller_class = '/Game/Pal/Blueprint/Controller/Monster/BP_MonsterAIController_Wild.BP_MonsterAIController_Wild_C'

local function register_damage_hook()
    if damage_hook_ready then return true end
    local function observe_damage(source, damage_parameter)
        if not next(watched) then return end
        local read, evidence, damage = pcall(function()
            local result = damage_parameter:get()
            local attacker, defender = result.Attacker, result.Defender
            if attacker:IsValid() and defender:IsValid() then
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
            if save.IsRarePal ~= true then return nil, 'Lucky flag rejected' end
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
        if lucky then
            if actor then
                local static = actor.StaticCharacterParameterComponent
                if static and static:IsValid() and static:IsRarePal() then
                    return true, 'Lucky GDuffy spawned: ' .. actor:GetFullName()
                end
            end
            if os.time() >= spawn_deadline then return false, 'Lucky spawn unverified' end
            return nil
        end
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
            if eligible and grounded and ai_name == 'BP_MonsterAIController_Wild_C' then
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

function M.spawn_lucky_duffy()
    if not M.observe() then return false, 'solo world unavailable' end
    return spawn_hostile_member(1, 1, 'SheepBall', 2, {}, true)
end

function M.spawn_test_lamball()
    return spawn_hostile_member(1, 1, 'SheepBall', 2)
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
    if params.gift_band == 2 then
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

return M
