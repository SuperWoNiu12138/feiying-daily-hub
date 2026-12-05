"""The 绯英 theme switch and the games the window manages."""
import io

from fastapi.testclient import TestClient
from PIL import Image

from game_hub import autostart, preferences
from game_hub.app import create_app
from game_hub.store import Store


def test_defaults_manage_every_game_in_the_feiying_theme(tmp_path):
    store = Store(tmp_path)
    assert preferences.load(store) == {'theme': 'feiying', 'games': ['endfield', 'starrail', 'zzz'], 'close_after_daily': [], 'run_order': ['endfield', 'starrail', 'zzz'], 'avatar': None}
    assert preferences.brand(store) == '绯英' and preferences.brand(store, short=False) == '绯英小助手'


def test_minimal_mode_saved_by_older_versions_becomes_the_plain_theme(tmp_path):
    store = Store(tmp_path)
    store.set_setting('preferences', {'minimal': True, 'games': ['zzz']})
    assert preferences.load(store) == {'theme': 'plain', 'games': ['zzz'], 'close_after_daily': [], 'run_order': ['endfield', 'starrail', 'zzz'], 'avatar': None}
    assert preferences.brand(store) == '小助手' and preferences.brand(store, short=False) == '游戏日常小助手'
    store.set_setting('preferences', {'minimal': False})
    assert preferences.load(store)['theme'] == 'feiying'


def test_api_saves_each_field_alone_and_refuses_an_empty_choice(tmp_path):
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        assert client.put('/api/preferences', json={'games': ['zzz', 'starrail']}).json() == \
            {'theme': 'feiying', 'games': ['starrail', 'zzz'], 'close_after_daily': [], 'run_order': ['endfield', 'starrail', 'zzz'], 'avatar': None}
        assert client.put('/api/preferences', json={'theme': 'plain'}).json() == \
            {'theme': 'plain', 'games': ['starrail', 'zzz'], 'close_after_daily': [], 'run_order': ['endfield', 'starrail', 'zzz'], 'avatar': None}
        assert client.get('/api/preferences').json() == {'theme': 'plain', 'games': ['starrail', 'zzz'], 'close_after_daily': [], 'run_order': ['endfield', 'starrail', 'zzz'], 'avatar': None}
        assert client.put('/api/preferences', json={'games': []}).status_code == 422
        assert client.put('/api/preferences', json={'games': ['genshin']}).status_code == 422
        assert client.put('/api/preferences', json={'theme': 'dark'}).status_code == 422


def test_run_order_is_saved_alone_and_a_config_without_one_keeps_the_default(tmp_path):
    store = Store(tmp_path)
    store.set_setting('preferences', {'theme': 'plain', 'games': ['zzz', 'endfield']})  # saved before v1.0.56
    assert preferences.load(store)['run_order'] == ['endfield', 'starrail', 'zzz']
    assert store.setting('preferences') == {'theme': 'plain', 'games': ['zzz', 'endfield']}  # reading migrates nothing
    saved = preferences.save(store, run_order=['zzz', 'endfield', 'starrail'])
    assert saved['run_order'] == ['zzz', 'endfield', 'starrail']
    assert saved['theme'] == 'plain' and saved['games'] == ['endfield', 'zzz']
    assert preferences.save(store, theme='feiying')['run_order'] == ['zzz', 'endfield', 'starrail']
    assert preferences.load(store)['run_order'] == ['zzz', 'endfield', 'starrail']


