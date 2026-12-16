"""Guided local installation and Twitch authorization for PalChaos."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory, mkdtemp
from urllib.request import urlopen
import webbrowser
from zipfile import ZipFile

if __package__:
    from . import twitch_eventsub
else:
    import twitch_eventsub

SHARED_CLIENT_ID = "khbj9a98vbl62rgb0sxcrkm1u3qglt"
EVENTS = ("channel.cheer", "channel.subscribe", "channel.subscription.gift")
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


def install_game_mod(game):
    game = game or find_game()
    if game is None:
        raise ValueError("Palworld was not found. Run setup with --game-folder pointing at the Palworld folder.")
    binary = game / "Pal/Binaries/Win64"
    if not (binary / "Palworld-Win64-Shipping.exe").is_file():
        raise ValueError(f"Palworld executable not found under {binary}")
    loader = ensure_game_loader(binary)
    mods = loader / "Mods"
    mods.mkdir(exist_ok=True)
    updated = False
    for name in BUNDLED_MODS:
        if install_component(mods, name):
            updated = True
    if updated:
        print("PalChaos installed. Start or restart Palworld to load it.", flush=True)
    else:
        print("PalChaos is up to date.", flush=True)


BUNDLED_MODS = ("PalChaos", "Chilli", "DuffyBall")


def install_component(mods, name):
    source = Path(__file__).resolve().parents[1] / "mod" / name
    target = mods / name
    files = {path.relative_to(source): path.read_bytes() for path in source.rglob("*") if path.is_file()}
    if Path("Scripts/main.lua") not in files or Path("enabled.txt") not in files:
        raise ValueError("Incomplete PalChaos bundle. Download the launcher again.")
    if name != "PalChaos":
        folder = (target / "Scripts").resolve().as_posix() + "/"
        literal = json.dumps(folder, ensure_ascii=False)
        files[Path(f"Scripts/{name}_path.lua")] = f"return {literal}\n".encode()
    if all((target / path).is_file() and (target / path).read_bytes() == data
           for path, data in files.items()):
        return False

    # Stage on the same volume and retain local data such as per-save caches.
    with TemporaryDirectory(dir=mods.parent) as temp:
        stage = Path(temp) / name
        if target.exists():
            shutil.copytree(target, stage)
        for path, data in files.items():
            (stage / path).parent.mkdir(parents=True, exist_ok=True)
            (stage / path).write_bytes(data)
        if not target.exists():
            stage.rename(target)
            return True
        backup = Path(mkdtemp(prefix="PalChaos-backup-", dir=mods.parent)) / name
        target.rename(backup)
        try:
            stage.rename(target)
        except OSError:
            backup.rename(target)
            raise
    return True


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
