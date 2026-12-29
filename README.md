# PalChaos

The optional [GDuffy v11 mod](mod/DuffyBall/) replaces Lamball with GDuffy and gives Lucky Lamballs a rainbow wig and clown nose.

PalChaos connects Twitch events to effects in a solo Palworld world. The Windows V1 pilot grants an exploration kit for one custom Twitch Channel Points reward. The Bits, subscription, and gifted subscription presets are available for mock testing.

Download PalChaos.exe from the repository's [Releases](../../releases) page and follow the [streamer setup guide](docs/START-HERE.txt). See [redemption effects](docs/redemption-effects.md) for the trigger list and Mystery odds. See the [compatibility notes](docs/compatibility.md) and [manual testing guide](docs/manual-test.md) for development and troubleshooting.

Run `py -3.14 -m pytest -q` after installing pytest and lupa into a test environment. Python 3.12 is the intended companion target; only 3.14 was found and tested locally. The CLI itself uses the standard library.

## Guided broadcaster setup

Use the Windows Steam build and a compatible UE4SS install. Run these commands in PowerShell from the PalChaos folder.

~~~powershell
py -3.14 -m pip install -r app/requirements-twitch.txt
py -3.14 -m app.companion setup
~~~

Setup finds Palworld in your Steam libraries and installs PalChaos if needed. If Steam discovery fails, pass `--game-folder "D:\SteamLibrary\steamapps\common\Palworld"`. Follow the browser prompt and authorize PalChaos with the Twitch account that owns your channel. PalChaos checks subscriptions for Cheers, direct subs, and gift bundles. Each broadcaster can use the shared PalChaos application with their own account.

Start or restart Palworld, then load a solo test world with multiplayer off. Once the mod reports that the world is ready, setup sends a local mock event and reports the inventory change. The kit grants 20 Baked Berries, 5 Recovery Meds, and 10 Pal Spheres. Leave room for all three items. The test is free and requires no Twitch activity.

~~~powershell
py -3.14 -m app.companion setup --test-only
py -3.14 -m app.companion setup --reconnect
py -3.14 -m app.companion run --connected
~~~

Use `--test-only` to rerun the free test offline with the mod already installed. Add `--spawn` to test a hostile Pal instead. Use `--reconnect` to renew consent or switch accounts. Setup and the free test need sole use of the game bridge, so stop any running companion before starting them. `run --connected` uses the saved Twitch channel. The starter preset remains mock-only while its paid-event validation is pending.

### Streamer pilot with a Channel Points reward

Have the streamer create one custom test reward in Twitch and authorize their own account. Load a disposable solo world. Setup checks the four event subscriptions and prints the channel's custom reward IDs. For a channel previously connected by PalChaos, add `--reconnect` to grant the Channel Points read scope.

~~~powershell
py -3.14 -m app.companion setup --pilot
$rewardId = '<ID printed next to the custom test reward>'
py -3.14 -m app.companion setup --test-only --pilot-reward-id $rewardId
py -3.14 -m app.companion run --connected --pilot-reward-id $rewardId
~~~

