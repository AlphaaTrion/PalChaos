-- Standard Lamballs only. The character capsule stays authoritative.
local folder = debug and debug.getinfo(1,'S').source:match('^@(.+[\\/])')
if not folder or not folder:match('^%a:') then
    folder=[[E:\SteamLibrary\steamapps\common\Palworld\Pal\Binaries\Win64\ue4ss\Mods\DuffyBall\Scripts\]]
end
assert(folder,'DuffyBall requires the script directory')
local function loadSections(filename)
local sections = {}
local f = assert(io.open(folder .. filename,'r'))
for line in f:lines() do
    local file,n,count=line:match('^(%S+) (%d+) (%d+)')
    local s={file=file,path=folder..file,v={},i={},uv={},norm={}}
    for j=1,tonumber(n) do
        local x,y,z,a,b,c,u,v=f:read('n','n','n','n','n','n','n','n')
        s.v[j]={X=x,Y=y,Z=z}
        s.norm[j]={X=a,Y=b,Z=c}
        s.uv[j]={X=u,Y=v}
    end
    for j=1,tonumber(count) do s.i[j]=assert(f:read('n')) end
    -- mesh.txt retains Blender winding. Unreal's procedural mesh uses
    -- clockwise front faces. Keep each vertex's normal and UV intact.
    for j=1,#s.i,3 do
        s.i[j+1],s.i[j+2]=s.i[j+2],s.i[j+1]
    end
    f:read('l')
    sections[#sections+1]=s
end
f:close()
return sections
end
local sections=loadSections('mesh.txt')
assert(#sections==6)
local lucky={}
for _,s in ipairs(sections) do
    if s.file=='Crystal_acetate.png' then
        lucky[#lucky+1]={path=folder..'DarkFrames.png',v=s.v,i=s.i,uv=s.uv,norm=s.norm}
    elseif s.file~='Walnut_brown.png' then
        lucky[#lucky+1]=s
    end
end
lucky[#lucky+1]=assert(loadSections('lucky.txt')[1])
assert(#lucky==6)
local function valid(o) return o and o:IsValid() end
local function get(path)
    local obj=StaticFindObject(path)
    assert(valid(obj),path)
    return obj
end
local baseSlot
local function bodyMaterial()
    local mat=get('/Game/Pal/Model/Character/Monster/SheepBall/MI_Sheepball_Body.MI_Sheepball_Body')
    if not baseSlot then
        local function inspect(name)
            local tex=mat:K2_GetTextureParameterValue(name)
            if valid(tex) and tex:GetFullName():lower():find('t_sheepball_body_b.',1,true) then
                baseSlot=name:ToString()
            end
        end
        local ok,err=pcall(function()
            mat.TextureParameterValues:ForEach(function(_,entry)
                inspect(entry:get().ParameterInfo.Name)
            end)
        end)
        if not ok then print('[DuffyBall] Parameter lookup: '..tostring(err)..'\n') end
        if not baseSlot then
            for _,key in ipairs({'BaseColor','Base Color','BaseColorTexture','BaseColorTex','Diffuse','Albedo','ColorTexture','BaseTexture','Texture_B','Base_Color'}) do
                inspect(FName(key))
                if baseSlot then break end
            end
        end
        assert(baseSlot,'Lamball base color parameter unavailable')
        print('[DuffyBall] Body texture slot '..baseSlot..'\n')
    end
    return mat,FName(baseSlot)
end
local function replace(actor,rare,preview)
    local h,origin,yaw
    if preview then
        local bounds=preview:GetSkeletalMeshAsset():GetBounds()
        h=bounds.BoxExtent.Z*2
        origin=bounds.Origin
        yaw=90
    else
        h=actor.CapsuleComponent:GetUnscaledCapsuleHalfHeight()*2
    end
    assert(h>0)
    local class=get('/Script/ProceduralMeshComponent.ProceduralMeshComponent')
    local mat,slot=bodyMaterial()
    local loader=get('/Script/Engine.Default__KismetRenderingLibrary')
    local transform=get('/Script/Engine.Default__KismetMathLibrary'):MakeTransform(
        origin or {X=0,Y=0,Z=0},{Roll=0,Pitch=0,Yaw=yaw or 0},{X=h,Y=h,Z=h})
    local part=actor:AddComponentByClass(class,false,transform,false)
    assert(valid(part),'component creation failed')
    local ok,err=pcall(function()
        part:SetVisibility(false,false)
        part:SetCollisionEnabled(0)
        if preview then
            assert(part:K2_AttachToComponent(preview,FName('None'),0,0,0,false))
            part:SetVisibleInSceneCaptureOnly(true)
        end
        for j,s in ipairs(rare and lucky or sections) do
            if not valid(s.tex) then s.tex=loader:ImportFileAsTexture2D(actor,s.path) end
            assert(valid(s.tex),s.path)
            part:CreateMeshSection(j-1,s.v,s.i,s.norm,s.uv,{}, {},false)
            assert(part:GetNumSections()==j,'mesh section failed')
            local mid=part:CreateDynamicMaterialInstance(j-1,mat,FName('None'))
            assert(valid(mid),'material creation failed')
            mid:SetTextureParameterValue(slot,s.tex)
            local bound=mid:K2_GetTextureParameterValue(slot)
            assert(valid(bound) and bound:GetAddress()==s.tex:GetAddress(),'texture mismatch '..s.path)
            part:SetMaterial(j-1,mid)
            assert(part:GetMaterial(j-1):GetAddress()==mid:GetAddress(),'material mismatch '..s.path)
        end
    end)
    if not ok then
        part:K2_DestroyComponent(actor)
        error(err)
    end
    print('[DuffyBall] Replaced '..(rare and 'Lucky ' or '')..actor:GetFullName()..'\n')
    return part
end
local active,pending,failed={},false,false
-- Leave visibility under game control so the Sphere can hide the character.
local function native(e)
    if valid(e.part) then e.part:SetVisibility(false,false) end
    if e.override and valid(e.mesh) then
        e.mesh:SetRenderInMainPass(e.main)
        e.mesh:SetRenderInDepthPass(e.depth)
        e.mesh:SetRenderCustomDepth(e.custom)
        e.mesh:SetCastShadow(e.shadow)
    end
    e.override=false
end
-- Remember only confirmed Lucky individuals. A player ID or actor address
-- would also match unrelated Lamballs after recall.
local known={}
local cache=folder..'lucky-ids.txt'
local saved=io.open(cache,'r')
if saved then
    for id in saved:lines() do known[id]=true end
    saved:close()
end
local function instanceKey(individual)
    local id=individual:GetPalId().InstanceId
    if not (id.A and id.B and id.C and id.D) then return nil end
    if id.A==0 and id.B==0 and id.C==0 and id.D==0 then return nil end
    return string.format('%s-%s-%s-%s',id.A,id.B,id.C,id.D)
end
local function rarity(actor,params)
    local individual=params:GetIndividualParameter()
    local static=actor.StaticCharacterParameterComponent
    local rare=valid(static) and static:IsRarePal() or false
    if not valid(individual) then return rare end
    rare=rare or individual:IsRarePal() or (individual.SaveParameter and individual.SaveParameter.IsRarePal)
    local ok,id=pcall(instanceKey,individual)
    if ok and id then
        if known[id] then return true end
        if rare then
            known[id]=true
            local file=io.open(cache,'a')
            if file then file:write(id,'\n') file:close() end
        end
    end
    return rare
end
local function sync(e)
    local mesh=e.mesh
    if not valid(e.params) then e.params=e.actor:GetCharacterParameterComponent() end
    local params=e.params
    local capture=valid(params) and params:GetIsCapturedProcessing()
    if not e.rare and valid(params) and not capture then
        e.retry=(e.retry or 0)+1
        if e.retry==4 or e.retry==14 or e.retry%60==0 then
            if rarity(e.actor,params) then
                local old=e.part
                e.part=replace(e.actor,true)
                e.rare=true
                old:SetVisibility(false,false)
                old:K2_DestroyComponent(e.actor)
            end
        end
    end
    if capture~=e.capture then
        print('[DuffyBall] Capture processing '..tostring(capture)..'\n')
        e.capture=capture
    end
    if not e.override then
        e.main,e.depth,e.shadow=mesh.bRenderInMainPass,mesh.bRenderInDepthPass,mesh.CastShadow
        e.custom=mesh.bRenderCustomDepth
        e.override=true
    end
    -- Capture can re-enable the native outline. Only restore the original
    -- render flags when removing the replacement or recovering from an error.
    if mesh.bRenderInMainPass then mesh:SetRenderInMainPass(false) end
    if mesh.bRenderInDepthPass then mesh:SetRenderInDepthPass(false) end
    if mesh.bRenderCustomDepth then mesh:SetRenderCustomDepth(false) end
    if mesh.CastShadow then mesh:SetCastShadow(false) end
    local show=valid(params) and not capture and mesh:IsVisible() and not mesh.bHiddenInGame
    if e.part:IsVisible()~=show then e.part:SetVisibility(show,false) end
end
local function scan()
    for key,e in pairs(active) do
        if valid(e.actor) and valid(e.mesh) and valid(e.part) then
            sync(e)
        else
            if valid(e.actor) then native(e) end
            active[key]=nil
        end
    end
    for _,actor in ipairs(FindAllOf('BP_SheepBall_C') or {}) do
        if valid(actor) and not active[actor:GetAddress()] and actor:GetFullName():find('PersistentLevel.',1,true)
           and valid(actor.Mesh) and valid(actor.CapsuleComponent)
           and actor.Mesh:IsVisible() and actor.Mesh.bRenderInMainPass then
            local params=actor:GetCharacterParameterComponent()
            local static=actor.StaticCharacterParameterComponent
            if valid(params) and valid(static) and not params:GetIsCapturedProcessing() then
                local rare=rarity(actor,params)
                local e={actor=actor,mesh=actor.Mesh,params=params,rare=rare,part=replace(actor,rare),capture=false}
                active[actor:GetAddress()]=e
                sync(e)
                return true
            end
        end
    end
end
-- Recall spawns a separate poseable copy, outside the live Pal actor.
local function suppressRecall()
    for _,fx in ipairs(FindAllOf('BP_CopyMesh_ReturnToBallEmissive_C') or {}) do
        if valid(fx) and fx:GetFullName():find('PersistentLevel.',1,true) then
            local body=fx:GetMainMesh()
            if valid(body) and body:IsVisible() then
                local asset=body:GetSkinnedAsset()
                if valid(asset) and asset:GetFullName():lower():match('/sheepball/sk_sheepball%.sk_sheepball$') then
                    body:SetVisibility(false,false)
                    print('[DuffyBall] Suppressed GDuffy recall copy\n')
                end
            end
        end
    end
end
local previews={}
local function previewTick()
    local showing=false
    for key,e in pairs(previews) do
        if not valid(e.actor) or not valid(e.mesh) or not valid(e.part) then
            if valid(e.actor) then native(e) end
            previews[key]=nil
        end
    end
    for _,actor in ipairs(FindAllOf('BP_PalMonsterCaptureSet_C') or {}) do
        if valid(actor) and actor:GetFullName():find('PersistentLevel.',1,true) then
            local mesh,cam=actor.SkeletalMesh,actor.SceneCaptureComponent2D
            local asset=valid(mesh) and mesh:GetSkeletalMeshAsset()
            local target=valid(asset) and asset:GetFullName():lower():match('/sheepball/sk_sheepball%.sk_sheepball$')
            local key=actor:GetAddress()
            local e=previews[key]
            if target and valid(cam) and not actor.IsLoading then
                showing=true
                if not e then
                    e={actor=actor,mesh=mesh,part=replace(actor,false,mesh)}
                    previews[key]=e
                end
                local entering=not e.override
                if entering then
                    e.main,e.depth,e.custom,e.shadow=mesh.bRenderInMainPass,mesh.bRenderInDepthPass,mesh.bRenderCustomDepth,mesh.CastShadow
                    e.override=true
                    cam:ShowOnlyComponent(e.part)
                end
                if mesh.bRenderInMainPass then mesh:SetRenderInMainPass(false) end
                if mesh.bRenderInDepthPass then mesh:SetRenderInDepthPass(false) end
                if mesh.bRenderCustomDepth then mesh:SetRenderCustomDepth(false) end
                if mesh.CastShadow then mesh:SetCastShadow(false) end
                if entering then
                    e.part:SetVisibility(true,false)
                    cam:CaptureScene()
                    print('[DuffyBall] GDuffy preview active\n')
                end
            elseif e and e.override then
                native(e)
                if valid(cam) then cam:RemoveShowOnlyComponent(e.part) end
            end
        end
    end
    return showing
end
local previewReady=true
local recallReady=true
local uiReady,refresh=pcall(function() return require('identity')(folder) end)
if not uiReady then print('[DuffyBall] UI unavailable: '..tostring(refresh)..'\n') end
local fast,idle,previewWait=12,0,0
LoopAsync(16,function()
    if failed then return true end
    if pending then return false end
    pending=true
    ExecuteInGameThread(function()
        -- Refresh the party before building a newly summoned mesh.
        if uiReady then
            local success,message,dexOpen=pcall(refresh)
            if dexOpen then previewWait=0 end
            if success and message then fast=12 end
            if not success then
                uiReady=false
                print('[DuffyBall] UI paused: '..tostring(message)..'\n')
            end
        end
        idle=idle+1
        if fast==0 and idle<3 then
            pending=false
            return
        end
        idle=0
        fast=math.max(0,fast-1)
        local ok,err=pcall(scan)
        if ok and err then fast=12 end
        if previewWait>0 then previewWait=previewWait-1 end
        if ok and previewReady and previewWait==0 then
            local success,message=pcall(previewTick)
            previewWait=success and message and 1 or 4
            if not success then
                previewReady=false
                for _,e in pairs(previews) do pcall(native,e) end
                print('[DuffyBall] Preview paused: '..tostring(message)..'\n')
            end
        end
        if ok and recallReady then
            local success,message=pcall(suppressRecall)
            if not success then
                recallReady=false
                print('[DuffyBall] Recall override paused: '..tostring(message)..'\n')
            end
        end
        pending=false
        if not ok then
            failed=true
            for _,e in pairs(active) do pcall(native,e) end
            print('[DuffyBall] Stopped: '..tostring(err)..'\n')
        end
    end)
    return false
end)
print('[DuffyBall] Loaded GDuffy v11 cached party refresh\n')
