local token=tostring(os.time())..'-'..tostring(math.floor(os.clock()*1000))
local function report(msg)
    print('[ModelTest] '..msg..'\n')
    local f=io.open(here..'test.status','w')
    if f then f:write(token..' '..msg);f:close() end
end
local stale=io.open(here..'test.request','r')
if stale then
    stale:close()
    local clear=io.open(here..'test.request','w')
    if clear then clear:close() end
end
local check,selected,deadline
local function processTest()
    if check then
        local ok,status,msg=pcall(check)
        if ok and status==nil then return end
        check=nil
        if ok and status then
            report('Spawned '..selected.pal..' | '..selected.name)
        else
            report('Check failed: '..tostring(ok and msg or status))
        end
        return
    end
    local f=io.open(here..'test.request','r')
    if not f then return end
    local line=f:read('l') or '';f:close()
    if line=='' then return end
    local session,action,id=line:match('^(%d+%-%d+) (%a+) (%d+)$')
    local used=assert(io.open(here..'test.request','w'));used:close()
    if os.remove then pcall(os.remove,here..'test.request') end
    if session~=token then return end
    local cfg=roster[tonumber(id)]
    if not cfg or (action~='spawn' and action~='reload') then return report('Invalid selection') end
    local controller,pawn=local_player()
    if not M.observe() or not controller or not controller:HasAuthority() then
        return report('Enter a single-player world first')
    end
    if action=='reload' then
        for i,old in ipairs(jobs) do
            if old.name==cfg.name then
                local new=makeJob(cfg,true)
                old.dispose()
                jobs[i]=new
                new.scan(true)
                return report('Reloaded '..cfg.name..' from installed files')
            end
        end
        return report('Model unavailable')
    end
    if deadline and os.time()<deadline then return report('Wait a moment before spawning again') end
    deadline=os.time()+2
    selected=cfg
    local species=assert(cfg.actor:match('^BP_(.+)_C$'))
    local why
    check,why=create(species)
    if not check then return report(tostring(why)) end
    report('Checking '..cfg.pal..'...')
end
report('Ready')
local function testTick()
    local ok,err=pcall(processTest)
    if not ok then check=nil;report('Error: '..tostring(err)) end
end
