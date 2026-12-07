-- One-shot read-only inventory of local controller and pawn candidates.
-- Run only on the game thread. No UObject is retained after the callback.
local function describe(label, object)
    local ok, name = pcall(function()
        if object and object:IsValid() then return object:GetFullName() end
        return 'invalid'
    end)
    print('[PalChaos probe] ' .. label .. ': ' .. tostring(ok and name or 'lookup failed') .. '\n')
end

local function inspect()
    local ok, controllers = pcall(FindAllOf, 'PlayerController')
    if not ok or not controllers then
        print('[PalChaos probe] no player controllers available\n')
        return
    end
    for index, controller in ipairs(controllers) do
        describe('controller ' .. index, controller)
        local pawn_ok, pawn = pcall(function() return controller.Pawn end)
        if pawn_ok then
            describe('pawn ' .. index, pawn)
            if pawn and pawn:IsValid() then
                local utility_ok, utility = pcall(StaticFindObject, '/Script/Pal.Default__PalUtility')
                if utility_ok and utility and utility:IsValid() then
                    local ok_multi, multi = pcall(function() return utility:IsMultiplayer(pawn) end)
                    local ok_mode, mode = pcall(function() return utility:GetNetMode(pawn) end)
                    print('[PalChaos probe] multiplayer: ' .. (ok_multi and tostring(multi) or 'unavailable') .. ', net mode: ' .. tostring(ok_mode and mode or 'unavailable') .. '\n')
                end
            end
        end
    end
end

RegisterKeyBind(Key.F8, function()
    ExecuteInGameThread(function()
        inspect()
        local game = require('game')
        local ok, _, message = pcall(game.inspect_stat_points)
        if ok then print('[PalChaos probe] ' .. message .. '\n') end
        local inspected, _, supplies = pcall(game.inspect_exploration_kit)
        if inspected then print('[PalChaos probe] exploration kit: ' .. supplies .. '\n') end
    end)
end)
print('[PalChaos probe] F8 records controller and pawn candidates\n')
