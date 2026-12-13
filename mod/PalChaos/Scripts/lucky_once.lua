-- Local request only. Claim before creating an individual, never retry an ambiguous result.
return function(dir, game)
    local path=dir..'/gduffy-lucky.request'
    local f=io.open(path,'r')
    if not f then return function() end end
    local token=f:read('l')
    f:close()
    if token~='one-lucky-sheepball' then return function() end end
    local world,stable,check,finished=nil,0,nil,false
    return function(status)
        if finished then return end
        local current=status.ready and status.world_session_id or nil
        if check then
            finished=true
            local success,detail=check(current~=world)
            if success==nil then finished=false
            else print('[Lucky] '..tostring(detail)..'\n') end
            return
        end
        if world~=current then world,stable=current,0 end
        if not current then return end
        stable=stable+1
        if stable<12 then return end
        finished=true
        local claimed=path..'.'..os.time()
        if not os.rename(path,claimed) then return end
        local callback,reason=game.spawn_lucky_duffy()
        if type(callback)=='function' then
            check,finished=callback,false
        elseif reason=='player must be standing on the ground' or reason=='no walkable floor for placement of SheepBall' then
            if os.rename(claimed,path) then stable,finished=8,false end
        else print('[Lucky] '..tostring(reason)..'\n') end
    end
end
