# PalChaos

PalChaos connects Twitch events to effects in a solo Palworld world. The Windows launcher grants an exploration kit for one custom Twitch Channel Points reward. Launcher option L enables live Bits, new subscriptions, resub notices, and gift bundles in a separate session.

[Download PalChaos.zip](https://github.com/AlphaaTrion/PalChaos/releases/latest/download/PalChaos.zip) and extract both files. Back up your save before going live. Gifts can cause instant defeat or permanently release a party Pal.

Follow the [streamer setup guide](docs/START-HERE.txt) and review the [redemption effects](docs/redemption-effects.md).

## Development

See the [build instructions](docs/streamer-launcher.md). The remaining commands are for source checkouts.

## Guided broadcaster setup

Use the Windows Steam build and a compatible UE4SS install. Run these commands in PowerShell from the PalChaos folder.

~~~powershell
py -3.14 -m pip install -r app/requirements-twitch.txt
py -3.14 -m app.companion setup
~~~

Setup finds Palworld in your Steam libraries and installs PalChaos if needed. If Steam discovery fails, pass `--game-folder "D:\SteamLibrary\steamapps\common\Palworld"`. Follow the browser prompt and authorize PalChaos with the Twitch account that owns your channel. PalChaos checks subscriptions for Cheers, direct subs, resub notices, and gift bundles. Each broadcaster can use the shared PalChaos application with their own account.

Start or restart Palworld, then load a solo test world with multiplayer off. Once the mod reports that the world is ready, setup sends a local mock event and reports the inventory change. The kit grants 20 Baked Berries, 5 Recovery Meds, and 10 Pal Spheres. Leave room for all three items. The test is free and requires no Twitch activity.

~~~powershell
py -3.14 -m app.companion setup --test-only
py -3.14 -m app.companion setup --reconnect
py -3.14 -m app.companion run --connected
~~~

Use `--test-only` to rerun the free test offline with the mod already installed. Add `--spawn` to test a hostile Pal instead. Use `--reconnect` to renew consent or switch accounts. Setup and the free test need sole use of the game bridge, so stop any running companion before starting them. `run --connected` uses the saved Twitch channel. Live starter effects require launcher option L.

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

The example matches a simulated Bits event at 100 Bits or more and queues one Rushoar, Foxparks, or Direhowl matching the player level (minimum 5). Each new simulation needs a unique event ID. Reusing an ID exercises persistent deduplication. The first eligible effect can start immediately. Separate events queue in arrival order with a default minimum of 30 seconds between starts (`global_gap`). An active job or the spawn budget can delay dispatch. Up to 50 jobs including the active one can be pending. Waiting jobs renew their expiry while the same world is ready. Existing databases using the old 3-second default migrate once. Use the `set` subcommand to change queue capacity, TTL, rate limits, and spawn budget. Use `run` to start dispatch and Ctrl+C to stop it. On restart, the worker expires overdue queued jobs, cancels the remaining queued jobs, and records unresolved dispatched jobs as unknown. It reconciles matching results and retains unrelated result files for inspection. A command already published to the mailbox can finish in its original world. The companion never publishes it again, and the game rejects it if the game or world session has changed.

## Phase 3 Twitch EventSub

The mock uses an EventSub notification envelope, normalizes it into a test event, and sends it through the same rules and queue as the live adapter. With PalChaos Test ready in solo mode, use a fresh fixture message ID for each new test.

~~~powershell
py -3.14 -m app.companion rule app/examples/bits-rule.json
py -3.14 -m app.companion run --mock-twitch app/examples/twitch-cheer.json
~~~

For a live connection, register a public Twitch application and authorize its Client ID as the broadcaster. The companion stores the refresh token in the OS credential store through keyring. Live connections default to `channel.cheer` with `bits:read`. To enable more subscriptions, repeat `--twitch-event` with the same complete list for both commands. Shared resubs use the direct sub tier rules. Include `channel.subscription.message` for manual connections. Silent renewals produce no notification. Gift bundles use the total once, and individual gifted subscription notifications are ignored.

~~~powershell
py -3.14 -m pip install -r app/requirements-twitch.txt
py -3.14 -m app.companion twitch-auth YOUR_CLIENT_ID
py -3.14 -m app.companion run --twitch-client-id YOUR_CLIENT_ID
~~~

A fresh WebSocket connection resubscribes after an unexpected disconnect. Notifications missed during the gap may be lost. Twitch-requested reconnects migrate the current subscriptions. Live authorization and EventSub registration passed. A pilot tester confirmed a live Channel Points redemption triggered the in-game effect. [Twitch OAuth](https://dev.twitch.tv/docs/authentication/getting-tokens-oauth/) · [EventSub WebSocket lifecycle](https://dev.twitch.tv/docs/eventsub/handling-websocket-events/) · [Subscription types and scopes](https://dev.twitch.tv/docs/eventsub/reference/channel)

## Starter preset development

Install the starter rules into a separate test database. Re-running the installer keeps edits to existing preset rules. For a Bits fixture, edit a copy of the EventSub example and use a new message ID for each attempt. Use the updated PalChaos Lua scripts and a ready solo test world when testing game effects.

~~~powershell
py -3.14 -m app.companion --db "$env:TEMP/palchaos-starter.db" install-starter
py -3.14 -m app.companion --db "$env:TEMP/palchaos-starter.db" run --mock-twitch app/examples/twitch-cheer.json
~~~

See the [development trigger table](docs/redemption-effects.md) before enabling option L. Use a backed-up solo world for mocks because the game applies its usual death and drop penalties.

Updating replaces unchanged starter presets and preserves edited rules. The previous Mystery pools remain available for custom rules. The default spawn budget is ten Pals per minute.
