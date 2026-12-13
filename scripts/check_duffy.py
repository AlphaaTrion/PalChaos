from lupa import LuaRuntime
from pathlib import Path
main=Path(__file__).resolve().parents[1]/'mod/DuffyBall/Scripts/main.lua'
lua=LuaRuntime()
lua.globals().module_dir=main.parent.as_posix()
lua.execute("""
package.path=module_dir..'/?.lua;'..package.path
local open=io.open
local remembered
function io.open(path,mode)
    if not path:match('lucky%-ids.txt$') then return open(path,mode) end
    if mode=='a' then return {write=function(_,id) remembered=id end,close=function() end} end
end
function RegisterHook() error('Unexpected global hook') end
local obj={visible=true,bRenderInMainPass=true,bRenderInDepthPass=true,CastShadow=false}
function obj:GetCharacterParameterComponent() return self end
function obj:GetIndividualParameter() return self.individual end
function obj:GetIsCapturedProcessing() return capturing==true end
function obj:SetRenderInMainPass(b) self.bRenderInMainPass=b end
function obj:SetRenderInDepthPass(b) self.bRenderInDepthPass=b end
function obj:SetRenderCustomDepth(b) self.bRenderCustomDepth=b end
function obj:SetCastShadow(b) self.CastShadow=b end
function obj:IsValid() return true end
function obj:IsVisible() return self.visible end
function obj:SetVisibility(b) self.visible=b end
function obj:GetAddress() return 1 end
function obj:GetFullName() return 'PersistentLevel.BP_SheepBall_C_1' end
function obj:GetUnscaledCapsuleHalfHeight() return 55 end
function obj:MakeTransform(_,_,scale) assert(scale.X==110) return scale end
function obj:AddComponentByClass() part=setmetatable({},{__index=obj}) return part end
function obj:SetCollisionEnabled(n) assert(n==0) end
function obj:ImportFileAsTexture2D(actor,path)
    if missing then return nil end
    assert(io.open(path,'rb')):close()
    return obj
end
function obj:CreateMeshSection(j,v,i,n,uv)
    assert(#v==#n and #v==#uv and #i%3==0)
    for _,k in ipairs(i) do assert(k>=0 and k<#v) end
    local outward=0
    for k=1,#i,3 do
        local a,b,c,d=v[i[k]+1],v[i[k+1]+1],v[i[k+2]+1],n[i[k]+1]
        local x,y,z=b.X-a.X,b.Y-a.Y,b.Z-a.Z
        local u,w,r=c.X-a.X,c.Y-a.Y,c.Z-a.Z
        if (y*r-z*w)*d.X+(z*u-x*r)*d.Y+(x*w-y*u)*d.Z<0 then outward=outward+1 end
    end
    assert(outward>0.99*(#i/3))
    tris=tris+#i//3
    self.count=j+1
end
function obj:GetNumSections() return self.count end
function obj:CreateDynamicMaterialInstance() return obj end
local original={IsValid=obj.IsValid,GetFullName=function() return 'Texture2D /SheepBall/T_Sheepball_Body_B.T_Sheepball_Body_B' end}
obj.TextureParameterValues={ForEach=function(_,cb)
    for _,name in ipairs({'Mask','CustomBody'}) do
        cb(1,{get=function() return {ParameterInfo={Name={ToString=function() return name end}}} end})
    end
end}
function obj:K2_GetTextureParameterValue(name)
    if type(name)=='table' then
        if name:ToString()=='CustomBody' then return original end
    elseif not reject then return self.texture end
end
function obj:SetTextureParameterValue(name,tex) assert(name=='CustomBody') self.texture=tex end
function obj:SetMaterial(i,mid) self[i]=mid end
function obj:GetMaterial(i) return self[i] end
function obj:K2_DestroyComponent() destroyed=true end
function StaticFindObject() return obj end
function FName(v) return v end
local function effect(name)
    local body=setmetatable({visible=true},{__index=obj})
    function body:GetSkinnedAsset()
        return {IsValid=obj.IsValid,GetFullName=function() return 'SkeletalMesh /Game/Pal/'..name..'/SK_'..name..'.SK_'..name end}
    end
    return {IsValid=obj.IsValid,GetFullName=obj.GetFullName,GetMainMesh=function() return body end}
end
local recall,other=effect('SheepBall'),effect('Penguin')
function FindAllOf(class)
    assert(class)
    if class=='BP_CopyMesh_ReturnToBallEmissive_C' then return {recall,other} end
    if class=='BP_PalMonsterCaptureSet_C' then return {} end
    if class=='BP_SheepBall_C' then return {obj} end
    error('simulated UI failure')
end
function LoopAsync(ms,cb) tick=cb end
function ExecuteInGameThread(cb) cb() end
obj.Mesh=obj
obj.StaticCharacterParameterComponent=obj
function obj:IsRarePal() return false end
obj.CapsuleComponent=obj
missing=true
tris=0
dofile(path)
tick()
assert(destroyed and obj.visible)
missing=false
reject=true
destroyed=false
dofile(path)
tick()
assert(destroyed and obj.visible)
reject=false
tris=0
dofile(path)
tick()
tick()
assert(part.visible and not obj.bRenderInMainPass and tris==29852)
assert(not recall:GetMainMesh().visible and other:GetMainMesh().visible)
capturing=true
tick()
assert(not part.visible and not obj.bRenderInMainPass and not obj.bRenderInDepthPass and not obj.CastShadow)
obj.bRenderCustomDepth=true
obj.bRenderInMainPass=true
tick()
assert(not part.visible and not obj.bRenderCustomDepth and not obj.bRenderInMainPass)
obj.visible=false
capturing=false
local discoveries,previewScans=0,0
local find=FindAllOf
function FindAllOf(class)
    if class=='BP_SheepBall_C' then discoveries=discoveries+1 end
    if class=='BP_PalMonsterCaptureSet_C' then previewScans=previewScans+1 end
    return find(class)
end
for i=1,120 do tick() end
assert(discoveries<=48 and discoveries>=40)
print('Discoveries in 120 updates',discoveries)
print('Preview searches in 120 updates',previewScans)
assert(previewScans>0 and previewScans<=12)
local function idleUpdate()
    for i=1,3 do tick() end
end
assert(not part.visible and not obj.visible)
obj.visible=true
idleUpdate()
assert(part.visible and not obj.bRenderInMainPass and tris==29852)
obj.bHiddenInGame=true
idleUpdate()
assert(not part.visible and not obj.bRenderInMainPass)
obj.bHiddenInGame=false
idleUpdate()
assert(part.visible)
capturing=true
idleUpdate()
assert(not part.visible)
capturing=false
idleUpdate()
assert(part.visible and tris==29852)
-- Capture removes the world actor. Summoning creates a new actor and mesh.
capturing=true
idleUpdate()
local retired=part
assert(not retired.visible)
function retired:IsValid() return false end
function FindAllOf() return {} end
idleUpdate()
local summoned=setmetatable({visible=true,bRenderInMainPass=true,bRenderInDepthPass=true},{__index=obj})
summoned.Mesh=summoned
summoned.CapsuleComponent=summoned
function summoned:GetAddress() return 2 end
function summoned:GetFullName() return 'PersistentLevel.BP_SheepBall_C_2' end
function FindAllOf(class) if class=='BP_SheepBall_C' then return {summoned} end return {} end
capturing=false
idleUpdate()
assert(part~=retired and part.visible and not summoned.bRenderInMainPass and tris==59704)
local shiny=setmetatable({visible=true,bRenderInMainPass=true,bRenderInDepthPass=true},{__index=obj})
shiny.Mesh=shiny
shiny.StaticCharacterParameterComponent=shiny
local checks=0
function shiny:IsRarePal() checks=checks+1 return true end
function shiny:GetAddress() return 3 end
function FindAllOf(class) if class=='BP_SheepBall_C' then return {summoned,shiny} end return {} end
local normalPart=part
for i=1,30 do tick() end
assert(checks==1 and part~=normalPart and normalPart.visible and part.visible)
assert(tris==59704+29852-21120+5720)
local before=tris
summoned.individual={IsValid=obj.IsValid,IsRarePal=function() return false end,SaveParameter={IsRarePal=true}}
function summoned.individual:GetPalId() return {InstanceId={A=1,B=2,C=3,D=4}} end
for i=1,190 do tick() end
assert(tris==before+14452 and not normalPart.visible)
assert(remembered=='1-2-3-4')
summoned.individual.SaveParameter.IsRarePal=false
local recalled=setmetatable({visible=true,bRenderInMainPass=true,bRenderInDepthPass=true},{__index=summoned})
recalled.Mesh=recalled
function recalled:GetAddress() return 5 end
function FindAllOf(class) if class=='BP_SheepBall_C' then return {recalled} end return {} end
idleUpdate()
assert(tris==before+2*14452)
local preview=setmetatable({},{__index=obj})
local body=setmetatable({bRenderInMainPass=true,bRenderInDepthPass=true},{__index=obj})
preview.SkeletalMesh=body
preview.SceneCaptureComponent2D=preview
function preview:GetAddress() return 4 end
local asset=effect('SheepBall'):GetMainMesh():GetSkinnedAsset()
function asset:GetBounds() return {BoxExtent={Z=55},Origin={X=0,Y=0,Z=55}} end
function body:GetSkeletalMeshAsset() return asset end
function obj:K2_AttachToComponent(parent) return parent==body end
function obj:SetVisibleInSceneCaptureOnly(v) assert(v) end
function preview:ShowOnlyComponent(p) assert(p==part) end
function preview:CaptureScene() assert(part.visible) end
function preview:RemoveShowOnlyComponent(p) assert(not p.visible) end
function FindAllOf(class) if class=='BP_PalMonsterCaptureSet_C' then return {preview} end return {} end
for i=1,4 do idleUpdate() end
assert(not body.bRenderInMainPass and part.visible)
asset=effect('Penguin'):GetMainMesh():GetSkinnedAsset()
idleUpdate()
assert(body.bRenderInMainPass and not part.visible)
""".replace('dofile(path)','dofile([['+str(main)+']])'))
