from fastapi.testclient import TestClient

from game_hub.app import create_app
from game_hub.native.coffee_catalog import coffee_catalog
from game_hub.native.config import NativeConfig


def test_coffee_catalog_and_existing_saved_names_are_compatible(tmp_path):
    catalog = coffee_catalog()
    drinks = catalog['drinks']
    assert len(drinks) == len({d['value'] for d in drinks}) == 23
    assert {d['value'] for d in drinks if d['group'] == '常规饮品'} == {'浓缩咖啡', '汀曼特调'}
    assert len(catalog['source']['revision']) == 40 and len(catalog['source']['sha256']) == 64
    exe = tmp_path/'Game.exe';exe.write_bytes(b'fixture')
    with TestClient(create_app(tmp_path/'data', start_worker=False)) as client:
        assert client.get('/api/native/zzz').json()['coffee_catalog'] == catalog
        assert client.get('/api/native/starrail').json()['coffee_catalog'] is None
        for name in ('汀曼特调', '旧版饮品'):
            config = NativeConfig(game='zzz', game_path=str(exe), window_title='Fixture', tasks=['coffee'],
                                  coffee=name, allow_coffee_purchase=True)
            response = client.put('/api/native/zzz', json=config.model_dump())
            assert response.status_code == 200
            saved = client.get('/api/native/zzz').json()['config']
            assert saved['coffee'] == name and saved['allow_coffee_purchase'] is True
            assert response.json()['fingerprint'] == config.digest()
        assert client.get('/api/overview').json()['runs'] == []
