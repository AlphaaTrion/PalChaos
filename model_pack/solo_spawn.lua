local M={}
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
local wild_controller_class = '/Game/Pal/Blueprint/Controller/Monster/BP_MonsterAIController_Wild.BP_MonsterAIController_Wild_C'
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
local function create(species)
    local index,count,level=1,1,2
    local controller, pawn = local_player()
    if not controller or controller:HasAuthority() ~= true then
        return false, 'authoritative local player unavailable'
    end
    local movement = pawn.CharacterMovement
    if not movement or not movement:IsValid() or not movement:IsMovingOnGround() then
        return false, 'player must be standing on the ground'
    end
    local expected_class = 'BP_' .. species .. '_C'
    local class_path = string.format('/Game/Pal/Blueprint/Character/Monster/PalActorBP/%s/BP_%s.%s',
        species=='BirdDragon_Ice' and 'BirdDragon' or species, species, expected_class)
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
    local angle = math.rad((index - 1) * 360 / count)
    local radius = count > 4 and 650 or 450
    local direction_x = math.cos(angle) * forward.X - math.sin(angle) * forward.Y
    local direction_y = math.sin(angle) * forward.X + math.cos(angle) * forward.Y
    local location = {X = position.X + radius * direction_x,
        Y = position.Y + radius * direction_y, Z = position.Z + 100}
    do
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
        print('[ModelTest] database post-hook received a live ' .. species .. ' save struct\n')
        print(string.format('[ModelTest] native save skills equipped=%d mastered=%d\n',
            #save.EquipWaza, #save.MasteredWaza))
        save.CharacterClass = class
        -- Partner skill initialization indexes per-rank arrays with Rank - 1.
        local original_rank = save.Rank
        save.Rank = 1
        if save.Rank ~= 1 then return nil, 'native save rank was not set' end
        print(string.format('[ModelTest] native save rank %s -> %d\n', tostring(original_rank), save.Rank))
        local hp_value = database:GetHPBySaveParameter(save)
        local fixed_point = StaticFindObject('/Script/Pal.Default__FixedPoint64MathLibrary')
        if type(hp_value) ~= 'number' or hp_value <= 0 or not fixed_point:IsValid() then
            return nil, 'native save did not yield positive HP'
        end
        local maximum_hp = fixed_point:Convert_IntToFixedPoint64(hp_value)
        save.Hp = maximum_hp
        save.MaxHP = maximum_hp
        print('[ModelTest] creating individual with native save struct\n')
        return manager:CreateIndividual(save, nil)
    end)
    if reason then return false, reason end
    if not handle or not handle:IsValid() then return false, 'character manager returned no valid handle' end
    local handle_name = handle:GetFullName()
    local handle_address = handle:GetAddress()
    local handle_path = handle_name:match('^%S+ (.+)$')
    print('[ModelTest] create returned handle ' .. handle_name .. '\n')
    if not handle_path then return false, 'could not parse returned handle name' end
    local handle_deadline = os.time() + 5
    local spawn_deadline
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
        print('[ModelTest] SpawnCharacterByHandle returned\n')
        spawn_deadline = os.time() + 5
    end
    return function()
        local _, player = local_player()
        if not player or player:GetFullName() ~= player_name then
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
                        print('[ModelTest] recovered exact handle through object enumeration\n')
                        break
                    end
                end
                if not current_handle or not current_handle:IsValid() then
                    if os.time() < handle_deadline then return nil end
                    return false, 'created handle was absent before native placement'
                end
            end
            local live_manager = utility:GetCharacterManager(player)
            if not live_manager or not live_manager:IsValid() then return false, 'character manager changed' end
            print('[ModelTest] created handle survived to placement: ' .. handle_name .. '\n')
            place(current_handle, live_manager)
        end
        local actor = current_handle and current_handle:IsValid() and current_handle:TryGetIndividualActor()
        if actor and not actor:IsValid() then actor = nil end

        if actor then return true,actor:GetFullName() end
        if os.time() >= spawn_deadline then return false,'Actor not confirmed. Check before retrying.' end
    end
end
