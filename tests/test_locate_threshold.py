from types import SimpleNamespace

from game_hub.native.session import Word
from game_hub.native.ui import UI


def test_compendium_entry_uses_relaxed_unique_template_threshold():
    seen = []
    def template(name, rect, threshold):
        seen.append((name, threshold))
        return [Word(name, (1500, 40, 48, 43), .87)] if threshold <= .8 else []
    ui = UI(SimpleNamespace(template=template), 'zzz', lambda _: None)
    assert ui.locate('normal_world_basic', '快捷手册')
    assert seen == [('zzz_normal_world_compendium', .8)]
    seen.clear()
    ui.locate('normal_world_basic', '功能导览')
    assert seen == [('zzz_normal_world_function_menu', .88)]
