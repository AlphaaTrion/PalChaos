local here=debug and debug.getinfo(1,'S').source:match('^@(.+[\\/])')
if not here or not here:match('^%a:') then
    here=[[E:\SteamLibrary\steamapps\common\Palworld\Pal\Binaries\Win64\ue4ss\Mods\GDuffyModels\Scripts\]]
end
local jobs={}
local ui={name='Viewer UI',refresh=startUI(here)}
local function makeJob(cfg,preload)
    local folder=here..'Models/'..cfg.name..'/'
    local factory=cfg.name=='DuffyBall' and lamball or rigged
    local job=factory(cfg,folder,preload)
    job.name=cfg.name
    return job
end
for _,cfg in ipairs(roster) do
    local ok,job=pcall(makeJob,cfg,false)
    if ok then
        jobs[#jobs+1]=job
    else
        print('[GDuffyModels] Cannot initialize '..cfg.name..': '..tostring(job)..'\n')
    end
end
local function invoke(job,key,...)
    if job.failed or not job[key] then return end
    local ok,err=pcall(job[key],...)
    if not ok then
        print('[GDuffyModels] '..job.name..' '..key..' paused: '..tostring(err)..'\n')
        job[key]=nil
        if key=='advance' or key=='scan' or key=='preview' then
            job.failed=true
            pcall(job.reset)
        end
    end
end
-- TEST CONTROLS
local frame=0
local function update()
    frame=frame+1
    if frame%14==0 then testTick() end
    invoke(ui,'refresh')
    meshBusy=false
    for offset=1,#jobs do
        invoke(jobs[(frame+offset)%#jobs+1],'advance')
        if meshBusy then break end
    end
    -- Stagger discovery. Reuse recall and preview queries for the whole roster.
    for i,job in ipairs(jobs) do
        local discover=(frame-i)%6==0
        if discover or (frame-i)%2==0 then invoke(job,'scan',discover) end

    end
    local copies=FindAllOf('BP_CopyMesh_ReturnToBallEmissive_C') or {}
    if #copies>0 then
        for _,job in ipairs(jobs) do invoke(job,'recall',copies) end
    end
    if frame%3==0 then
        local captures=FindAllOf('BP_PalMonsterCaptureSet_C') or {}
        -- A recycled preview must release its previous model before any new one binds.
        for _,job in ipairs(jobs) do invoke(job,'preview',captures,true) end
        if #captures>0 then
            for _,job in ipairs(jobs) do invoke(job,'preview',captures,false) end
        end
    end
end
local pending=false
LoopAsync(16,function()
    if pending then return false end
    pending=true
    ExecuteInGameThread(function()
        local ok,err=pcall(update)
        pending=false
        if not ok then print('[GDuffyModels] Update: '..tostring(err)..'\n') end
    end)
    return false
end)
print('[GDuffyModels] Ready '..#jobs..'/'..#roster..' standalone models\n')
