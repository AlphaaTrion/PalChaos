local meshBusy=false
local function rigged(cfg,folder,preload)
local function loadSections(filename,incremental)
local work=0
local sections = {}
local f = assert(io.open(folder .. filename,'r'))
for line in f:lines() do
    local bone,n,count=line:match('^(%S+) (%d+) (%d+)')
    local s={bone=bone,path=folder..cfg.texture,v={},i={},uv={},norm={}}
    for j=1,tonumber(n) do
        local x,y,z,a,b,c,u,v=f:read('n','n','n','n','n','n','n','n')
        s.v[j]={X=x,Y=y,Z=z}
        s.norm[j]={X=a,Y=b,Z=c}
        s.uv[j]={X=u,Y=v}
        if incremental then
            work=work+1
            if work>=1300 then work=0; coroutine.yield() end
        end
    end
    for j=1,tonumber(count) do
        s.i[j]=assert(f:read('n'))
        if incremental and j%10000==0 then coroutine.yield() end
    end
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
local sections
local function valid(o) return o and o:IsValid() end
local function get(path)
    local obj=StaticFindObject(path)
    assert(valid(obj),path)
    return obj
end
local baseSlot
local function bodyMaterial()
    local mat=get(cfg.material)
    if not baseSlot then
        local function inspect(name)
            local tex=mat:K2_GetTextureParameterValue(name)
            if valid(tex) and tex:GetFullName():lower():find(cfg.base,1,true) then
                baseSlot=name:ToString()
            end
        end
        local ok,err=pcall(function()
            mat.TextureParameterValues:ForEach(function(_,entry)
                inspect(entry:get().ParameterInfo.Name)
            end)
        end)
        if not ok then print('['..cfg.name..'] Parameter lookup: '..tostring(err)..'\n') end
        if not baseSlot then
            for _,key in ipairs({'BaseColor','Base Color','BaseColorTexture','BaseColorTex','Diffuse','Albedo','ColorTexture','BaseTexture','Texture_B','Base_Color'}) do
                inspect(FName(key))
                if baseSlot then break end
            end
        end
        assert(baseSlot,'Model base color parameter unavailable')
        print('['..cfg.name..'] Body texture slot '..baseSlot..'\n')
    end
    return mat,FName(baseSlot)
end
local texture
-- Only file parsing runs in a coroutine. All engine calls stay on the game thread.
local reader,building
local function ready()
    if sections then return true end
    if not reader then reader=coroutine.create(function() return loadSections('mesh.txt',true) end) end
    return false
