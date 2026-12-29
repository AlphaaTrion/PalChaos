local function startUI(here)
    local icons,labels={},{}
    for _,cfg in ipairs(roster) do
        icons['t_'..cfg.actor:sub(4,-3):lower()..'_icon_normal']=cfg
        labels[cfg.pal:lower()]=cfg.display
    end
    local function valid(o) return o and o:IsValid() end
    local function texture(widget,cfg)
        if not valid(cfg.icon) then
            local lib=StaticFindObject('/Script/Engine.Default__KismetRenderingLibrary')
            cfg.icon=lib:ImportFileAsTexture2D(widget,here..'Models/'..cfg.name..'/'..cfg.portrait)
            assert(valid(cfg.icon),cfg.name..' portrait unavailable')
        end
        return cfg.icon
    end
    local function matches(path)
        local key=path:lower():match('/palicon/.-/([%w_]+)%.')
        return icons[key]
    end
    -- Only cache the five persistent party widgets. Menu widgets are recycled.
    local brushes={}
    local function image(w,index)
        local resource=w.Brush.ResourceObject
        if not valid(resource) then return end
        local previous=index and brushes[index]
        if previous and valid(previous.resource) and previous.resource:GetAddress()==resource:GetAddress() then
            if previous.direct then return end
            if previous.slot then
                local current=resource:K2_GetTextureParameterValue(previous.slot)
                local cfg=valid(current) and matches(current:GetFullName())
                if cfg then
                    resource:SetTextureParameterValue(previous.slot,texture(w,cfg))
                    return true
                end
                return
            end
        end
        local path=resource:GetFullName()
        local cfg=matches(path)
        if cfg then
            w:SetBrushResourceObject(texture(w,cfg))
            return true
        end
        -- Some party slots mask the portrait with an instance owned by the image.
        if not path:match('^MaterialInstanceDynamic ') then
            if index then brushes[index]={resource=resource,direct=true} end
            return
        end
        if not path:find(w:GetFullName():gsub('^%S+ ','')..'.',1,true) then return end
        local slot
        resource.TextureParameterValues:ForEach(function(_,entry)
            local param=entry:get()
            local value=param.ParameterValue
            local target=valid(value) and matches(value:GetFullName())
            if target then
                cfg=target
                slot=param.ParameterInfo.Name:ToString()
            end
        end)
        if slot then
            local key=FName(slot)
            resource:SetTextureParameterValue(key,texture(w,cfg))
            if index then brushes[index]={resource=resource,slot=key} end
            return true
        end
    end
    local function label(w,old)
        old=old or w:GetText():ToString()
        if #old<5 or #old>2048 then return end
        -- Keep standalone item labels such as Mozzarina Meat intact.
        if old:match(' Me[aA]t$') or old:match(' Mutton$') or old:match(' Steak$') then return end
        local new=old:gsub('%f[%w_]([Vv][Aa][Nn][Ww][Yy][Rr][Mm] [Cc][Rr][Yy][Ss][Tt])%f[^%w_]',function(s) return labels[s:lower()] end)
        new=new:gsub('[%w_]+',function(word) return labels[word:lower()] end)
        if new~=old then
            w:SetText(FText(new))
            return true
        end
    end
    local reported,disabled={},{}
    -- World-space nameplates are recycled, and can have no owning player.
    local function updateName(w,field)
        if not valid(w) or not w:GetFullName():find('WidgetTree_',1,true) then return end
        local text=w[field]
        if valid(text) then return label(text) end
    end
    local function names(class,field)
        for _,w in ipairs(FindAllOf(class) or {}) do
            local ok,changed=pcall(updateName,w,field)
            if ok and changed and not reported[class] then
                reported[class]=true
                print('[GDuffyModels] Viewer identity applied to '..class..'\n')
            end
        end
    end
    local function menuWidget(w,update)
        if not valid(w) or not w:GetFullName():find('WidgetTree_',1,true) then return end
        if update==label or (w:IsVisible() and valid(w:GetOwningPlayer())) then
            return update(w)
        end
    end
    local classes={'Image','TextBlock','RichTextBlock'}
    local step,queue,cursor=0,nil,1
    local function menus()
        if not queue then
            step=step%#classes+1
            cursor=1
        end
        local class=classes[step]
        if disabled[class] then return end
        local update=class=='Image' and image or label
        local ok,err=pcall(function()
            queue=queue or FindAllOf(class) or {}
            local last=math.min(cursor+23,#queue)
            for i=cursor,last do
                local w=queue[i]
                local success,changed=pcall(menuWidget,w,update)
                if success and changed and not reported[class] then
                    reported[class]=true
                    print('[GDuffyModels] Viewer identity applied to '..class..'\n')
                end
            end
            cursor=last+1
            if cursor>#queue then queue=nil end
        end)
        if not ok then
            queue=nil
            disabled[class]=true
            print('[GDuffyModels] Skipping '..class..': '..tostring(err)..'\n')
        end
    end

    -- The party gauge recycles all five slots on every selection change.
    -- Check the current brushes even when the gauge itself hasn't changed.
    local slots={'','_L','_R','_L2','_R2'}
    local gauge,lastName
    local widgets={}
    local burst,slotIndex=0,0
    local function party()
        if not valid(gauge) or not valid(gauge:GetOwningPlayer()) then
            gauge=nil
            widgets={}
            brushes={}
            lastName=nil
            for _,candidate in ipairs(FindAllOf('WBP_Ingame_PalHPGauge_C') or {}) do
                if valid(candidate) and candidate:GetFullName():find('WidgetTree_',1,true)
                   and valid(candidate:GetOwningPlayer()) then
                    gauge=candidate
                    break
                end
            end
        end
        if not gauge then return end
        local changed,switched=false,false
        local name=gauge.Text_PalName
        if valid(name) then
            local text=name:GetText():ToString()
            if text~=lastName then
                switched=true
                burst=6
                changed=label(name,text)
                lastName=changed and name:GetText():ToString() or text
            end
        end
        for _=1,burst>0 and #slots or 1 do
            slotIndex=slotIndex%#slots+1
            local widget=widgets[slotIndex]
            if not valid(widget) then
                brushes[slotIndex]=nil
                local slot=gauge['WBP_PalCommonCharacterSlot'..slots[slotIndex]]
                local icon=valid(slot) and slot.WBP_PalCommonCharacterIcon
                widget=valid(icon) and icon.iconImage
                widgets[slotIndex]=widget
            end
            if valid(widget) and image(widget,slotIndex) then changed=true end
        end
        burst=math.max(0,burst-1)
        if changed and not reported.party then
            reported.party=true
            print('[GDuffyModels] Party display updated\n')
        end
        return switched
    end
    local function palpedia()
        local open=false
        for _,page in ipairs(FindAllOf('WBP_Paldex_C') or {}) do
            if valid(page) and page:IsVisible() and valid(page:GetOwningPlayer()) then
                open=true
                if valid(page.RichText_LongDesc) then label(page.RichText_LongDesc) end
            end
        end
        if not open then return false end
        for _,row in ipairs(FindAllOf('WBP_Paldex_List_C') or {}) do
            if valid(row) and row:IsVisible() and valid(row:GetOwningPlayer()) then
                if valid(row.Text_PalName) then label(row.Text_PalName) end
                if valid(row.Text_PalName_Center) then label(row.Text_PalName_Center) end
                local icon=row.WBP_PalCommonCharacterIcon
                if valid(icon) and valid(icon.iconImage) then image(icon.iconImage) end
            end
        end
        return true
    end
    local ticks,nextDex,dexOpen=0,1,false
    return function()
        ticks=ticks+1
        if ticks%6==1 then pcall(names,'WBP_EnemyGauge_C','Text_Name') end
        if ticks%12==2 then pcall(names,'WBP_PalGet_s_C','Text_PalName') end
        if ticks%12==5 then pcall(names,'WBP_IngameMenu_PalBox_PalDetail_C','Text_PalName') end
        if ticks%12==8 then pcall(names,'WBP_PalWorkerInfo_C','Text_PalName') end
        if ticks>=nextDex and not disabled.dex then
            local ok,err=pcall(palpedia)
            dexOpen=ok and err
            nextDex=ticks+(dexOpen and 4 or 9)
            if not ok then
                disabled.dex=true
                print('[GDuffyModels] Palpedia labels: '..tostring(err)..'\n')
            end
        end
        local switched=false
        if not disabled.party and (gauge or ticks%20==1) then
            local ok,err=pcall(party)
            if ok then
                switched=err
            else
                disabled.party=true
                print('[GDuffyModels] Party fallback: '..tostring(err)..'\n')
            end
        end
        if queue or ticks%16==0 then menus() end
        return switched,dexOpen
    end
end
