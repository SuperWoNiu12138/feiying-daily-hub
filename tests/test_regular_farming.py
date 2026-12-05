from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from game_hub.app import create_app
from game_hub.native.calibration import battle_preflight, validation_record
from game_hub.native.config import NativeConfig
from game_hub.native.runtime import WindowsEngine
from game_hub.native.session import Attention, Word
from game_hub.native.stages import stage_catalog
from game_hub.native.zzz_disc import DiscPort
from game_hub.native.zzz_material import MaterialPort
from game_hub.native.zzz_power import stage_catalog as zzz_catalog


def test_every_regular_catalog_target_is_attemptable_without_faking_live_evidence():
    evidence=validation_record()
    for game,catalog in [('starrail',stage_catalog()),('zzz',zzz_catalog())]:
        for stage in catalog['stages']:
            assert battle_preflight(NativeConfig(game=game,stage=stage['value'])) is None
    assert validation_record()==evidence
    assert len(evidence['stages'])==1


@pytest.mark.parametrize('game,stage',[('starrail','历战余响'),('starrail','混沌回忆'),('zzz','zzz:weekly:unknown')])
def test_weekly_high_difficulty_and_unknown_targets_are_not_opened(game,stage):
    assert battle_preflight(NativeConfig(game=game,stage=stage))


def test_api_reports_open_routes_separately_from_historical_live_evidence(tmp_path):
    with TestClient(create_app(tmp_path,start_worker=False)) as client:
        for game in ('starrail','zzz'):
            data=client.get('/api/native/'+game).json()
            assert data['capabilities']['regular_farming'] is True
            assert data['capabilities']['no_refill'] is True
            assert '已开放' in next(t['status'] for t in data['tasks'] if t['id']=='power')
        zzz=client.get('/api/native/zzz').json()
        assert all(s['navigation_supported'] for s in zzz['stage_catalog']['stages'])
        assert sum(s['navigation_verified'] for s in zzz['stage_catalog']['stages'])==1
        assert zzz['config']['tasks']==[]


def test_regular_material_configuration_does_not_require_equipment_rules():
    for game,catalog in [('starrail',stage_catalog()),('zzz',zzz_catalog())]:
        stage=next(s for s in catalog['stages'] if s['category'] in ('凝滞虚影','基础材料'))
        config=NativeConfig(game=game,tasks=['power'],stage=stage['value'],
                            auto_battle_confirmed=True,zzz_hold_attack_confirmed=True)
        assert config.filter_equipment and not config.rules


@pytest.mark.parametrize('category',['基础材料','代理人晋升','音擎改装','技能材料'])
def test_material_port_accepts_all_regular_material_targets(category):
    target=next(s for s in zzz_catalog()['stages'] if s['category']==category)
    config=NativeConfig(game='zzz',stage=target['value'])
    port=MaterialPort(SimpleNamespace(s=SimpleNamespace()),config)
    assert port.target['value']==target['value']


@pytest.mark.parametrize('category',['基础材料','驱动盘'])
def test_windows_engine_routes_normal_zzz_power_to_the_correct_port(category,monkeypatch):
    stage=next(s for s in zzz_catalog()['stages'] if s['category']==category)
    config=NativeConfig(game='zzz',stage=stage['value'])
    engine=WindowsEngine(SimpleNamespace(),config,Mock())
    if category=='驱动盘':
        run=Mock(return_value='disc result')
        factory=Mock(return_value=SimpleNamespace(run=run))
        monkeypatch.setattr('game_hub.native.zzz_disc.DiscPort',factory)
        assert engine.power()=='disc result'
        run.assert_called_once_with()
        factory.assert_called_once_with(engine.ui,config,left=engine.equipment_left)
        return
    else:
        port=SimpleNamespace()
        factory=Mock(return_value=port)
        clear=Mock(return_value='material result')
        monkeypatch.setattr('game_hub.native.zzz_material.MaterialPort',factory)
        monkeypatch.setattr('game_hub.native.zzz_power.clear_battery',clear)
        assert engine.power()=='material result'
        clear.assert_called_once_with(port,engine.s,config,engine.log)
    factory.assert_called_once_with(engine.ui,config)


