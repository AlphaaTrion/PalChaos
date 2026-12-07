-- Tracks copied world identifiers only. The caller supplies a fresh observation
-- from the game thread; no Unreal object references are kept between calls.
local M = {}

function M.new(make_session)
    local world_key
    local player_key
    local session_id
    local armed = false
    local ready = false

    local function update(observation)
        local valid = type(observation) == 'table'
            and observation.solo == true
            and type(observation.world_key) == 'string'
            and observation.world_key ~= ''
            and observation.player_valid == true
            and type(observation.player_key) == 'string'
            and observation.player_key ~= ''

        if not valid then
            world_key = nil
            player_key = nil
            session_id = nil
            ready = false
            armed = false
            return
        end

        if observation.world_key ~= world_key or observation.player_key ~= player_key then
            world_key = observation.world_key
            player_key = observation.player_key
            session_id = make_session()
        end
        ready = true
        armed = true
    end

    local function arm(requested_session)
        if not ready or requested_session ~= session_id then
            return false
        end
        armed = true
        return true
    end

    local function status()
        return {ready = ready, armed = armed, world_session_id = session_id}
    end

    local function permits(requested_session)
        return ready and armed and requested_session == session_id
    end

    return {update = update, arm = arm, status = status, permits = permits}
end

return M
