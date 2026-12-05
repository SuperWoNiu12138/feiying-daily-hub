"""Between StarRail dailies the phone menu stays open; the open world still gets the menu opened."""
from types import SimpleNamespace
from unittest.mock import Mock

from game_hub.native.starrail import StarRail


def route(pages):
    """A UI whose back_world walks `pages` (one Escape each) until `until` holds or the world shows."""
    state = {'page': pages[0]}
    keys = []

    def back_world(until=None):
        for page in pages:
            state['page'] = page
            if page == 'world' or (until and until()):
                return
            keys.append('esc')
    ui = SimpleNamespace(read=Mock(), back_world=back_world, wait=Mock(),
                         targets=lambda pattern, *a: ['menu'] if state['page'] == 'phone' and '开拓等级' in pattern else [],
                         world=lambda: state['page'] == 'world')
    ui.s = SimpleNamespace(key=lambda code: (keys.append('esc'), state.update(page='phone')))
    return StarRail(ui), keys


def test_a_page_opened_from_the_phone_returns_to_the_menu_without_visiting_the_world():
    sr, keys = route(['委托', 'phone'])
    sr.phone()
    assert keys == ['esc']  # one Escape back to the menu, no close-and-reopen


def test_from_the_open_world_the_menu_is_still_opened():
    sr, keys = route(['world'])
    sr.phone()
    assert keys == ['esc']
    sr.u.wait.assert_called_once()
