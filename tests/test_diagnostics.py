"""Bug-report export: recent runs, evidence and logs, with UID/account/user name removed."""
import json
import os
import zipfile

import cv2
import numpy as np

from game_hub import diagnostics
from game_hub.store import Store


def seeded(tmp_path, monkeypatch, game='zzz'):
    monkeypatch.setenv('USERNAME', 'Alice')
    data = tmp_path / 'data'
    store = Store(data)
    run = {'id': 'a' * 32, 'game': game, 'profile_name': '我的日常', 'status': 'needs_attention',
           'created_at': '2026-10-27T05:00:00+00:00', 'started_at': None, 'finished_at': None,
           'message': '游戏未进入可操作画面', 'items': []}
    monkeypatch.setattr(store, 'runs', lambda limit: [run])
    monkeypatch.setattr(store, 'events', lambda run_id, after, limit: [
        {'timestamp': 't', 'level': 'warning', 'message': '路径 C:\\Users\\Alice\\Games UID:16384275 账号 138****0000'}])
    evidence = data / 'native-runs' / run['id']
    evidence.mkdir(parents=True)
    image = np.full((1080, 1920, 3), 200, np.uint8)
    cv2.imwrite(str(evidence / 'attention.png'), image)
    # OCR split the label from the number, exactly as on the live ZZZ frame.
    (evidence / 'attention.json').write_text(json.dumps([
        {'text': 'UID:', 'box': [1784, 1060, 34, 16], 'score': .99},
        {'text': '16384275', 'box': [1816, 1058, 78, 20], 'score': .99},
        {'text': '13394721', 'box': [1428, 35, 90, 20], 'score': .99}]), encoding='utf-8')
    (data / 'desktop.log').write_text('start C:\\Users\\Alice\\x UID: 104857632\n', encoding='utf-8')
    (data / 'hub.sqlite3').touch()
    return store, data


def test_export_removes_account_data_and_keeps_evidence(tmp_path, monkeypatch):
    store, data = seeded(tmp_path, monkeypatch)
    archive = diagnostics.export(store, data, tmp_path / 'out')
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        assert 'info.json' in names and 'desktop.log' in names
        assert not any(n.endswith('.sqlite3') for n in names)
        text = '\n'.join(zf.read(n).decode('utf-8', 'replace') for n in names if n.endswith(('.json', '.txt', '.log')))
        for secret in ('16384275', '104857632', '138****0000', 'Alice'):
            assert secret not in text
        assert '13394721' in text                      # in-game numbers are not account data
        picture = next(n for n in names if n.endswith('attention.png'))
        frame = cv2.imdecode(np.frombuffer(zf.read(picture), np.uint8), cv2.IMREAD_COLOR)
        assert frame.shape == (1080, 1920, 3)          # the stop frame stays full resolution
        assert (frame[1062:1076, 1820:1890] == 0).all()   # UID number blacked out
        assert (frame[40:50, 1430:1510] == 200).all()     # unrelated text untouched


def test_a_multi_account_stop_frame_survives_later_screenshots(tmp_path, monkeypatch):
    store, data = seeded(tmp_path, monkeypatch)
    evidence = data / 'native-runs' / ('a' * 32)
    image = np.full((1080, 1920, 3), 200, np.uint8)
    cv2.imwrite(str(evidence / 'acct1-attention.png'), image)
    cv2.imwrite(str(evidence / 'acct2-attention-294fff10-power.png'), image)
    for index in range(diagnostics.SCREENSHOTS_PER_RUN + 1):
        path = evidence / f'acct2-daily-{index}.png'
        cv2.imwrite(str(path), image)
        os.utime(path, (2_000_000_000 + index, 2_000_000_000 + index))
    with zipfile.ZipFile(diagnostics.export(store, data, tmp_path / 'out')) as zf:
        names = zf.namelist()
    assert any(n.endswith('acct1-attention.png') for n in names)
    assert any(n.endswith('acct2-attention-294fff10-power.png') for n in names)
    assert not any(n.endswith('acct2-daily-0.jpg') for n in names)


def test_export_includes_the_scrubbed_window_connection_log(tmp_path, monkeypatch):
    store, data = seeded(tmp_path, monkeypatch)
    debug = data / 'native-runs' / ('a' * 32) / 'debug'
    debug.mkdir()
    (debug / 'maafw.log').write_text('[ERR] CreateForWindow GraphicsCaptureItem failed C:\\Users\\Alice\\x\n',
                                     encoding='utf-8')
    with zipfile.ZipFile(diagnostics.export(store, data, tmp_path / 'out')) as zf:
        log = zf.read(next(n for n in zf.namelist() if n.endswith('maafw.log'))).decode('utf-8')
    assert 'CreateForWindow GraphicsCaptureItem failed' in log and 'Alice' not in log


def test_uid_after_a_separate_label_is_found_anywhere():
    words = [{'text': 'UID：', 'box': [300, 500, 40, 20]}, {'text': '123456789', 'box': [345, 500, 90, 20]},
             {'text': '987654321', 'box': [800, 500, 90, 20]}]
    hidden = [w['text'] for w in diagnostics.sensitive_words(words, 'starrail')]
    assert hidden == ['UID：', '123456789']


def test_api_exports_and_reveals(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from game_hub.app import create_app
    revealed = []
    monkeypatch.setattr(diagnostics, 'desktop_folder', lambda: tmp_path / 'desk')
    monkeypatch.setattr(diagnostics, 'reveal', lambda path: revealed.append(path))
    with TestClient(create_app(tmp_path / 'data', start_worker=False)) as client:
        response = client.post('/api/diagnostics')
    assert response.status_code == 200
    path = response.json()['path']
    assert path.startswith(str(tmp_path / 'desk')) and path.endswith('.zip') and revealed
