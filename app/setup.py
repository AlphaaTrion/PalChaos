"""Guided local installation and Twitch authorization for PalChaos."""

import hashlib
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
import webbrowser
from zipfile import ZipFile

if __package__:
    from . import twitch_eventsub
else:
    import twitch_eventsub

SHARED_CLIENT_ID = "khbj9a98vbl62rgb0sxcrkm1u3qglt"
EVENTS = ("channel.cheer", "channel.subscribe", "channel.subscription.message", "channel.subscription.gift")
REWARD_EVENT = "channel.channel_points_custom_reward_redemption.add"
LOADER_URL = ("https://github.com/Okaetsu/RE-UE4SS/releases/download/"
              "palworld-4.0.0/UE4SS-Palworld.zip")
LOADER_SHA256 = "442b24c696413a4309c8ab3320f3e4b783144ab326e241e021c790b94d4ce53d"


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


def ensure_game_loader(binary):
    loader = binary / "ue4ss"
    proxy = binary / "dwmapi.dll"
    if (loader / "UE4SS.dll").is_file() and proxy.is_file():
        print("Found an existing UE4SS loader.", flush=True)
        return loader
    if any((binary / name).exists() for name in
           ("ue4ss", "dwmapi.dll", "UE4SS.dll", "xinput1_3.dll", "version.dll",
            "dxgi.dll", "winmm.dll")):
        raise ValueError("Found existing or partial loader files. Restore a working Palworld UE4SS "
                         "installation or back up and remove the conflicting loader before retrying.")

    print("Downloading Palworld UE4SS 4.0.0 from its GitHub release.", flush=True)
    with TemporaryDirectory(prefix="palchaos-loader-", dir=binary) as temp:
        staging = Path(temp)
        archive = staging / "loader.zip"
        with urlopen(LOADER_URL, timeout=30) as response, archive.open("wb") as output:
            shutil.copyfileobj(response, output)
        with archive.open("rb") as downloaded:
            if hashlib.file_digest(downloaded, "sha256").hexdigest() != LOADER_SHA256:
                raise ValueError("The UE4SS download failed its checksum. Retry installation.")
        with ZipFile(archive) as bundle:
            bundle.extractall(staging)
        (staging / "ue4ss").rename(loader)
        try:
            (staging / proxy.name).rename(proxy)
        except OSError:
            loader.rename(staging / "ue4ss")
            raise
    print("Installed Palworld UE4SS 4.0.0. Start or restart Palworld to load it.", flush=True)
    return loader


def bundled_components():
    root = Path(__file__).resolve().parents[1] / "mod"
    components = [root / "PalChaos"]
    if getattr(sys, "frozen", False) and root.is_dir():
        components.extend(sorted(path for path in root.iterdir()
                                 if path.is_dir() and path.name != "PalChaos"))
    for source in components:
        if not all((source / path).is_file() for path in ("enabled.txt", "Scripts/main.lua")):
            raise ValueError("The PalChaos download is incomplete. Download it again.")
    return components


def install_game_mod(game):
    game = game or find_game()
    if game is None:
        raise ValueError("Palworld was not found. Run setup with --game-folder pointing at the Palworld folder.")
    binary = game / "Pal/Binaries/Win64"
    if not (binary / "Palworld-Win64-Shipping.exe").is_file():
        raise ValueError(f"Palworld executable not found under {binary}")
    components = bundled_components()
    mods = ensure_game_loader(binary) / "Mods"
    for source in components:
        target = mods / source.name
        if source.name == "PalChaos" and target.exists():
            if not (target / "Scripts/main.lua").is_file():
                raise ValueError("PalChaos installation is incomplete. Close Palworld and reinstall PalChaos.")
        for file in source.rglob("*"):
            if file.is_file() and file.name != "enabled.txt":
                destination = target / file.relative_to(source)
                if not destination.is_file() or destination.read_bytes() != file.read_bytes():
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(file, destination)
        if source.name == "PalChaos":
            for retired in ("probe.lua", "lucky_once.lua"):
                (target / "Scripts" / retired).unlink(missing_ok=True)
        (target / "enabled.txt").touch(exist_ok=True)
    print("PalChaos is ready. Start or restart Palworld to load it.", flush=True)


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
            raise twitch_eventsub.TwitchError(f"{error} Choose R in the launcher to renew access or switch channels.") from error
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
            print("No custom rewards found. Create a custom reward on Twitch and reconnect.", flush=True)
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
