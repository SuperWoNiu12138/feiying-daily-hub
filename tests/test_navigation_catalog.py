import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from game_hub.app import create_app
from game_hub.native.adapter import NativeAdapter
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.power import PowerState
from game_hub.native.rules import KeepRule
from game_hub.native.runtime import WindowsEngine
from game_hub.native.session import Attention
from game_hub.native.stages import stage_catalog, validate_navigation_stages
from game_hub.native.starrail import StarRail
from game_hub.native.session import Word
from game_hub.service import Hub
from game_hub.store import Store


def caves():
    return [s['value'] for s in stage_catalog()['stages'] if s['category'] == '侵蚀隧洞']


def test_phone_does_not_treat_world_level_overlay_as_open_phone():
    session = SimpleNamespace(key=Mock())
    ui = SimpleNamespace(s=session, read=Mock(), targets=Mock(return_value=[Word('开拓等级', (900, 30, 100, 30))]),
                         world=Mock(return_value=True), back_world=Mock(), wait=Mock())
    StarRail(ui).phone()
    ui.back_world.assert_called_once()
    session.key.assert_called_once_with(0x1B)


def saved(tmp_path):
    exe = tmp_path / 'Fixture.exe'
    exe.write_bytes(b'fixture')
    store = Store(tmp_path / 'data')
    config = NativeConfig(game='starrail', game_path=str(exe), window_title='Fixture', tasks=['power'],
                          stage=caves()[0], auto_battle_confirmed=True, rules=[KeepRule(name='保留', required=['速度'])])
    profile = NativeCatalog(store, 'starrail').save(config)
    return store, config, profile


@pytest.mark.parametrize('values', [[], ['unknown'], ['sr:a1a6cc12ebdddce7'] * 2, [None], 'wrong'])
def test_catalog_scope_rejects_unknown_duplicate_or_invalid_values(values):
    with pytest.raises(ValueError):
        validate_navigation_stages(values)


def test_catalog_accepts_all_regular_categories_without_expanding_battle_permissions():
    values = [s['value'] for s in stage_catalog()['stages']]
    validate_navigation_stages(values)
    from game_hub.native.calibration import validation_record
    assert validation_record()['stages'] == ['sr:a1a6cc12ebdddce7']


def test_rest_queue_preserves_saved_target_and_deduplicates_exact_scope(tmp_path):
    store, config, profile = saved(tmp_path)
    original = store.setting('native_starrail')
    body = dict(profile_id=profile['id'], task_ids=['power'], navigation_only=True,
                navigation_stage_ids=caves(), request_key='catalog-fixture')
    with TestClient(create_app(store.directory, start_worker=False)) as client:
        response = client.post('/api/runs', json=body)
        assert response.status_code == 200, response.text
        run = store.run(response.json()['run']['id'], internal=True)
        assert run['snapshot']['config'] == config.model_dump()
        assert run['snapshot']['navigation_stage_ids'] == caves()
        assert client.post('/api/runs', json=body).json()['deduplicated']
        assert client.post('/api/runs', json={**body, 'navigation_stage_ids': caves()[:1]}).status_code == 409
        assert client.post('/api/runs', json={**body, 'request_key': 'another', 'navigation_stage_ids': caves()[:1]}).status_code == 409
        assert client.post('/api/runs', json={**body, 'navigation_only': False}).status_code == 400
    assert store.setting('native_starrail') == original


def test_catalog_run_only_invokes_navigation_in_single_adapter(tmp_path, monkeypatch):
    store, config, profile = saved(tmp_path)
    Hub(store).submit(profile['id'], 'catalog-only', ['power'], True, navigation_stage_ids=caves())
    run = store.claim()
    engine = SimpleNamespace(navigate_stages=Mock(return_value='未挑战'))
    session = SimpleNamespace(focus=Mock(), check=Mock(), close=Mock())
    monkeypatch.setattr('game_hub.native.adapter.desktop_ready', lambda: (True, ''))
    status, _ = NativeAdapter(store, lambda *args: session, lambda *args: engine).execute(run, lambda: False)
    assert status == 'succeeded'
    engine.navigate_stages.assert_called_once_with(caves())
    session.close.assert_called_once()
    assert NativeCatalog(store, 'starrail').config() == config