def test_run_order_lists_games_it_leaves_out_last_and_refuses_bad_values(tmp_path):
    store = Store(tmp_path)
    assert preferences.save(store, run_order=['zzz'])['run_order'] == ['zzz', 'endfield', 'starrail']
    store.set_setting('preferences', {'run_order': ['starrail', 'genshin', 'starrail']})
    assert preferences.load(store)['run_order'] == ['starrail', 'endfield', 'zzz']
    for bad in (['genshin'], ['zzz', 'zzz']):
        try:
            preferences.save(store, run_order=bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        assert client.put('/api/preferences', json={'run_order': ['zzz', 'starrail', 'endfield']}).json()['run_order'] == ['zzz', 'starrail', 'endfield']
        assert client.get('/api/preferences').json()['run_order'] == ['zzz', 'starrail', 'endfield']
        assert client.put('/api/preferences', json={'run_order': ['genshin']}).status_code == 422
        assert client.put('/api/preferences', json={'run_order': ['zzz', 'zzz']}).status_code == 400


def test_plain_theme_changes_the_helper_name_in_notices(tmp_path):
    store = Store(tmp_path)
    autostart.save_autorun(store, True, ['zzz'])
    preferences.save(store, theme='plain')
    autostart.arm(store, now=0)
    message = store.notifications(after=0)['items'][-1]['message']
    assert '可取消' in message and '绯英' not in message


def test_login_auto_run_leaves_out_games_the_window_no_longer_manages(tmp_path):
    store = Store(tmp_path)
    autostart.save_autorun(store, True, ['endfield', 'zzz'])
    preferences.save(store, games=['starrail', 'zzz'])
    assert autostart.arm(store, now=0)['games'] == ['zzz']
    assert '绝区零' in store.notifications(after=0)['items'][-1]['message']
    autostart.cancel(store)
    preferences.save(store, games=['starrail'])
    assert autostart.arm(store, now=0) is None


def picture(size, kind='PNG'):
    buffer = io.BytesIO()
    image = Image.new('RGB', size, 'white')
    image.paste((200, 30, 30), (size[0] // 2 - 5, 0, size[0] // 2 + 5, size[1]))  # a red stripe down the middle
    image.save(buffer, kind)
    return buffer.getvalue()


def test_custom_avatar_is_cropped_to_a_square_saved_beside_the_data_and_removable(tmp_path):
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        assert client.get('/api/preferences/avatar').status_code == 404
        saved = client.put('/api/preferences/avatar', content=picture((900, 300), 'JPEG'),
                           headers={'Content-Type': 'image/jpeg'}).json()
        assert saved['avatar'] and saved['theme'] == 'feiying'
        assert client.get('/api/preferences').json()['avatar'] == saved['avatar']
        served = client.get('/api/preferences/avatar')
        assert served.status_code == 200 and served.headers['content-type'] == 'image/png'
        with Image.open(io.BytesIO(served.content)) as image:
            assert image.size == (256, 256)
            # The centre square keeps the stripe in the middle and white at the sides.
            assert image.getpixel((128, 128))[0] > 150 and image.getpixel((128, 128))[1] < 100
            assert min(image.getpixel((10, 128))[:3]) > 240
        assert (tmp_path / 'data' / 'plain-avatar.png').is_file()
        # Saving the theme or games keeps the picture; the saved setting never stores it.
        assert client.put('/api/preferences', json={'theme': 'plain'}).json()['avatar'] == saved['avatar']
        assert 'avatar' not in Store(tmp_path / 'data').setting('preferences')
        assert client.delete('/api/preferences/avatar').json()['avatar'] is None
        assert client.get('/api/preferences/avatar').status_code == 404


def test_custom_avatar_refuses_anything_that_is_not_a_picture(tmp_path):
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        for body in (b'', b'not a picture', b'GIF89a broken'):
            answer = client.put('/api/preferences/avatar', content=body)
            assert answer.status_code == 400 and answer.json()['detail']
        tiff = io.BytesIO()
        Image.new('RGB', (10, 10)).save(tiff, 'TIFF')
        assert '只支持' in client.put('/api/preferences/avatar', content=tiff.getvalue()).json()['detail']
        too_big = client.put('/api/preferences/avatar', content=b'0' * (5 * 1024 * 1024 + 1))
        assert too_big.json()['detail'] == '图片不能超过 5 MB'
        assert client.get('/api/preferences').json()['avatar'] is None
