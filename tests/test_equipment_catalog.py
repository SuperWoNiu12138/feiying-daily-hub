from types import SimpleNamespace

import psutil
from fastapi.testclient import TestClient

from game_hub.app import create_app
from game_hub.native.config import NativeCatalog, NativeConfig
from game_hub.native.equipment_catalog import equipment_catalog
from game_hub.native.rules import STATS, Equipment, KeepRule, decide
from game_hub.store import Store


def test_game_catalogs_offer_distinct_valid_stats_and_slots():
    sr, zzz = equipment_catalog('starrail'), equipment_catalog('zzz')
    assert {'野穗伴行的快枪手', '繁星竞技场'} <= {s['value'] for s in sr['sets']}
    assert {'啄木鸟电音', '激素朋克'} <= {s['value'] for s in zzz['sets']}
    assert '速度' in {s['value'] for s in sr['substats']}
    assert '速度' not in {s['value'] for s in zzz['substats']}
    assert '异常精通' in {s['value'] for s in zzz['substats']}
    for catalog in [sr, zzz]:
        assert {s['value'] for s in catalog['substats']} <= set(STATS)
        assert len({s['value'] for s in catalog['sets']}) == len(catalog['sets'])
        assert len(catalog['slots']) == 6
        assert all(len(s['revision']) == 40 for s in catalog['sources'])
    body = next(s for s in sr['slots'] if s['value'] == '躯干')
    assert '暴击率' in body['mains'] and '速度' not in body['mains']
    disc = next(s for s in zzz['slots'] if s['value'] == '6')
    assert '冲击力' in disc['mains'] and '暴击率' not in disc['mains']


def test_catalog_selected_values_roundtrip_and_drive_rule_engine(tmp_path):
    store = Store(tmp_path / 'data')
    exe = tmp_path / 'Game.exe'
    exe.write_bytes(b'isolated fixture')
    with TestClient(create_app(store.directory, start_worker=False)) as client:
        for game in ['starrail', 'zzz']:
            data = client.get('/api/native/' + game).json()
            catalog = data['catalog']
            rule = dict(name='选择规则', sets=[catalog['sets'][0]['value']],
                        slots=[catalog['slots'][0]['value']], mains=catalog['slots'][0]['mains'],
                        required=['攻击力%'], any_of=['暴击率', '暴击伤害'], minimum_matches=1)
            config = {**data['config'], 'game_path':str(exe), 'window_title':'Fixture', 'tasks':['email'], 'rules':[rule]}
            assert client.put('/api/native/'+game, json=config).status_code == 200
            saved = client.get('/api/native/'+game).json()['config']['rules'][0]
            assert saved['sets'] == rule['sets'] and saved['required'] == ['攻击力%']
            item = Equipment(fingerprint='fixture',set_name=rule['sets'][0],slot=rule['slots'][0],main=rule['mains'][0],
                             subs={'攻击力%':3.2,'暴击率':2.4},complete=True,confidence=.99,all_substats_revealed=True)
            assert decide(item,[KeepRule(**saved)]).action == 'lock'
            assert decide(item.model_copy(update={'subs':{'攻击力%':3.2}}),[KeepRule(**saved)]).action == 'discard'
        assert store.runs() == []


def test_window_discovery_matches_executable_not_title(tmp_path, monkeypatch):
    from game_hub.native import session
    exe, other = tmp_path/'Game.exe', tmp_path/'Other.exe'
    exe.write_bytes(b'fixture')
    windows = [SimpleNamespace(hwnd=n, window_name=t) for n,t in [(1,'Same title'),(2,'Same title'),(3,'Hidden'),(4,'Unknown')]]
    monkeypatch.setattr(session,'windows',lambda:windows)
    monkeypatch.setattr(session,'visible',lambda hwnd:hwnd!=3)
    monkeypatch.setattr(session,'window_pid',lambda hwnd:hwnd)
    def process(pid):
        if pid == 4:
            raise psutil.AccessDenied(pid)
        return SimpleNamespace(exe=lambda:str(exe if pid in (1,3) else other))
    monkeypatch.setattr(session.psutil,'Process',process)
    with TestClient(create_app(tmp_path/'data',start_worker=False)) as client:
        result = client.post('/api/native/starrail/windows',json={'game_path':str(exe)}).json()
        assert result['windows'] == [{'title':'Same title','pid':1}]
        assert client.post('/api/native/starrail/windows',json={'game_path':str(other)}).status_code == 400
        assert client.get('/api/runs').json() == []
    matches, denied = session.game_windows(str(exe),'Same title')
    assert [pid for _,pid in matches] == [1]


def test_empty_title_save_detects_only_unique_window(tmp_path,monkeypatch):
    import pytest
    exe=tmp_path/'Game.exe';exe.write_bytes(b'fixture')
    store=Store(tmp_path/'data')
    catalog=NativeCatalog(store,'starrail')
    config=NativeConfig(game='starrail',game_path=str(exe),tasks=['email'])
    monkeypatch.setattr('game_hub.native.session.detect_game_windows',lambda _: {'windows':[]})
    profile=catalog.save(config)
    assert catalog.config().window_title==''
    assert catalog.validate(profile)['config']['window_title']==''
    monkeypatch.setattr('game_hub.native.session.detect_game_windows',lambda _: {'windows':[{'title':'A'},{'title':'B'}]})
    with pytest.raises(ValueError,match='识别窗口'):
        catalog.save(config)
    assert len(store.profiles())==1 and catalog.config().window_title==''
    monkeypatch.setattr('game_hub.native.session.detect_game_windows',lambda _: {'windows':[{'title':'Actual title'}]})
    profile=catalog.save(config)
    assert catalog.config().window_title=='Actual title'
    assert catalog.validate(profile)['config']['window_title']=='Actual title'