def test_navigation_catalog_reads_each_page_without_battle_or_setting_changes(tmp_path, monkeypatch):
    store, config, profile = saved(tmp_path)
    session = SimpleNamespace(directory=tmp_path, check=Mock(), evidence=Mock())
    engine = WindowsEngine(session, config, Mock())
    engine.ui.ready = Mock()
    navigation = Mock()
    monkeypatch.setattr('game_hub.native.runtime.StarRail', lambda ui: SimpleNamespace(navigate_stage=navigation))
    contexts = []

    def port(session, context, log):
        contexts.append(context.stage)
        return SimpleNamespace(read=lambda: PowerState(context.stage, 0, 40, 1, 6))

    monkeypatch.setattr('game_hub.native.batch.WindowsBatchPort', port)
    values = [s['value'] for s in stage_catalog()['stages'][:2]]
    assert '未开始战斗' in engine.navigate_stages(values)
    assert contexts == values
    assert [call.args[0] for call in navigation.call_args_list] == values
    proof = json.loads((tmp_path / 'navigation-stages.json').read_text(encoding='utf-8'))
    assert len(proof) == 2 and all(not item['challenge_started'] for item in proof)
    assert engine.c == config == NativeCatalog(store, 'starrail').config()


def test_navigation_catalog_stops_and_records_first_unknown_page(tmp_path, monkeypatch):
    _, config, _ = saved(tmp_path)
    session = SimpleNamespace(directory=tmp_path, check=Mock(), evidence=Mock())
    engine = WindowsEngine(session, config, Mock())
    engine.ui.ready = Mock()
    navigation = Mock(side_effect=Attention('未知入口，停止'))
    monkeypatch.setattr('game_hub.native.runtime.StarRail', lambda ui: SimpleNamespace(navigate_stage=navigation))
    with pytest.raises(Attention, match='未知入口'):
        engine.navigate_stages(caves())
    assert navigation.call_count == 1
    proof = json.loads((tmp_path / 'navigation-stages.json').read_text(encoding='utf-8'))
    assert proof[0]['status'] == 'needs_attention'


def test_navigation_retries_only_readback_without_repeating_inputs(tmp_path, monkeypatch):
    _, config, _ = saved(tmp_path)
    session = SimpleNamespace(directory=tmp_path, check=Mock(), evidence=Mock(), sleep=Mock())
    engine = WindowsEngine(session, config, Mock())
    engine.ui.ready = Mock()
    navigation = Mock()
    monkeypatch.setattr('game_hub.native.runtime.StarRail', lambda ui: SimpleNamespace(navigate_stage=navigation))
    read = Mock(side_effect=[Attention('动画未稳定'), PowerState(caves()[0], 80, 40, 1, 6)])
    monkeypatch.setattr('game_hub.native.batch.WindowsBatchPort', lambda *args: SimpleNamespace(read=read))
    engine.navigate_stages(caves()[:1])
    assert read.call_count == 2
    navigation.assert_called_once()
    session.sleep.assert_called_once_with(.6)


@pytest.mark.parametrize('state', [
    PowerState(caves()[0], 0, 40, 0, 0, False, True, False),
    PowerState(caves()[0], 40, 40, 1, 6, reliable=False),
    PowerState('wrong', 40, 40, 1, 6),
])
def test_navigation_catalog_never_accepts_refill_or_unreliable_page(tmp_path, monkeypatch, state):
    _, config, _ = saved(tmp_path)
    session = SimpleNamespace(directory=tmp_path, check=Mock(), evidence=Mock())
    engine = WindowsEngine(session, config, Mock())
    engine.ui.ready = Mock()
    monkeypatch.setattr('game_hub.native.runtime.StarRail', lambda ui: SimpleNamespace(navigate_stage=Mock()))
    monkeypatch.setattr('game_hub.native.batch.WindowsBatchPort', lambda *args: SimpleNamespace(read=lambda: state))
    with pytest.raises(Attention, match='未可靠确认'):
        engine.navigate_stages(caves())
    session.evidence.assert_not_called()


