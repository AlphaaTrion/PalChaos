# PalChaos redemption effects

## Channel Points

| Trigger | In-game effect |
| --- | --- |
| Redeem the custom Channel Points reward selected in PalChaos | One exploration kit with **20 Baked Berries, 5 Recovery Meds, and 10 Pal Spheres** |
| Redeem any other Channel Points reward | No PalChaos effect |

The broadcaster chooses one custom reward from the numbered list in the launcher. Its title can be anything. Leave room in inventory for all three items and keep the launcher open with a solo world loaded. See the [streamer setup guide](START-HERE.txt).

## Bits and subscriptions

One cheer or gift bundle triggers its highest matching band once. Separate events do not add up. A gifted sub notification never counts again as a direct sub. Option L uses the live bands below.

| One cheer | Effect | Availability |
| --- | --- | --- |
| Under 50 Bits | None | — |
| 50–99 Bits | One random Sphere | Live and mock |
| 100–199 Bits | One exploration kit, as above | Live and mock |
| 200–499 Bits | Halve maximum stamina for two minutes | Live and mock |
| 500–999 Bits | Lock movement, jump, dodge and mounting for 30 seconds while leaving combat controls alone | Live and mock |
| 1,000+ Bits | Trigger a PIDF pursuit | Live and mock |

Sphere odds are 25% Pal, 20% Mega, 16% Giga, 14% Tera, 10% Hyper, 7% Legendary, 5% Ultimate and 3% Exotic. Repeating a timed penalty restarts its full timer without increasing its strength. Stamina and movement penalties can overlap. Enemy hits can still knock you back while movement is locked. You can aim and fire.

Repeated 1,000+ Bit Cheers escalate the PIDF pursuit. The game can skip stars. At five stars, the next Cheer sends one hostile Pal ten levels above you, up to the game cap. If PalChaos cannot confirm an increase within 12 seconds below the cap, it reports an unconfirmed increase without spawning a bonus Pal.

| Subscription event | Effect | Availability |
| --- | --- | --- |
| Direct sub or resub notice, any tier | One hostile Pal at your level | Live and mock |
| 1–4 gifts | Five hostile Pals, each level 15 | Live and mock |
| 5–9 gifts | One level-5 Lucky Quivern | Live and mock |
| 10–14 gifts | One level-15 hostile Pal | Live and mock |
| 15–19 gifts | Instant defeat with normal world penalties. Hardcore substitutes the +10 hostile. Unknown Hardcore status cancels the effect. | Live and mock |
| 20+ gifts | Release the summoned Pal into the wild, or a random living party Pal if none is summoned | Live and mock |

A [Twitch resub notice](https://dev.twitch.tv/docs/eventsub/reference/channel) counts once regardless of months subscribed or message text. Silent renewals produce no event. When Twitch sends both a direct sub and a resub notice for the same viewer, channel and tier within two minutes, only the first queues an effect. Notices farther apart can trigger separately.

**Wild release can permanently cost you a Pal.** The original Pal leaves your party with wild AI. There is no pickup sphere or backup copy in the Palbox. It can wander away or despawn. The effect skips mounted players, empty parties and unsafe ground.

Hostile groups rotate through Rushoar, Foxparks and Direhowl. The default budget allows ten spawns per minute. Separate triggers wait in arrival order. Starts are at least 30 seconds apart by default, and a pending result or the spawn budget can delay the next start. The queue holds 50 jobs including the active job. Waiting jobs renew their timeout while the same solo world stays ready. A group succeeds when all members target the player and at least one lands a confirmed hit. PalChaos never retries an entire partial group.