@pytest.mark.parametrize('filtering',[False,True])
def test_normal_disc_run_has_fixed_budget_and_filters_before_return(tmp_path,filtering):
    stage=next(s['value'] for s in zzz_catalog()['stages'] if s['category']=='驱动盘')
    config=NativeConfig(game='zzz',stage=stage,filter_equipment=filtering,zzz_hold_attack_confirmed=True)
    session=SimpleNamespace(directory=tmp_path,check=Mock())
    port=DiscPort(SimpleNamespace(s=session,log=Mock()),config)
    port.navigate=Mock()
    port.verify_team=Mock(return_value=125)
    order=Mock()
    port.fight_prepared=order.fight
    port.fight_again=order.again
    port.filter_settlement=order.filter
    port.return_to_challenge=order.returned
    result=port.run()
    assert '2 场' in result
    assert port.proof['total_budget']==2
    # One navigation only: later battles start from the settlement's "再来一次".
    assert port.navigate.call_count==1
    expected=(['fight','filter','again','filter','returned'] if filtering else ['fight','again','returned'])
    assert [call[0] for call in order.mock_calls]==expected
    assert session.check.call_count==2


def test_disc_filter_failure_never_returns_or_starts_next_battle(tmp_path):
    stage=next(s['value'] for s in zzz_catalog()['stages'] if s['category']=='驱动盘')
    config=NativeConfig(game='zzz',stage=stage,zzz_hold_attack_confirmed=True)
    port=DiscPort(SimpleNamespace(s=SimpleNamespace(directory=tmp_path,check=Mock()),log=Mock()),config)
    port.navigate=Mock()
    port.verify_team=Mock(return_value=270)
    port.fight_prepared=Mock()
    port.filter_settlement=Mock(side_effect=Attention('unknown item'))
    port.return_to_challenge=Mock()
    with pytest.raises(Attention,match='unknown item'):
        port.run()
    port.fight_prepared.assert_called_once_with()
    port.return_to_challenge.assert_not_called()


def test_ornament_alternate_resource_footer_is_rejected_before_any_input(monkeypatch):
    from game_hub.native.batch import WindowsBatchPort
    stage=next(s for s in stage_catalog()['stages'] if s['category']=='饰品提取')
    words=[Word(stage['name'],(1200,80,180,30)),Word('300/300',(1500,40,120,30)),
           Word('挑战次数1',(1400,850,140,30)),Word('沉浸器',(1350,965,100,30))]
    session=SimpleNamespace(read=Mock(return_value=words),click=Mock())
    port=WindowsBatchPort(session,NativeConfig(game='starrail',stage=stage['value']))
    monkeypatch.setattr('game_hub.native.batch.confirmed_challenge',lambda *_:True)
    with pytest.raises(Attention,match='非自然开拓力'):
        port.read()
    session.click.assert_not_called()


def test_zzz_execute_power_does_not_fall_through_to_starrail_or_old_guard():
    engine=WindowsEngine(SimpleNamespace(),NativeConfig(game='zzz'),Mock())
    engine.started=True
    engine.power=Mock(return_value='normal power')
    assert engine.execute('power')=='normal power'
    engine.power.assert_called_once_with()


def test_starrail_material_run_skips_equipment_parser_even_with_saved_filter_toggle(monkeypatch):
    from game_hub.native.power import PowerState
    stage=next(s for s in stage_catalog()['stages'] if s['category']=='凝滞虚影')
    config=NativeConfig(game='starrail',stage=stage['value'],rounds=1,filter_equipment=True)
    session=SimpleNamespace(stopping=lambda:False,evidence=Mock())
    engine=WindowsEngine(session,config,Mock())
    engine.ui.read=Mock()
    engine.ui.text=Mock(return_value=None)
    engine.ui.targets=Mock(return_value=[Word('上轮挑战波次:1',(100,100,100,30))])
    engine.wait_power_settlement=Mock()
    port=SimpleNamespace(read=Mock(return_value=PowerState(stage['value'],60,30,1,8)),exit_to_world=Mock())
    parser=Mock(side_effect=AssertionError('materials have no equipment'))
    monkeypatch.setattr('game_hub.native.batch.WindowsBatchPort',lambda *_:port)
    monkeypatch.setattr('game_hub.native.power.begin_batch',lambda *_:1)
    monkeypatch.setattr('game_hub.native.settlement.process_settlement',parser)
    monkeypatch.setattr('game_hub.native.runtime.StarRail',lambda *_:SimpleNamespace(navigate_stage=Mock()))
    assert '完成 1 次' in engine.power()
    parser.assert_not_called()
    port.exit_to_world.assert_called_once_with()