The offline test uses the same reward rule as the live pilot and grants one exploration kit. In live pilot mode, wait for `Twitch EventSub connected.` and have the streamer redeem their test reward once. The worker prints the event and job IDs. In a separate terminal, run `py -3.14 -m app.companion status` and match that job to a succeeded result. Verify the kit quantities in Palworld. Only the specified reward dispatches an effect during the pilot. Twitch sends an EventSub notification when broadcasters redeem their own custom reward. [Twitch EventSub reference](https://dev.twitch.tv/docs/eventsub/reference/channel-points#channel-points-custom-reward-redemption-add)

## Phase 2 local companion

With PalChaos Test loaded in solo mode and the current mod running, use one bridge producer at a time. The companion uses SQLite in the local PalChaos data directory. Run these commands from the workspace root.

~~~powershell
py -3.14 app/companion.py rule app/examples/bits-rule.json
py -3.14 app/companion.py run --simulate app/examples/bits-event.json
py -3.14 app/companion.py status
~~~

The example matches a simulated Bits event at 100 Bits or more and queues one Rushoar, Foxparks, or Direhowl matching the player level (minimum 5). Each new simulation needs a unique event ID. Reusing an ID exercises persistent deduplication. Use the `set` subcommand to change queue capacity, TTL, rate limits, and spawn budget. Use `run` to start dispatch and Ctrl+C to stop it. On restart, the worker expires overdue queued jobs, cancels the remaining queued jobs, and records unresolved dispatched jobs as unknown. It reconciles matching results and retains unrelated result files for inspection. A command already published to the mailbox can finish in its original world. The companion never publishes it again, and the game rejects it if the game or world session has changed.

## Phase 3 Twitch EventSub

The mock uses an EventSub notification envelope, normalizes it into a test event, and sends it through the same rules and queue as the live adapter. With PalChaos Test ready in solo mode, use a fresh fixture message ID for each new test.

~~~powershell
py -3.14 -m app.companion rule app/examples/bits-rule.json
py -3.14 -m app.companion run --mock-twitch app/examples/twitch-cheer.json
~~~

For a live connection, register a public Twitch application and authorize its Client ID as the broadcaster. The companion stores the refresh token in the OS credential store through keyring. Live connections default to `channel.cheer` with `bits:read`. To enable more subscriptions, repeat `--twitch-event` with the same complete list for both commands. Gift bundles use the total once, and individual gifted subscription notifications are ignored.

~~~powershell
py -3.14 -m pip install -r app/requirements-twitch.txt
py -3.14 -m app.companion twitch-auth YOUR_CLIENT_ID
py -3.14 -m app.companion run --twitch-client-id YOUR_CLIENT_ID
~~~

A fresh WebSocket connection resubscribes after an unexpected disconnect. Notifications missed during the gap may be lost. Twitch-requested reconnects migrate the current subscriptions. Live authorization and EventSub registration passed. Duffy reported that a live Channel Points redemption triggered the configured in-game effect on his machine. [Twitch OAuth](https://dev.twitch.tv/docs/authentication/getting-tokens-oauth/) · [EventSub WebSocket lifecycle](https://dev.twitch.tv/docs/eventsub/handling-websocket-events/) · [Subscription types and scopes](https://dev.twitch.tv/docs/eventsub/reference/channel)

## Starter preset development

Install the starter rules into a separate test database. Re-running the installer keeps edits to existing preset rules. For a Bits fixture, edit a copy of the EventSub example and use a new message ID for each attempt. Use the updated PalChaos Lua scripts and a ready solo test world when testing game effects.

~~~powershell
py -3.14 -m app.companion --db "$env:TEMP/palchaos-starter.db" install-starter
py -3.14 -m app.companion --db "$env:TEMP/palchaos-starter.db" run --mock-twitch app/examples/twitch-cheer.json
~~~

The preset resolves Bits bands, direct subscription tiers, gift counts, and both Mystery pools. Standard hostile encounters pick from Rushoar, Foxparks, and Direhowl. Groups start at a random species and rotate through the list. Pals match the player's level with a minimum of level 5. Tier 1, Tier 2, and Tier 3 request 2, 5, and 10 Pals respectively. The default spawn budget is 10 Pals per 60 seconds. The bridge checks each Pal for a confirmed hit. A partially confirmed encounter is recorded as unknown and is never reissued. Every requested Pal reserves a slot in the spawn budget, including when the result is unknown.

Gift difficulty uses the number of subscriptions in one gift notification. Each bundle triggers one encounter. The base level is the greater of 5 and the current player level.

| Gifted subs | Hostile Pal | Spawn level |
| --- | --- | --- |
| 1 | Rushoar, Foxparks, or Direhowl | Base level |
| 2�4 | Arsox | Base + 5 |
| 5+ | Grizzbolt | Base + 10 |

Bonus levels stop at 75. A player already above 75 gets a matching-level encounter.

The starter preset currently accepts mock events only. A 25-Bit mock lowers maximum stamina by 25% for 30 seconds. A 250-Bit mock lowers it by 50% for 120 seconds. The companion waits for restoration before dispatching the next job, and queued jobs still expire on schedule. Both Mystery pools can award one normal stat point with equal odds among Health, Stamina, Attack, Work Speed, and Weight. The award does not spend a level-up point or impose a PalChaos lifetime cap. Defense has no verified normal player point key on this build. Good Mystery can award a permanent weapon with matching starter ammunition. It chooses the highest technology tier on the weapon list up to three levels ahead of the player and uses the best available earlier tier when no upcoming unlock fits. The exploration kit grants 20 Baked Berries, 5 Recovery Meds, and 10 Pal Spheres. The bridge checks space for the full kit before granting it and verifies each item by its inventory count. The local game tests confirmed a native hit from each individual Pal for the mocked 1-, 2-, and 4-Pal subscriptions. See the progress log for the difficulty settings and partial trials.
