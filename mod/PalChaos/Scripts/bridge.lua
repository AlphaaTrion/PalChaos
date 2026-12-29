-- Single writer per mailbox. This is a diagnostic-only bridge, not a game adapter.
local M = {}
function M.new(dir, json, session, version, guard, effects)
    local command, result, status = dir..'/command.json', dir..'/result.json', dir..'/status.json'
    local pending, handled = false, {}
    local check_effect, effect_answer
    local function exists(path) local f=io.open(path,'rb'); if f then f:close(); return true end; return false end
    local function publish(path, value)
        if exists(path) then return false end
        local temp=path..'.lua.tmp'
        local f=io.open(temp,'wb'); if not f then return false end
        local ok = f:write(json.encode(value)); f:close()
        if not ok then os.remove(temp); return false end
        local moved=os.rename(temp,path)
        if not moved then os.remove(temp); return false end
        return true
    end
    local function response(id, statusname, code, message)
        return {v=1,id=id or '',session_id=session,status=statusname,code=code,message=message}
    end
    local function reject(c, code, msg, state) return response(type(c)=='table' and c.id or '',state or 'rejected',code,msg) end
    local function process(c)
        if type(c)~='table' or c.v~=1 then return reject(c,'invalid_version','Invalid protocol version') end
        if type(c.id)~='string' or #c.id<1 or #c.id>80 or not c.id:match('^[%w%-]+$') then return reject(c,'invalid_id','Invalid command ID') end
        if c.session_id~=session then return reject(c,'invalid_session','Session changed') end
        if type(c.expires_at)~='number' or c.expires_at%1~=0 then return reject(c,'invalid_expiry','Expected Unix UTC expiry') end
        if c.expires_at<=os.time() then return reject(c,'expired','Command expired','expired') end
        if handled[c.id] then return reject(c,'duplicate','Command ID already handled') end
        handled[c.id]=true
        if c.action == 'arm' then
            if not guard or not guard.arm(c.world_session_id) then
                return reject(c, 'not_ready', 'No verified solo world session is available')
            end
            return response(c.id, 'succeeded', 'armed', 'Current world session armed')
        end
        if c.action=='ping' and type(c.params)=='table' and next(c.params)==nil then
            return response(c.id,'succeeded','ok','Ping ran on game thread; world readiness is unverified')
        end
        local group = c.action == 'spawn_hostile_group'
        local stamina = c.action == 'reduce_stamina'
        if (group or c.action == 'player_defeat') and (not effects or not effects[c.action]) then
            return reject(c, 'unsupported', 'Effect unavailable')
        end
        if (group or stamina
                or c.action == 'upgrade_random_stat' or c.action == 'grant_level_weapon'
                or c.action == 'wanted' or c.action == 'player_defeat' or c.action == 'release_pal'
                or c.action == 'immobilize' or c.action == 'spawn_lucky'
                or c.action == 'grant_sphere' or c.action == 'grant_exploration_kit') and effects and effects[c.action] then
            if not guard or not guard.permits(c.world_session_id) then
                return reject(c, 'not_ready', 'World session is no longer ready')
            end
            if type(c.params) ~= 'table' then
                return reject(c, 'invalid_params', 'Expected a parameter object')
            end
            if group then
                local count = c.params.count
                if type(count) ~= 'number' or count % 1 ~= 0 or count < 1 or count > 10 then
                    return reject(c, 'invalid_params', 'Expected a group size from 1 to 10')
                end
                local mode = c.params.level_mode
                if mode ~= nil and (c.params.gift_band ~= nil or not (
                    (mode == 'fixed15' and (count == 1 or count == 5)) or
                    ((mode == 'match' or mode == 'bonus10') and count == 1))) then
                    return reject(c, 'invalid_params', 'Unknown level policy')
                end
                local band = c.params.gift_band
                if band ~= nil and (count ~= 1 or (band ~= 2 and band ~= 5)) then
                    return reject(c, 'invalid_params', 'Unknown gift encounter')
                end
                for key in pairs(c.params) do
                    if key ~= 'count' and key ~= 'gift_band' and key ~= 'level_mode' then return reject(c, 'invalid_params', 'Unexpected group parameter') end
                end
            elseif c.action == 'grant_sphere' then
                if type(c.params.item) ~= 'string' or next(c.params, 'item') or next(c.params) ~= 'item' then
                    return reject(c, 'invalid_params', 'Expected one sphere type')
                end
            elseif stamina then
                if not ((c.params.percent == 25 and c.params.seconds == 30)
                    or (c.params.percent == 50 and c.params.seconds == 120)) then
                    return reject(c, 'invalid_params', 'Unknown stamina debuff')
                end
                for key in pairs(c.params) do
                    if key ~= 'percent' and key ~= 'seconds' then
                        return reject(c, 'invalid_params', 'Unexpected stamina parameter')
                    end
                end
            elseif next(c.params) ~= nil then
                return reject(c, 'invalid_params', 'No parameters expected')
            end
            local ok, success, message = pcall(effects[c.action], c.params)
            if ok and type(success) == 'function' then
                check_effect = function()
                    if not guard.permits(c.world_session_id) then
                        local checked, confirmed, detail = pcall(success, true, group or c.action == 'player_defeat')
                        if checked and confirmed == true and (group or c.action == 'player_defeat') then
                            return response(c.id, 'succeeded', 'ok', detail)
                        end
                        return response(c.id, 'unknown', 'world_changed',
                            'World changed during effect verification' .. (checked and detail and (': ' .. detail) or ''))
                    end
                    local checked, confirmed, detail = pcall(success)
                    if checked and confirmed == nil then return nil end
                    if checked and confirmed then return response(c.id, 'succeeded', 'ok', detail) end
                    pcall(success, true)
                    return response(c.id, 'unknown', 'unconfirmed', checked and detail or tostring(confirmed))
                end
                return nil
            end
            if not ok or not success then
                if not ok then print('[PalChaos] effect error: ' .. tostring(success) .. '\n') end
                return response(c.id, 'unknown', 'unconfirmed', ok and message or 'Effect outcome could not be confirmed')
            end
            return response(c.id, 'succeeded', 'ok', message)
        end
        return reject(c,'unsupported','Action disabled pending live compatibility validation')
    end
    local function poll(schedule)
        local snapshot = guard and guard.status() or {ready=false, armed=false}
        publish(status,{v=1,session_id=session,mod_version=version,heartbeat_at=os.time(),
            ready=snapshot.ready, armed=snapshot.armed,
            world_session_id=snapshot.world_session_id,
            reason='world_detection_unverified'})
        if check_effect then
            effect_answer = effect_answer or check_effect()
            if effect_answer and publish(result, effect_answer) then
                os.remove(command)
                check_effect, effect_answer = nil, nil
            end
            return
        end
        if pending or exists(result) then return end
        local f=io.open(command,'rb'); if not f then return end
        local raw=f:read(8193); f:close()
        local c, failure
        if #raw>8192 then failure=reject(nil,'oversized','Command exceeds 8192 bytes')
        else
            local ok, value=pcall(json.decode,raw)
            if not ok then failure=reject(nil,'malformed','Invalid JSON') else c=value end
        end
        pending=true
        local ok, err=pcall(schedule,function()
            local worked, answer=pcall(function() return failure or process(c) end)
            if not worked then answer=reject(c,'internal_error','Command processing failed') end
            -- Retain command if result cannot be published; never re-execute in this process.
            if answer then
                if publish(result,answer) then os.remove(command) else print('[PalChaos] result publication failed; manual recovery required\n') end
            end
            pending=false
        end)
        if not ok then pending=false; print('[PalChaos] scheduler failure: '..tostring(err)..'\n') end
    end
    return {poll=poll}
end
return M
