"""Guided local installation and Twitch authorization for PalChaos."""

import os
from pathlib import Path
import re
import shutil
import webbrowser

if __package__:
    from . import twitch_eventsub
else:
    import twitch_eventsub

SHARED_CLIENT_ID = "khbj9a98vbl62rgb0sxcrkm1u3qglt"
EVENTS = ("channel.cheer", "channel.subscribe", "channel.subscription.gift")
REWARD_EVENT = "channel.channel_points_custom_reward_redemption.add"


def find_game():
    """Discover Steam's default library and configured secondary libraries on Windows."""
    if os.name != "nt":
        return None
    import winreg

    steam = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Steam"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        pass
    libraries = [steam]
    try:
        definitions = (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8-sig")
        libraries.extend(Path(path.replace("\\\\", "\\")) for path in re.findall(r'"path"\s*"([^"]+)"', definitions))
    except FileNotFoundError:
        pass
    for library in libraries:
        candidate = library / "steamapps" / "common" / "Palworld"
        if (candidate / "Pal/Binaries/Win64/Palworld-Win64-Shipping.exe").is_file():
            return candidate
    return None


def install_game_mod(game):
    game = game or find_game()
    if game is None:
        raise ValueError("Palworld was not found. Run setup with --game-folder pointing at the Palworld folder.")
    binary = game / "Pal/Binaries/Win64"
    if not (binary / "Palworld-Win64-Shipping.exe").is_file():
        raise ValueError(f"Palworld executable not found under {binary}")
    loader = binary / "ue4ss"
    if not (loader / "UE4SS.dll").is_file():
        raise ValueError("PalChaos needs a compatible UE4SS loader. See docs/compatibility.md, then run setup again.")
    mod = loader / "Mods/PalChaos"
    if not mod.exists():
        source = Path(__file__).resolve().parents[1] / "mod/PalChaos"
        shutil.copytree(source, mod)
        print(f"Installed PalChaos in {mod}. Start or restart Palworld to load it.", flush=True)
    elif not (mod / "Scripts/main.lua").is_file():
        raise ValueError(f"PalChaos installation is incomplete at {mod}. See docs/manual-test.md.")
    else:
        print(f"Found existing PalChaos at {mod}.", flush=True)


def connect_twitch(db, client_id, reconnect=False, *, pilot=False, show_rewards=True):
    kinds = (*EVENTS, REWARD_EVENT) if pilot else EVENTS
    session = twitch_eventsub.live_client(client_id, kinds)
    oauth = session.oauth
    saved = db.execute("SELECT client_id, broadcaster FROM twitch_connection WHERE id=1").fetchone()
    if saved and not reconnect and saved["client_id"] == client_id:
        oauth.broadcaster = saved["broadcaster"]
        try:
            oauth.ensure_valid()
        except twitch_eventsub.TwitchError as error:
            raise twitch_eventsub.TwitchError(f"{error} Run setup --reconnect to renew authorization or switch channels.") from error
    else:
        print("Use the Twitch account for the channel you want PalChaos to read.", flush=True)
        oauth.authorize(show=lambda message: print(message, flush=True), open_browser=webbrowser.open)
        with db:
            db.execute("INSERT OR REPLACE INTO twitch_connection VALUES (1, ?, ?)",
                       (client_id, oauth.broadcaster))
    channel = oauth.login or f"channel ID {oauth.broadcaster}"
    print(f"Authorized {channel}. Checking {len(kinds)} EventSub subscriptions.", flush=True)
    try:
        session.socket = session.open(twitch_eventsub.ENDPOINT, subscribe=True)
    except session.connection_errors as error:
        raise twitch_eventsub.TwitchError("Could not reach Twitch EventSub. Retry setup after checking your connection.") from error
    finally:
        session.close()
    print(f"Twitch accepted all {len(kinds)} EventSub subscriptions.", flush=True)
    if pilot and show_rewards:
        rewards = oauth.custom_rewards()
        if not rewards:
            print("No custom rewards found. Create a test reward on Twitch and rerun setup --pilot.", flush=True)
        for reward in rewards:
            print(f"Reward {reward['id']}  {reward['title']!r}", flush=True)
    return oauth.broadcaster


def connected_client(db, *, pilot=False):
    saved = db.execute("SELECT client_id, broadcaster FROM twitch_connection WHERE id=1").fetchone()
    if not saved:
        raise ValueError("No connected Twitch channel. Run setup first.")
    kinds = (*EVENTS, REWARD_EVENT) if pilot else EVENTS
    session = twitch_eventsub.live_client(saved["client_id"], kinds)
    session.oauth.broadcaster = saved["broadcaster"]
    return session
