"""PalChaos for Twitch and Palworld."""

import argparse
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import uuid

from app import companion, setup, twitch_eventsub


def choose_reward(rewards):
    if not rewards:
        print("Create a custom Channel Points reward in your Twitch Creator Dashboard, then reopen PalChaos.")
        return None
    for index, reward in enumerate(rewards, 1):
        print(f"{index}. {reward['title']}")
    while True:
        answer = input("Choose a reward by number, or press Enter to exit: ").strip()
        if not answer:
            return None
        if answer.isascii() and answer.isdecimal() and len(answer) <= len(str(len(rewards))):
            index = int(answer)
            if 1 <= index <= len(rewards):
                return str(uuid.UUID(rewards[index - 1]["id"]))
        print("Choose a number from the list.")


def launch(db, directory, game_folder=None):
    game = game_folder or setup.find_game()
    if game is None:
        folder = input("Enter your Palworld installation folder: ").strip().strip('"')
        if not folder:
            return 0
        game = Path(folder)
    setup.install_game_mod(game)
    print("Load a solo Palworld save with multiplayer off.")
    while True:
        print("\nL. Start live Bits, subs and gifts (15-19 gifts defeat you, 20+ release a party Pal into the wild)"
              "\nP. Start a Channel Points reward"
              "\nR. Switch Twitch accounts or renew Channel Points access"
              "\nEnter. Exit")
        choice = input("Choose an option: ").strip().upper()
        if not choice:
            return 0
        if choice in {"L", "4"}:
            setup.connect_twitch(db, setup.SHARED_CLIENT_ID)
            session = setup.connected_client(db)
            print("Live effects active. Normal death penalties apply. Released Pals may be lost permanently.")
            print("Keep this window open while streaming. Press Ctrl+C to stop.")
            return companion.run(db, directory, twitch=session, live_starter=True)
        if choice in {"P", "R", "1", "3"}:
            setup.connect_twitch(db, setup.SHARED_CLIENT_ID, choice in {"R", "3"},
                                pilot=True, show_rewards=False)
            session = setup.connected_client(db, pilot=True)
            session.oauth.ensure_valid()
            reward = choose_reward(session.oauth.custom_rewards())
            if reward:
                print("Keep this window open while streaming. Press Ctrl+C to stop.")
                return companion.run(db, directory, twitch=session, pilot_reward=reward)
        else:
            print("Choose an option from the menu.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify bundled components offline")
    parser.add_argument("--game-folder", type=Path, help="Use a specific Palworld installation")
    args = parser.parse_args()
    if args.check:
        twitch_eventsub.live_client(setup.SHARED_CLIENT_ID, (*setup.EVENTS, setup.REWARD_EVENT))
        if twitch_eventsub.credential_store().get_keyring().priority <= 0:
            parser.exit(1, "Windows Credential Manager backend is unavailable.\n")
        try:
            setup.bundled_components()
        except ValueError as error:
            parser.exit(1, f"{error}\n")
        print("PalChaos bundle check passed.")
        return 0

    base = Path(os.environ["LOCALAPPDATA"]) / "PalChaos"
    directory = base / "bridge"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with closing(companion.connect(base / "companion.db")) as db:
            return launch(db, directory, args.game_folder)
    except (KeyboardInterrupt, EOFError):
        print("\nPalChaos stopped.")
        return 0
    except (OSError, ValueError, sqlite3.Error, RuntimeError) as error:
        print(f"PalChaos error: {error}")
        try:
            input("Press Enter to close.")
        except (KeyboardInterrupt, EOFError):
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
