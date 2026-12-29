-- PalChaos diagnostic bridge. No game mutation is enabled.
local json = require('json')
local bridge = require('bridge')
local session_state = require('session')
local game = require('game')
local dir = os.getenv('LOCALAPPDATA') .. '/PalChaos/bridge'
local version = '0.1.0-dev'
math.randomseed(os.time())
local session = string.format('%x-%08x-%08x', os.time(), math.random(0, 0x7fffffff), math.random(0, 0x7fffffff))
print('[PalChaos] ' .. version .. ' diagnostic bridge starting; game effects disabled\n')
local sequence = 0
local guard = session_state.new(function()
    sequence = sequence + 1
    return session .. '-' .. tostring(sequence)
end)
local b = bridge.new(dir, json, session, version, guard, game)
local lucky_once = require('lucky_once')(dir,game)
if type(LoopAsync) ~= 'function' or type(ExecuteInGameThread) ~= 'function' then
    print('[PalChaos] Required UE4SS schedulers unavailable; bridge stopped\n')
else
    local scheduled = false
    -- Keep one game-thread callback outstanding across both update rates.
    local ticks_until_poll = 0
    LoopAsync(16, function()
        if scheduled then return false end
        ticks_until_poll = ticks_until_poll - 1
        local poll_bridge = ticks_until_poll <= 0
        if not poll_bridge and not game.stamina_active() then return false end
        scheduled = true
        local ok, err = pcall(ExecuteInGameThread, function()
            if game.stamina_active() then
                local updated, failure = pcall(game.tick_stamina)
                if not updated then print('[PalChaos] stamina update error: ' .. tostring(failure) .. '\n') end
            end
            local worked, failure = pcall(function()
                if not poll_bridge then return end
                ticks_until_poll = 30
                guard.update(game.observe())
                local lucky_ok,lucky_error=pcall(lucky_once,guard.status())
                if not lucky_ok then print('[Lucky] '..tostring(lucky_error)..'\n') end
                b.poll(function(callback) callback() end)
            end)
            scheduled = false
            if not worked then print('[PalChaos] bridge error: ' .. tostring(failure) .. '\n') end
        end)
        if not ok then scheduled = false; print('[PalChaos] scheduler error: ' .. tostring(err) .. '\n') end
        return false
    end)
end

require('probe')
