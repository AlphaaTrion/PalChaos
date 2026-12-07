from pathlib import Path
from lupa import LuaRuntime


def test_session_automatically_tracks_solo_player():
    lua = LuaRuntime(unpack_returned_tuples=True)
    module = lua.execute(Path('mod/PalChaos/Scripts/session.lua').read_text(encoding='utf-8-sig'))
    make_session = lua.eval('function() return tostring(math.random()) end')
    state = module.new(make_session)
    assert not state.arm('unknown')
    solo = lua.table_from({'solo': True, 'world_key': 'world-one', 'player_key': 'pawn-one', 'player_valid': True})
    state.update(solo)
    first = state.status().world_session_id
    assert state.permits(first)
    state.update(lua.table_from({'solo': False, 'world_key': 'world-one', 'player_valid': True}))
    assert not state.permits(first)
    state.update(solo)
    second = state.status().world_session_id
    assert second != first
    assert state.permits(second)
    assert not state.arm(first)
    state.update(lua.table_from({'solo': True, 'world_key': 'world-two', 'player_key': 'pawn-two', 'player_valid': True}))
    assert not state.permits(second)
    assert state.status().armed
    third = state.status().world_session_id
    state.update(lua.table_from({'solo': True, 'world_key': 'world-two', 'player_key': 'pawn-three', 'player_valid': True}))
    assert not state.permits(third)
    assert state.permits(state.status().world_session_id)

def test_candidate_detector_fails_closed():
    lua = LuaRuntime(unpack_returned_tuples=True)
    module = lua.execute(Path('mod/PalChaos/Scripts/game.lua').read_text(encoding='utf-8-sig'))
    assert module.observe() is None
