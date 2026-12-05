from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from game_hub.native.session import Attention, Word
from game_hub.native.starrail import StarRail
from game_hub.native.ui import UI


def operation(frames):
    frames = iter(frames)
    s = SimpleNamespace(read=lambda: next(frames), click=Mock(), key=Mock(), sleep=Mock(),
                        evidence=Mock(), template=Mock(return_value=[]), white_symbol=Mock(return_value=[]))
    ui = UI(s, 'starrail', Mock())
    return StarRail(ui), s


def test_survival_guide_entry_uses_text_when_phone_theme_breaks_template():
    words = [Word('指南', (1400, 650, 100, 30), .99)]
    op, s = operation([words])
    op.u.read()
    op.phone = Mock()
    def wait(predicate, label, **kwargs):
        op.u.words = [Word('星际和平指南', (100, 30, 250, 30)),
                      Word('生存索引', (100, 80, 150, 30))]
        assert predicate()
    op.u.wait = wait
    op._open_survival_index()
    s.click.assert_called_once_with(words[0])
    s.template.assert_not_called()


def test_phone_entry_recovers_split_exact_label_after_blank_frame():
    phone = Word('开拓等级', (200, 100, 100, 30))
    op, s = operation([[phone], [phone, Word('无名', (1400, 600, 60, 30), .99),
                                        Word('勋礼', (1465, 600, 60, 30), .99)]])
    op.u.words = [phone]
    assert op.phone_entry('pass').text == '无名勋礼'
    s.click.assert_not_called()


def test_phone_entry_retry_never_uses_label_on_another_page():
    words = [Word('无名勋礼', (1400, 600, 120, 30), .99)]
    op, s = operation([words]*6)  # one more fresh read while a known pass season end applies
    with pytest.raises(Attention):
        op.phone_entry('pass')
    s.click.assert_not_called()


@pytest.mark.parametrize('task,title,done,result', [
    ('assignments', '委托', '进行中', '派遣中'),
    ('email', '邮箱', '暂无邮件', '没有可领取'),
    ('daily', '每日实训', '今日奖励已全部领取', '全部领取'),
])
def test_claim_pages_tolerate_blank_and_title_only_transition(task, title, done, result):
    heading = Word(title, (50, 40, 120, 30), .99)
    op, s = operation([[], [heading], [heading, Word(done, (600, 400, 200, 30), .99)]])
    op.enter = Mock()
    assert result in getattr(op, task)()
    s.click.assert_not_called()


def test_claim_page_never_uses_unowned_claim_button():
    op, s = operation([[Word('领取', (1400, 900, 80, 30))]]*4)
    op.enter = Mock()
    op.button_enabled = Mock(return_value=True)
    with pytest.raises(Attention):
        op.assignments()
    s.click.assert_not_called()


def test_challenge_page_escape_swallowed_by_animation_is_retried_only_on_same_page(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    import itertools
    from game_hub.native import ui as ui_module
    from game_hub.native.ui import UI
    clock = itertools.count(0, 1.0)
    monkeypatch.setattr(ui_module.time, 'monotonic', lambda: next(clock))
    challenge = [Word('侵蚀隧洞', (105, 50, 100, 30), .99), Word('挑战', (1620, 965, 60, 30), .99)]
    world = [Word('导航', (100, 50, 60, 30), .99), Word('任务', (200, 50, 60, 30), .99)]
    escapes = []
    s = SimpleNamespace(read=lambda: world if len(escapes) >= 2 else challenge,
                        key=lambda k: escapes.append(k), click=Mock(), sleep=Mock(), evidence=Mock(),
                        white_symbol=Mock(return_value=[]))
    UI(s, 'starrail', lambda _: None).back_world()
    assert escapes == [0x1B, 0x1B]
    s.click.assert_not_called()


def test_challenge_page_escape_is_not_repeated_on_another_screen(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock
    import itertools
    from game_hub.native import ui as ui_module
    from game_hub.native.ui import UI
    from game_hub.native.session import Attention
    clock = itertools.count(0, 1.0)
    monkeypatch.setattr(ui_module.time, 'monotonic', lambda: next(clock))
    challenge = [Word('侵蚀隧洞', (105, 50, 100, 30), .99), Word('挑战', (1620, 965, 60, 30), .99)]
    escapes = []
    s = SimpleNamespace(read=lambda: [] if escapes else challenge, key=lambda k: escapes.append(k),
                        click=Mock(), sleep=Mock(), evidence=Mock(), white_symbol=Mock(return_value=[]))
    with pytest.raises(Attention):
        UI(s, 'starrail', lambda _: None).back_world()
    assert escapes == [0x1B]
