local count,objs,materials,scheduled=0,{},{},0
local methods={}
local function make(name)
 count=count+1
 return setmetatable({id=count,name=name,visible=true,bRenderInMainPass=true,bRenderInDepthPass=true,CastShadow=true,VisibilityBasedAnimTickOption=3,parts={},shown={}}, {__index=methods})
end
function methods:IsValid() return not self.destroyed end
function methods:GetAddress() return self.id end
function methods:GetFullName() return self.name end
function methods:IsVisible() return self.visible end
function methods:SetVisibility(v) self.visible=v end
function methods:SetRenderInMainPass(v) self.bRenderInMainPass=v end
function methods:SetRenderInDepthPass(v) self.bRenderInDepthPass=v end
function methods:SetRenderCustomDepth(v) self.bRenderCustomDepth=v end
function methods:SetCastShadow(v) self.CastShadow=v end
function methods:GetCharacterParameterComponent() return self end
function methods:GetIndividualParameter() return nil end
function methods:GetIsCapturedProcessing() return self.capture end
function methods:IsRarePal() return self.rare end
function methods:GetUnscaledCapsuleHalfHeight() return 50 end
function methods:GetBounds() return {BoxExtent={Z=50},Origin={X=0,Y=0,Z=0}} end
function methods:GetBoneIndex(n) assert(self.cfg.bones[n],n) return 0 end
function methods:MakeTransform(_,_,s) return s end
function methods:AddComponentByClass()
 local p=make('part')
 table.insert(self.parts,p)
 return p
end
function methods:SetCollisionEnabled(v) assert(v==0) end
function methods:K2_AttachToComponent(_,name) self.bone=name return true end
function methods:ImportFileAsTexture2D(actor,path)
 local f=assert(io.open(path,'rb'));assert(f:read(4)=='\137PNG');f:close()
 return make(path)
