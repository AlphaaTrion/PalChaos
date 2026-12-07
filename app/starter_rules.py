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
TIERS = {"1000": 2, "2000": 5, "3000": 10}


def rules():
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
    for tier, count in TIERS.items():
        yield {"id": f"starter-sub-{tier}", "type": "subscription", "tier": tier,
               "priority": 200001, "starter": True, "choices": [choice(SPAWN, count=count)]}


def valid_effect(effect, params):
    if not isinstance(params, dict):
        return False
    if effect == SPAWN:
        if "gift_band" in params:
            return (set(params) == {"count", "gift_band"} and type(params["count"]) is int
                    and params["count"] == 1 and type(params["gift_band"]) is int
                    and params["gift_band"] in (2, 5))
        return set(params) == {"count"} and type(params["count"]) is int and 1 <= params["count"] <= max(TIERS.values())
    if effect == STAMINA:
        return params in (LIGHT["params"], HEAVY["params"]) and all(type(v) is int for v in params.values())
    return effect in (STAT, WEAPON, SUPPLIES) and not params