end
local function replace(actor,preview,partial)
    local mesh=preview or actor.Mesh
    local class=get('/Script/ProceduralMeshComponent.ProceduralMeshComponent')
    local mat,slot=bodyMaterial()
    local loader=get('/Script/Engine.Default__KismetRenderingLibrary')
    local identity=get('/Script/Engine.Default__KismetMathLibrary'):MakeTransform(
        {X=0,Y=0,Z=0},{Roll=0,Pitch=0,Yaw=0},{X=1,Y=1,Z=1})
    local rig=partial or {}
    function rig:IsValid()
        if not valid(self[1]) or not valid(self[#self]) then return false end
        self.cursor=(self.cursor or 0)%#self+1
        if not valid(self[self.cursor]) then return false end
        return #self==#sections
    end
    function rig:SetVisibility(v)
        for _,p in ipairs(self) do if valid(p) then p:SetVisibility(v,false) end end
    end
    function rig:IsVisible() return self[1]:IsVisible() end
    function rig:destroy()
        for _,p in ipairs(self) do
            if valid(p) then p:K2_DestroyComponent(actor) end
        end
    end
    local ok,err=pcall(function()
        local mid=rig.mid
        local vertices=0
        local start=#rig+1
        for index=start,#sections do
            if not preview and (index-start>=6 or vertices>=3200) then break end
            local s=sections[index]
            vertices=vertices+#s.v
            local name=FName(s.bone)
            assert(mesh:GetBoneIndex(name)>=0,'missing bone '..s.bone)
            local part=actor:AddComponentByClass(class,false,identity,false)
            assert(valid(part),'component creation failed')
            rig[#rig+1]=part
            part:SetVisibility(false,false)
            part:SetCollisionEnabled(0)
            -- Coordinates are in each joint's local frame, in centimeters.
            assert(part:K2_AttachToComponent(mesh,name,2,2,2,false),s.bone)
            if preview then part:SetVisibleInSceneCaptureOnly(true) end
            if not valid(texture) then texture=loader:ImportFileAsTexture2D(actor,s.path) end
            assert(valid(texture),s.path)
            part:CreateMeshSection(0,s.v,s.i,s.norm,s.uv,{}, {},false)
            assert(part:GetNumSections()==1,'mesh section failed')
            if not mid then
                mid=part:CreateDynamicMaterialInstance(0,mat,FName('None'))
                assert(valid(mid),'material creation failed')
                rig.mid=mid
                mid:SetTextureParameterValue(slot,texture)
                local bound=mid:K2_GetTextureParameterValue(slot)
                assert(valid(bound) and bound:GetAddress()==texture:GetAddress(),'texture mismatch')
            end
            part:SetMaterial(0,mid)
            assert(part:GetMaterial(0):GetAddress()==mid:GetAddress(),'material mismatch')
        end
    end)
    if not ok then
        rig:destroy()
        error(err)
    end
    if #rig<#sections then return rig end
    print('['..cfg.name..'] Bound '..#rig..' sections to '..actor:GetFullName()..'\n')
    return rig
end
local active,pending,failed={},false,false
-- Leave visibility under game control so the Sphere can hide the character.
local function native(e)
    e.part:SetVisibility(false,false)
    if e.override and valid(e.mesh) then
        e.mesh:SetRenderInMainPass(e.main)
        e.mesh:SetRenderInDepthPass(e.depth)
        e.mesh:SetRenderCustomDepth(e.custom)
        e.mesh:SetCastShadow(e.shadow)
        if e.tick~=nil then e.mesh.VisibilityBasedAnimTickOption=e.tick end
    end
    e.override=false
end
local function sync(e)
    local mesh=e.mesh
    if not valid(e.params) then e.params=e.actor:GetCharacterParameterComponent() end
    local params=e.params
    local capture=valid(params) and params:GetIsCapturedProcessing()
    if capture~=e.capture then
        print('['..cfg.name..'] Capture processing '..tostring(capture)..'\n')
        e.capture=capture
    end
    if not e.override then
        e.main,e.depth,e.shadow=mesh.bRenderInMainPass,mesh.bRenderInDepthPass,mesh.CastShadow
        e.custom=mesh.bRenderCustomDepth
        e.tick=mesh.VisibilityBasedAnimTickOption
        e.override=true
        mesh.VisibilityBasedAnimTickOption=0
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
local function cancelBuild()
    if building and building.part and valid(building.actor) then building.part:destroy() end
    building=nil
end
local function advance()
    if meshBusy or not (reader or building) then return end
    meshBusy=true
    if reader then
        local ok,data=coroutine.resume(reader)
        assert(ok,data)
        if not data then return end
        assert(#data==cfg.sections,'section count mismatch')
        sections=data
        reader=nil
        return
    end
    local e=building
    if not valid(e.actor) or not valid(e.mesh) or not valid(e.params)
        or e.params:GetIsCapturedProcessing() or not e.mesh.bRenderInMainPass then
        cancelBuild()
        return
    end
    e.part=replace(e.actor,nil,e.part)
    if #e.part==#sections then
        building=nil
        active[e.actor:GetAddress()]=e
        sync(e)
    end
end
local function scan(discover)
    for key,e in pairs(active) do
        if valid(e.actor) and valid(e.mesh) and valid(e.part) then
            sync(e)
        else
            if valid(e.actor) then native(e) e.part:destroy() end
            active[key]=nil
        end
    end
    if not discover or building then return end
    for _,actor in ipairs(FindAllOf(cfg.actor) or {}) do
        if valid(actor) and not active[actor:GetAddress()] and actor:GetFullName():find('PersistentLevel.',1,true)
           and valid(actor.Mesh) and valid(actor.CapsuleComponent)
           and actor.Mesh:IsVisible() and actor.Mesh.bRenderInMainPass then
            local params=actor:GetCharacterParameterComponent()
            local static=actor.StaticCharacterParameterComponent
            if valid(params) and valid(static) and not params:GetIsCapturedProcessing() then
                ready()
                building={actor=actor,mesh=actor.Mesh,params=params,capture=false}
                return true
            end
        end
    end
end
-- Recall spawns a separate poseable copy, outside the live Pal actor.
local function suppressRecall(copies)
    for _,fx in ipairs(copies) do
        if valid(fx) and fx:GetFullName():find('PersistentLevel.',1,true) then
            local body=fx:GetMainMesh()
            if valid(body) and body:IsVisible() then
                local asset=body:GetSkinnedAsset()
                if valid(asset) and asset:GetFullName():lower():match(cfg.pattern) then
                    body:SetVisibility(false,false)
                    print('['..cfg.name..'] Suppressed model recall copy\n')
                end
            end
        end
    end
end
local previews={}
local function previewTick(captures,releaseOnly)
    local showing=false
    for key,e in pairs(previews) do
        if not valid(e.actor) or not valid(e.mesh) or not valid(e.part) then
            if valid(e.actor) then native(e) e.part:destroy() end
            previews[key]=nil
        end
    end
    for _,actor in ipairs(captures) do
        if valid(actor) and actor:GetFullName():find('PersistentLevel.',1,true) then
            local mesh,cam=actor.SkeletalMesh,actor.SceneCaptureComponent2D
            local asset=valid(mesh) and mesh:GetSkeletalMeshAsset()
            local target=valid(asset) and asset:GetFullName():lower():match(cfg.pattern)
            local key=actor:GetAddress()
            local e=previews[key]
            if target and valid(cam) and not actor.IsLoading then
                if not releaseOnly and ready() then
                showing=true
                if not e then
                    e={actor=actor,mesh=mesh,part=replace(actor,mesh)}
                    previews[key]=e
                end
                local entering=not e.override
                if entering then
                    e.main,e.depth,e.custom,e.shadow=mesh.bRenderInMainPass,mesh.bRenderInDepthPass,mesh.bRenderCustomDepth,mesh.CastShadow
                    e.tick=mesh.VisibilityBasedAnimTickOption
                    e.override=true
                    mesh.VisibilityBasedAnimTickOption=0
                    for _,p in ipairs(e.part) do cam:ShowOnlyComponent(p) end
                end
                if mesh.bRenderInMainPass then mesh:SetRenderInMainPass(false) end
                if mesh.bRenderInDepthPass then mesh:SetRenderInDepthPass(false) end
                if mesh.bRenderCustomDepth then mesh:SetRenderCustomDepth(false) end
                if mesh.CastShadow then mesh:SetCastShadow(false) end
                if entering then
                    e.part:SetVisibility(true,false)
                    cam:CaptureScene()
                    print('['..cfg.name..'] Model preview active\n')
                end
                end
            elseif e and e.override then
                native(e)
                if valid(cam) then for _,p in ipairs(e.part) do cam:RemoveShowOnlyComponent(p) end end
            end
        end
    end
    return showing
end

    if preload and not sections then
        sections=loadSections('mesh.txt')
        assert(#sections>0,'empty mesh')
    end
    local function dispose(entries,preview)
        for _,e in pairs(entries) do
            if valid(e.actor) then
                native(e)
                local cam=preview and e.actor.SceneCaptureComponent2D
                if cfg.name=='DuffyBall' then
                    if cam and valid(cam) then cam:RemoveShowOnlyComponent(e.part) end
                    if valid(e.part) then e.part:K2_DestroyComponent(e.actor) end
                else
                    if cam and valid(cam) then
                        for _,p in ipairs(e.part) do if valid(p) then cam:RemoveShowOnlyComponent(p) end end
                    end
                    e.part:destroy()
                end
            end
        end
    end
    return {advance=advance,scan=scan, preview=previewTick, recall=suppressRecall,
        dispose=function() cancelBuild() dispose(active,false) dispose(previews,true) end,
        reset=function()
            cancelBuild()
            for _,e in pairs(active) do pcall(native,e) end
            for _,e in pairs(previews) do pcall(native,e) end
        end}
end