@pytest.mark.parametrize('scope', [
    {'navigation_only': False},
    {'settlement_inspect': True},
    {'settlement_apply': True},
    {'battle_check': True},
    {'task_ids': ['email']},
])
def test_navigation_catalog_rejects_mixed_execution_scope(tmp_path, scope):
    store, _, profile = saved(tmp_path)
    kwargs = dict(task_ids=['power'], navigation_only=True, navigation_stage_ids=caves())
    kwargs.update(scope)
    with pytest.raises(ValueError):
        Hub(store).submit(profile['id'], **kwargs)
    assert not store.runs()


@pytest.mark.parametrize('from_challenge', [False, True])
@pytest.mark.parametrize('clipped_row', [False, True])
def test_navigation_reuses_guide_and_scrolls_clipped_rows(monkeypatch, from_challenge, clipped_row):
    target = next(s for s in stage_catalog()['stages'] if s['value'] == caves()[0])
    name = Word(target['name'], (700, 857 if clipped_row else 350, 150, 30))
    button = Word('进入', (1500, 400, 100, 30))
    state = {'guide': not from_challenge}
    session = SimpleNamespace(template=Mock(), click=Mock(), swipe=Mock(),
                              key=Mock(side_effect=lambda key: state.update(guide=True)))
    ui = SimpleNamespace(s=session, words=[name], read=Mock(), log=Mock())
    session.swipe.side_effect = lambda *args: ui.words.__setitem__(0, Word(target['name'], (700, 350, 150, 30)))
    ui.world = lambda: False

    def text(pattern, rect=None):
        if '指南' in pattern or pattern == '生存索引':
            return Word('生存索引', (100, 70, 110, 30)) if state['guide'] else None
        return name

    ui.text = text
    ui.wait = lambda predicate, *args, **kwargs: predicate()
    ui.targets = lambda pattern, rect=None: ([button] if pattern == '传送|进入|前往' else
                                            ui.words if not pattern.startswith('.*') or not state['guide'] else [])
    navigation = StarRail(ui)
    navigation.phone = Mock()
    checks = iter([False, True])
    monkeypatch.setattr('game_hub.native.starrail.confirmed_challenge', lambda *args: next(checks))
    navigation.navigate_stage(caves()[0])
    navigation.phone.assert_not_called()
    session.template.assert_not_called()
    assert session.key.call_count == int(from_challenge)
    assert session.swipe.call_count == int(clipped_row)
    if clipped_row:
        session.swipe.assert_called_once_with((1300, 740), (1300, 440))
    assert session.click.call_args_list[-1].args == (button,)


@pytest.mark.parametrize('kind', ['金', '赤'])
@pytest.mark.parametrize('brackets', [('（', '）'), ('(', ')')])
def test_calyx_category_accepts_ocr_bracket_width_without_changing_kind(kind, brackets):
    from game_hub.native.ui import UI
    target = next(s for s in stage_catalog()['stages'] if s['category'] == f'拟造花萼（{kind}）')
    category = Word(f'拟造花萼 {brackets[0]}{kind}{brackets[1]}', (298,565,214,40), .99)
    opposite = Word(f'拟造花萼（{"赤" if kind == "金" else "金"}）', (298,698,214,40), .99)
    words = [Word('星际和平指南', (100,40,200,40)), Word('生存索引', (100,80,120,40)),
             opposite, category]
    session = SimpleNamespace(read=lambda: words, click=Mock(side_effect=Attention('selected category')),
                              swipe=Mock())
    with pytest.raises(Attention, match='selected category'):
        StarRail(UI(session, 'starrail', Mock())).navigate_stage(target['value'])
    session.click.assert_called_once_with(category)
    session.swipe.assert_not_called()


def test_ready_recognizes_existing_planar_extraction_without_inputs():
    from game_hub.native.ui import UI
    words = [Word('位面饰品提取', (100,50,160,40)), Word('开始挑战', (1630,960,150,40))]
    session = SimpleNamespace(read=lambda: words, click=Mock(), key=Mock())
    UI(session, 'starrail', Mock()).ready()
    session.click.assert_not_called()
    session.key.assert_not_called()
