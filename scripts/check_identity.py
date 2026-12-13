from pathlib import Path
from lupa import LuaRuntime
from PIL import Image
folder=Path(__file__).resolve().parents[1]/'mod/DuffyBall/Scripts'
with Image.open(folder/'GDuffy.png') as img:
    assert img.size==(384,384) and img.getextrema()[3]==(0,255)
lua=LuaRuntime()
lua.globals().folder=folder.as_posix()+'/'
lua.execute("""
function FText(s) return {ToString=function() return s end} end
function FName(s) return s end
local function obj(path)
    return {GetAddress=function(self) return self end,GetFullName=function() return path end,IsValid=function() return true end,IsVisible=function() return true end,GetOwningPlayer=function(w) return w end}
end
local portrait=obj('Transient')
function StaticFindObject() return {ImportFileAsTexture2D=function(_,_,p) assert(p==folder..'GDuffy.png') return portrait end} end
local w=obj('Image WidgetTree_1.icon')
local tex=obj('/Game/Pal/Texture/PalIcon/Normal/T_SheepBall_icon_normal')
w.Brush={ResourceObject=tex}
function w:SetBrushResourceObject(x) self.Brush.ResourceObject=x end
local t=obj('TextBlock WidgetTree_1.name')
t.text=FText('Caught Lamball!')
function t:GetText() return self.text end
function t:SetText(v) self.text=v end
local gauge=obj('Gauge WidgetTree_1.WBP_Ingame_PalHPGauge')
gauge.Text_PalName=t
local slots={}
for _,suffix in ipairs({'','_L','_R','_L2','_R2'}) do
    local slot=obj('Slot')
    local icon=obj('Icon')
    local widget=setmetatable({Brush={ResourceObject=tex}},{__index=w})
    icon.iconImage=widget
    slot.WBP_PalCommonCharacterIcon=icon
    gauge['WBP_PalCommonCharacterSlot'..suffix]=slot
    table.insert(slots,widget)
end
w=slots[1]
local scans=0
function FindAllOf(class)
    assert(class)
    if class=='WBP_Ingame_PalHPGauge_C' then return {gauge} end
    if class=='WBP_Paldex_C' or class=='WBP_Paldex_List_C' then return {} end
    scans=scans+1
    if class=='Image' then return {w} end
    return {t}
end
local tick=dofile(folder..'identity.lua')(folder)
tick()
for _,widget in ipairs(slots) do assert(widget.Brush.ResourceObject==portrait) end
assert(w.Brush.ResourceObject==portrait and t.text:ToString()=='Caught GDuffy!')
local mat=obj('MaterialInstanceDynamic WidgetTree_1.icon.MID')
mat.TextureParameterValues={ForEach=function(_,cb) cb(1,{get=function() return {ParameterValue=tex,ParameterInfo={Name=FText('Icon')}} end}) end}
function mat:SetTextureParameterValue(key,value) assert(key=='Icon') self.result=value end
function mat:K2_GetTextureParameterValue(key) assert(key=='Icon') return self.result end
w.Brush.ResourceObject=mat
t.text=FText('Cattiva')
tick()
assert(mat.result==portrait and t.text:ToString()=='Cattiva')
mat.result=tex
tick()
assert(mat.result==portrait)
local other=obj('/Game/Pal/Texture/PalIcon/Normal/T_Cat_icon_normal')
w.Brush.ResourceObject=other
for i=1,10 do
    local selected=slots[2+i%4]
    selected.Brush.ResourceObject=tex
    t.text=FText('Lamball')
    tick()
    assert(selected.Brush.ResourceObject==portrait and t.text:ToString()=='GDuffy')
end
assert(scans==0)
for i=1,40 do tick() end
assert(scans==3)
assert(w.Brush.ResourceObject==other)
local reads=0
function other:GetFullName() reads=reads+1 return '/PalIcon/T_Cat' end
for _,slot in ipairs(slots) do slot.Brush.ResourceObject=other end
for i=1,100 do tick() end
assert(reads<=10)
print('Idle portrait reads in 100 updates',reads)
slots[5].Brush.ResourceObject=tex
t.text=FText('Lamball')
assert(tick() and slots[5].Brush.ResourceObject==portrait)
local row=obj('List')
row.Text_PalName=obj('Name')
row.Text_PalName.GetText=t.GetText
row.Text_PalName.SetText=t.SetText
row.Text_PalName.text=FText('Lamball')
row.WBP_PalCommonCharacterIcon=obj('Icon')
row.WBP_PalCommonCharacterIcon.iconImage=obj('DexImage')
local dex=row.WBP_PalCommonCharacterIcon.iconImage
dex.Brush={ResourceObject=tex}
dex.SetBrushResourceObject=w.SetBrushResourceObject
function FindAllOf(class)
    if class=='WBP_Paldex_C' or class=='WBP_Paldex_List_C' then return {row} end
    return {}
end
for i=1,9 do tick() end
assert(dex.Brush.ResourceObject==portrait and row.Text_PalName.text:ToString()=='GDuffy')
""")
