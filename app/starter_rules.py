"""PalChaos starter trigger and Mystery definitions."""

SPAWN = "spawn_hostile_group"
STAMINA = "reduce_stamina"
STAT = "upgrade_random_stat"
WEAPON = "grant_level_weapon"
SUPPLIES = "grant_exploration_kit"


def choice(effect, weight=1, **params):
    return {"effect": effect, "weight": weight, "params": params}


LIGHT = choice(STAMINA, percent=25, seconds=30)
HEAVY = choice(STAMINA, percent=50, seconds=120)
SINGLE = choice(SPAWN, count=1)
POOLS = {
    "regular": (choice(STAT, 20), choice(SPAWN, 40, count=1),
                choice(STAMINA, 40, percent=50, seconds=120)),
    "good": (choice(STAT), choice(WEAPON), choice(SUPPLIES)),
}
MAX_GROUP = 10
LEGACY_TIERS = {"1000": 2, "2000": 5, "3000": 10}


def legacy_rules():
    rows = [
        ("bits", "25", 25, LIGHT), ("bits", "100", 100, SINGLE),
        ("bits", "250", 250, HEAVY), ("bits", "750", 750, "regular"),
        ("bits", "1500", 1500, "good"),
        ("gift", "1", 1, SINGLE), ("gift", "2", 2, choice(SPAWN, count=1, gift_band=2)),
        ("gift", "5", 5, choice(SPAWN, count=1, gift_band=5)),
    ]
    for event, suffix, minimum, outcome in rows:
        rule = {"id": f"starter-{event}-{suffix}", "type": event, "minimum": minimum,
                "priority": 200000 + minimum, "starter": True}
        if isinstance(outcome, str):
            rule["pool"] = outcome
        else:
            rule["choices"] = [outcome]
        yield rule
    for tier, count in LEGACY_TIERS.items():
        yield {"id": f"starter-sub-{tier}", "type": "subscription", "tier": tier,
               "priority": 200001, "starter": True, "choices": [choice(SPAWN, count=count)]}


TIERS = dict.fromkeys(LEGACY_TIERS, 1)
SPHERE = "grant_sphere"
SPHERES = {"PalSphere": 25, "PalSphere_Mega": 20, "PalSphere_Giga": 16,
           "PalSphere_Tera": 14, "PalSphere_Master": 10, "PalSphere_Legend": 7,
           "PalSphere_Ultimate": 5, "PalSphere_Exotic": 3}
SPECIAL_EFFECTS = {"immobilize", "wanted", "spawn_lucky", "player_defeat", "release_pal"}


def rules():
    for event, bands in (
        ("bits", {50: [choice(SPHERE, weight, item=item) for item, weight in SPHERES.items()],
                  100: [choice(SUPPLIES)], 200: [HEAVY], 500: [choice("immobilize")],
                  1000: [choice("wanted")]}),
        ("gift", {1: [choice(SPAWN, count=5, level_mode="fixed15")], 5: [choice("spawn_lucky")],
                  10: [choice(SPAWN, count=1, level_mode="fixed15")],
                  15: [choice("player_defeat")], 20: [choice("release_pal")]}),
    ):
        for minimum, choices in bands.items():
            yield {"id": f"starter-{event}-{minimum}", "type": event, "minimum": minimum,
                   "priority": 200000 + minimum, "starter": True, "choices": choices}
    for tier in TIERS:
        yield {"id": f"starter-sub-{tier}", "type": "subscription", "tier": tier,
               "priority": 200001, "starter": True, "choices": [choice(SPAWN, count=1, level_mode="match")]}


def valid_effect(effect, params):
    if not isinstance(effect, str) or not isinstance(params, dict):
        return False
    if effect == SPHERE:
        return set(params) == {"item"} and isinstance(params["item"], str) and params["item"] in SPHERES
    if effect in SPECIAL_EFFECTS:
        return not params
    if effect == SPAWN:
        if "level_mode" in params:
            return (set(params) == {"count", "level_mode"} and type(params["count"]) is int
                    and (params["level_mode"], params["count"]) in (("fixed15", 5), ("fixed15", 1), ("match", 1), ("bonus10", 1)))
        if "gift_band" in params:
            return (set(params) == {"count", "gift_band"} and type(params["count"]) is int
                    and params["count"] == 1 and type(params["gift_band"]) is int
                    and params["gift_band"] in (2, 5))
        return set(params) == {"count"} and type(params["count"]) is int and 1 <= params["count"] <= MAX_GROUP
    if effect == STAMINA:
        return params in (LIGHT["params"], HEAVY["params"]) and all(type(v) is int for v in params.values())
    return effect in (STAT, WEAPON, SUPPLIES) and not params
