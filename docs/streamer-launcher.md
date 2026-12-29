# PalChaos launcher

Download [PalChaos.zip](https://github.com/AlphaaTrion/PalChaos/releases/latest/download/PalChaos.zip) and extract it. Close Palworld, open PalChaos.exe, then load a solo world with multiplayer off. Back up your save first. Defeat carries normal penalties and a released Pal can be lost permanently.

Choose **L** for Bits, subscriptions and gift bundles or **P** for one custom Channel Points reward. Use **R** to switch accounts or renew authorization. Keep the launcher open while streaming.

See the [setup guide](START-HERE.txt) and [event list](redemption-effects.md).

## Building from source on Windows

```powershell
py -3.14 -m pip install -r app/requirements-twitch.txt PyInstaller==6.22.3 pytest lupa
py -3.14 -m pytest -q tests
py -3.14 -m PyInstaller --noconfirm PalChaos.spec
.\dist\PalChaos.exe --check
```
