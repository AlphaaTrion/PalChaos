# Compatibility investigation

2026-12-03: Steam app 1623730, installed build 25246127, depot manifest 3164835476547629219; game version 1.0.5 per [Steam release notes](https://steamdb.info/patchnotes/25246127/). Executable is `E:\SteamLibrary\steamapps\common\Palworld\Pal\Binaries\Win64\Palworld-Win64-Shipping.exe`. Local UE4SS log identifies v3.0.1 Beta #0, SHA c838a8ac, active mod directory `Pal\Binaries\Win64\ue4ss\Mods`, and existing Lua mod loading. The log is evidence that loader initialized, not that this mod or gameplay APIs work. [A third-party project identifies the SHA as Palworld-specific](https://github.com/UE4SS-RE/RE-UE4SS/issues/1372); its compatibility with this specific mod and build is **unverified**. Do not install a second loader.

The [Palworld setup guide](https://pwmodding.wiki/docs/users/ue4ss/downloading) recommends the Palworld-specific fork. [UE4SS documents LoopAsync](https://docs.ue4ss.com/lua-api/global-functions/loopasync.html) and [ExecuteInGameThread(callback)](https://docs.ue4ss.com/lua-api/global-functions/executeingamethread.html); actual availability and callback execution in this installed runtime still require live testing. The newer delayed-action API is not assumed to exist on this older build. Lua standard io and rename work in the local simulated Lua runtime, not yet confirmed inside UE4SS.

No local current reflection dump or game process was available. Local player controller, pawn, lifecycle, solo-state detection, health and spawning signatures, ground placement, collision and hostility remain unverified. No assets are enabled. Do not assume a controller alone proves solo mode.

[PalAdmin](https://github.com/AC-Storm-YT/PalAdmin) search-indexed README describes a file bridge, local controller and MIT license, but current Git access returned repository not found and actual source could not be inspected; indexed text may be stale. No code copied. [Client Cheat Commands](https://www.nexusmods.com/palworld/mods/3180) describes single-player chat item and spawn commands, but callable internals and current-build compatibility were not verified. Nexus page restricts modification and redistribution; no code copied. Examples are not treated as verified identifiers.

`json.lua` is rxi/json.lua under its included MIT license, fetched from https://github.com/rxi/json.lua .

## Live diagnostic results

In-game title screen confirms v1.0.5.102999. With installed c838a8ac, `require` resolved mod-local Lua modules, `LoopAsync(500, callback)` executed, `ExecuteInGameThread(callback)` completed a ping, and Lua file read/write and same-volume mailbox rename exchanged JSON with Python. Tested in main menu and a new solo world. Replay of a ping ID in one session was rejected. These observations do not verify API signatures, world readiness, effects or cross-crash behavior. UE4SS shared `UEHelpers.lua` contains controller and pawn lookup examples, but they have not yet been verified on this build and its controller selection alone does not prove a solo world.

## Inventory and hostile spawn candidates on 1.0.5.102999

The local object dump lists `PalItemUtility:CountLocalPlayerInventoryItemNum64(UObject WorldContextObject, FName StaticItemId) -> int64`. With the solo pawn as context and `Wood` as the item ID, UE4SS returned a Lua number. `PalCheatManager:GetItem(FName StaticItemId, int32 Count)` left the observed Wood count at 0 immediately and after two seconds, with the manager valid at baseline.

The dump resolves `PalPlayerState:GetInventoryData() -> PalPlayerInventoryData` and `PalPlayerInventoryData:AddItem_ServerInternal(FName StaticItemId, int32 Count, bool IsAssignPassive, float LogDelay, bool bNotifyLog)` with an enum return. The experiment checks controller authority and inventory validity before insertion and uses the inventory count delta to verify success.

The dump lists `PalCheatManager:SpawnMonster(FName CharacterID, int32 Level)`, `SpawnMonsterForPlayer(FName CharacterID, int32 Num, int32 Level)`, and `PalAIController:AddTargetPlayer_ForEnemy(AActor PlayerOrPal)`. It also contains loaded `BP_SheepBall_C` instances. These are leads for a live spawn experiment. Spawn placement, ownership, and attack behavior still require in-game verification. [LiveEditor source](https://github.com/fol2/palworld-server-toolkit/blob/main/mods/LiveEditor/Scripts/main.lua)

Live result: in solo PalChaos Test on this build, obtaining the authoritative inventory through controller PlayerState worked. `AddItem_ServerInternal(Wood, 1, false, 0, true)` returned Lua number 0, count increased from 0 to 1 immediately and remained 1 after two seconds, and the HUD displayed Wood x1.

Live spawn attempt: `SpawnMonsterForPlayer(SheepBall, 1, 2)` returned but the same-world, same-tick actor scan found no new Lamball. A later HUD snapshot showed none in front of the player. That experiment leaves the spawn outcome unknown. `PalCharacterManager:SpawnNewCharacter` reflects `PalIndividualCharacterSaveParameter`, `NetworkActorSpawnParameters`, and a spawn callback, and returns `PalIndividualCharacterHandle`. Construction of those parameters and use of the returned handle still need verification.

### Spawn and attack diagnostics

The reflected Lamball class was initially absent in the starting area. Loading its generated-class path on the game thread succeeded in the subsequent trial. UE4SS registered the exact-class construction observer and native `PalHate:AttackSuccessEvent(PalDamageResult DamageResult)` hook. The dump exposes `Attacker`, `Defender`, and `ActualDamage` on that struct. Hook registration confirms availability, while live invocation and data readback require an actual matching hit. [UE4SS LoadAsset](https://docs.ue4ss.com/lua-api/global-functions/loadasset.html) · [UE4SS NotifyOnNewObject](https://docs.ue4ss.com/lua-api/global-functions/notifyonnewobject.html)

The object dump resolves `PalIndividualCharacterHandle:TryGetIndividualActor() -> PalCharacter`. A verified character-manager implementation could use that return path for direct attribution. The current construction-window check is temporal correlation and can coincide with normal spawning. The character manager's save and spawn struct marshalling and delegate remain unverified on this loader.

### Character-manager Lua call limit

On c838a8ac, the Lua call frame holds 0x200 bytes. `SpawnNewCharacter` uses offsets 0x0 for `PalIndividualCharacterSaveParameter`, 0x370 for `NetworkActorSpawnParameters`, 0x3E8 for its delegate and 0x3F8 for its handle return. A live test terminated the game inside UE4SS before returning a handle. A compatible loader with a sufficiently sized Lua call frame or a separately verified native adapter is required to test these game-side arguments. [Pinned UE4SS call-frame definition](https://github.com/Okaetsu/RE-UE4SS/blob/c838a8ac/UE4SS/include/LuaType/LuaUFunction.hpp) · [Pinned marshalling code](https://github.com/Okaetsu/RE-UE4SS/blob/c838a8ac/UE4SS/src/LuaType/LuaUObject.cpp)

### UE4SS 4.0.0 trial

The approved upgrade to Palworld UE4SS 4.0.0 (30afe5ff) loaded the existing mod and returned an individual handle from `SpawnNewCharacter` in PalChaos Test. Palworld then raised an access violation before the actor was observed. The call-frame limitation is resolved on this build. The original trial supplied a minimal character-save table. The follow-up uses the reflected `SetupSaveParameter(FName CharacterID, int32 Level, FGuid OwnerPlayerUId, out PalIndividualCharacterSaveParameter) -> bool` to prepare game data. [Palworld UE4SS 4.0.0 release](https://github.com/Okaetsu/RE-UE4SS/releases/tag/palworld-4.0.0)

### Verified character-manager path on 4.0.0

Use the native output of `PalUtility:GetInitializedCharacterSaveParemter` while its post-hook is active. UE4SS copies matching native struct userdata directly. The earlier database helper produced rank zero, which crashed partner-skill initialization as it indexed a cooldown array with `Rank - 1`. The utility initializer supplied rank 1 and one equipped move.

`CreateIndividual(SaveParameter, Delegate)` returned a handle. On a later game-thread poll, `SpawnCharacterByHandle(Handle, NetworkActorSpawnParameters, Delegate)` placed the same individual with `BP_MonsterAIController_Wild_C`. Both delegates were nil. After `TryGetIndividualActor()` resolved the live Lamball, the controller accepted `AddTargetPlayer_ForEnemy(Player)` and `ForceBattleStartToTarget(Player)`. The native `PalCharacterParameterComponent:OnDamage` hook matched the resolved Lamball and local player and recorded 48 actual damage in PalChaos Test.
