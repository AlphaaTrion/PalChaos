# PalChaos streamer pilot

1. Close Palworld and double-click `PalChaos.exe`. On a clean Windows Steam installation, the launcher downloads and verifies Palworld UE4SS 4.0.0, then installs the bundled mod. Existing loader files are preserved. See the [compatibility notes](compatibility.md).
2. Start Palworld after installation and load a solo world with multiplayer off.
3. Select **Run a free in-game test**. Check your inventory for 20 Baked Berries, 5 Recovery Meds, and 10 Pal Spheres.
4. Create a custom reward in your Twitch Creator Dashboard. Select **Connect Twitch and start the Channel Points pilot**. Your browser opens with the Twitch code prefilled when Twitch supplies a matching activation link. Sign in as the broadcaster and approve PalChaos. If the browser cannot open the link, the launcher shows manual instructions.
5. Choose your reward from the numbered list. Leave the launcher open. After it reports that Twitch EventSub is connected, redeem the selected reward and check your in-game inventory for another kit. Use **Connect a different Twitch account or renew authorization** if you need to switch accounts or renew consent.

The live pilot grants an exploration kit for the selected reward. Twitch requires Affiliate or Partner status for custom Channel Points rewards. The free in-game test works without Twitch authorization. The paid starter rules remain available for mock testing. [Twitch custom reward API](https://dev.twitch.tv/docs/api/reference/channel-points#get-custom-reward)

## Build and verification

From the project root on Windows, run these commands.

```powershell
py -3.14 -m pip install -r app/requirements-twitch.txt PyInstaller==6.22.3
py -3.14 -m PyInstaller --noconfirm --onefile --name PalChaos --paths . --add-data 'mod/PalChaos:mod/PalChaos' --collect-all keyring --hidden-import win32ctypes.pywin32.win32cred app/launcher.py
.\dist\PalChaos.exe --check
py -3.14 -m pytest -q
```

The offline bundle check loads the packaged Twitch WebSocket client and credential backend and checks that the Lua mod is present.

On December 6, 2026, the Windows launcher saved a live broadcaster authorization, and a follow-up check confirmed Twitch accepted all four EventSub subscriptions. Twitch returned HTTP 403 from Get Custom Reward for that channel.

On December 14, 2026, Duffy reported that he redeemed a real Channel Points reward on his own machine and received the configured effect in Palworld. His report confirms the live redemption path. Exact before-and-after inventory counts were not included.