end
function methods:CreateMeshSection(j,v,i,n,uv)
 assert(#v==#n and #v==#uv and #i%3==0)
 for _,k in ipairs(i) do assert(k>=0 and k<#v) end
 self.sections=j+1
end
function methods:GetNumSections() return self.sections end
function methods:CreateDynamicMaterialInstance() return make('instance') end
function methods:K2_GetTextureParameterValue(n) return self.texture end
function methods:SetTextureParameterValue(n,tex) self.texture=tex end
function methods:SetMaterial(i,mid) self[i]=mid end
function methods:GetMaterial(i) return self[i] end
function methods:K2_DestroyComponent() self.destroyed=true end
function methods:GetSkeletalMeshAsset() return self.asset end
function methods:SetVisibleInSceneCaptureOnly() end
function methods:ShowOnlyComponent(p) self.shown[p]=true end
function methods:RemoveShowOnlyComponent(p) self.shown[p]=nil end
function methods:CaptureScene() self.captured=true end
function FName(s) return s end
function StaticFindObject(k)
 if k:find('BP_BirdDragon_Ice',1,true) then
  assert(k=='/Game/Pal/Blueprint/Character/Monster/PalActorBP/BirdDragon/BP_BirdDragon_Ice.BP_BirdDragon_Ice_C',k)
 end
 return materials[k] or make(k)
end
function FindAllOf(k) return objs[k] or {} end
function LoopAsync(ms,cb) scheduled=scheduled+1;tick=cb end
function ExecuteInGameThread(cb) cb() end
for _,c in ipairs(cfgs) do
 local o=make('PersistentLevel.'..c.actor)
 o.Mesh=o;o.CapsuleComponent=o;o.StaticCharacterParameterComponent=o;o.cfg=c
 objs[c.actor]={o}
 local m=make(c.material)
 m.texture=make(c.base)
 m.TextureParameterValues={ForEach=function(_,cb) cb(1,{get=function()return {ParameterInfo={Name={ToString=function()return 'Base Texture' end}}} end}) end}
 materials[c.material]=m
end
local realprint=print
function print(s) if s:find('paused') or s:find('failed') or s:find('Cannot') then error(s) end end
dofile(script)
assert(scheduled==1)
local function step(n) for i=1,n do tick() end end
step(900)
for _,c in ipairs(cfgs) do
 local o=objs[c.actor][1]
 assert(not o.bRenderInMainPass and #o.parts==(c.name=='DuffyBall' and 1 or c.sections),c.name)
 o.capture=true
end
step(3)
for _,c in ipairs(cfgs) do
 local o=objs[c.actor][1]
 for _,p in ipairs(o.parts) do assert(not p.visible) end
 o.capture=false
end
local lamb=objs.BP_SheepBall_C[1];lamb.rare=true
step(130)
assert(#lamb.parts==2 and lamb.parts[1].destroyed and lamb.parts[2].visible)
local cam=make('PersistentLevel.Preview')
cam.SkeletalMesh=cam;cam.SceneCaptureComponent2D=cam
objs.BP_PalMonsterCaptureSet_C={cam}
for i=#cfgs,1,-1 do
 local c=cfgs[i];cam.cfg=c;cam.asset=make(c.asset);cam.captured=false
 step(3)
 local n=0
 for p in pairs(cam.shown) do assert(p.visible);n=n+1 end
 assert(cam.captured and not cam.bRenderInMainPass and n==(i==1 and 1 or c.sections),c.name)
end
cam.asset=make('other');step(3)
assert(cam.bRenderInMainPass and next(cam.shown)==nil)
realprint('17 simultaneous actors, capture, Lucky GDuffy and 17 preview transitions passed')
local function file(name) return script:gsub('main%.lua$',name) end
local function status()
 local f=assert(io.open(file('test.status'),'r'));local line=f:read('l');f:close();return line
end
local token=status():match('^(%d+%-%d+) ')
assert(token,status())
local function send(action,i,key)
 local f=assert(io.open(file('test.request'),'w'));f:write((key or token)..' '..action..' '..i);f:close()
 step(14)
 return status()
end
assert(send('spawn',4,'0-0'):find('Ready'))
assert(send('spawn',4):find('single%-player'))
local ctl=make('controller')
local pawn=make('player')
ctl.Pawn=pawn
objs.PlayerController={ctl}
function methods:IsLocalPlayerController() return true end
function methods:IsDead() return false end
function methods:IsDying() return false end
function methods:GetWorld() return pawn end
function methods:HasAuthority() return true end
local multi=true
function methods:IsMultiplayer() return multi end
assert(send('spawn',4):find('single%-player'))
multi=false
cam.cfg=cfgs[4];cam.asset=make(cam.cfg.asset);step(4)
for i,c in ipairs(cfgs) do
 local o=objs[c.actor][1]
 local prev=#o.parts
 local msg=send('reload',i)
 assert(msg:find('Reloaded '..c.name),msg)
 step(30)
 assert(o.parts[prev].destroyed and #o.parts>prev and not o.bRenderInMainPass,c.name)
end
local shown=0
for p in pairs(cam.shown) do assert(not p.destroyed);shown=shown+1 end
assert(shown==cfgs[4].sections)
pawn.CharacterMovement=pawn
function methods:IsMovingOnGround() return true end
function methods:GetCharacterManager() return self end
function methods:GetDatabaseCharacterParameter() return self end
function methods:K2_GetActorLocation() return {X=0,Y=0,Z=0} end
function methods:GetActorForwardVector() return {X=1,Y=0} end
function methods:K2_GetActorRotation() return {Yaw=0} end
function methods:K2_FindFloor(_,out) out.bBlockingHit=true;out.bWalkableFloor=true end
local hook,spawned,created= nil,0,0
function RegisterHook(_,_,post) hook=post end
local originalType=type
local save={}
function type(x) if x==save then return 'userdata' end return originalType(x) end
function methods:GetInitializedCharacterSaveParemter(_,species,_,level)
 assert(level==2)
 save={CharacterID={ToString=function() return species end},Level=level,IsPlayer=false,EquipWaza={},MasteredWaza={},Rank=1}
 hook({get=function()return self end},{get=function()return true end},nil,nil,nil,nil,nil,{get=function()return save end})
 return true
end
function methods:GetHPBySaveParameter() return 100 end
function methods:Convert_IntToFixedPoint64(n) return n end
function methods:CreateIndividual()
 created=created+1
 materials.handle=make('PalIndividualCharacterHandle handle')
 return materials.handle
end
function methods:SpawnCharacterByHandle(handle,args)
 assert(handle==materials.handle and args.SpawnLocation.X==450)
 spawned=spawned+1
end
function methods:TryGetIndividualActor() return pawn end
local clock=os.time
local now=clock()
os.time=function()return now end
for i,c in ipairs(cfgs) do
 now=now+3
 local msg=send('spawn',i)
 assert(msg:find('Checking'),msg)
 step(42)
 assert(status():find('Spawned '..c.pal,1,true),status())
 assert(created==i and spawned==i and save.CharacterID:ToString()==c.actor:sub(4,-3))
end
assert(send('spawn',4):find('Wait') and spawned==17)
os.time=clock
realprint('Solo gating, stale requests, 17 reloads, preview cleanup and 17 simulated spawns passed')
function FText(s) return s end
function methods:GetOwningPlayer() return ctl end
function methods:GetText() return {ToString=function()return self.text end} end
function methods:SetText(s) self.text=s end
function methods:SetBrushResourceObject(res) self.Brush.ResourceObject=res end
local gauge=make('WidgetTree_Party')
local row=make('WidgetTree_Row')
local page=make('WidgetTree_Dex')
objs.WBP_Ingame_PalHPGauge_C={gauge}
objs.WBP_Paldex_C={page}
objs.WBP_Paldex_List_C={row}
local function slot(o)
 o.WBP_PalCommonCharacterIcon=make('icon')
 local image=make('Image WidgetTree_Icon'..o.id)
 o.WBP_PalCommonCharacterIcon.iconImage=image
 image.Brush={}
 return image
end
local images={slot(row)}
for _,suffix in ipairs({'','_L','_R','_L2','_R2'}) do
 local w=make('slot')
 gauge['WBP_PalCommonCharacterSlot'..suffix]=w
 images[#images+1]=slot(w)
end
gauge.Text_PalName=make('selected')
row.Text_PalName=make('list')
row.Text_PalName_Center=make('center')
page.RichText_LongDesc=make('desc')
local masked=make('MaterialInstanceDynamic '..images[2].name:sub(7)..'.MID')
masked.TextureParameterValues={ForEach=function(_,cb)
 cb(1,{get=function()return {ParameterValue=masked.texture,ParameterInfo={Name={ToString=function()return 'Icon' end}}} end})
end}
for _,c in ipairs(cfgs) do
 local original=make('Texture2D /Game/Pal/Texture/PalIcon/Normal/T_'..c.actor:sub(4,-3)..'_icon_normal.T_Icon')
 for _,image in ipairs(images) do image.Brush.ResourceObject=original end
 masked.texture=original
 images[2].Brush.ResourceObject=masked
 gauge.Text_PalName.text=c.pal
 row.Text_PalName.text=c.pal
 row.Text_PalName_Center.text=c.pal:upper()
 page.RichText_LongDesc.text='A '..c.pal..'!'
 step(24)
 for _,w in ipairs({gauge.Text_PalName,row.Text_PalName,row.Text_PalName_Center}) do assert(w.text==c.display,w.text) end
 assert(page.RichText_LongDesc.text=='A '..c.display..'!')
 for i,img in ipairs(images) do
  local r=i==2 and masked.texture or img.Brush.ResourceObject
  assert(r.name:find('/'..c.name..'/'..c.portrait,1,true),r.name)
 end
end
realprint('All 17 Palpedia names, descriptions, portraits and five recycled party slots passed')
