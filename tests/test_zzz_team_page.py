from types import SimpleNamespace
from unittest.mock import Mock

from game_hub.native.session import Word
from game_hub.native.ui import UI


TEAM = [Word('战斗设置', (170, 1010, 100, 40), .99), Word('预备编队', (410, 1010, 100, 40), .99),
        Word('出战', (1700, 1010, 60, 40), .99)]


def test_zzz_team_page_is_ready_and_left_with_escape_only():
    state = {'team': True}
    def read():
        return TEAM if state['team'] else []
    def key(code):
        assert code == 0x1B
        state['team'] = False
    session = SimpleNamespace(read=read, key=key, evidence=Mock(), sleep=Mock(), click=Mock())
    ui = UI(session, 'zzz', Mock())
    ui.world = lambda: not state['team']
    ui.read()
    assert ui.zzz_team_page()
    ui.ready()
    ui.back_world()
    session.click.assert_not_called()
    assert not state['team']
    assert not UI(session, 'starrail', Mock()).zzz_team_page()
