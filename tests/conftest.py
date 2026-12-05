import json

import pytest

from game_hub.catalog import Catalog
from game_hub.service import Hub
from game_hub.store import Store


@pytest.fixture
def hub(tmp_path):
    root = tmp_path / "MaaEnd"
    (root / "config").mkdir(parents=True)
    (root / "locales" / "interface").mkdir(parents=True)
    (root / "MaaEnd.exe").touch()
    (root / "interface.json").write_text(json.dumps({"name": "MaaEnd", "version": "vtest", "import": []}), encoding="utf-8")
    (root / "locales" / "interface" / "zh_cn.json").write_text("{}", encoding="utf-8")
    config = {"instances": [
        {"id": "daily", "name": "全套日常", "controllerName": "Win32-Front", "tasks": [
            {"id": "reward", "taskName": "DailyRewards", "enabled": True, "optionValues": {"medicine": False}},
            {"id": "disabled", "taskName": "Skipped", "enabled": False}]},
        {"id": "quick", "name": "快速日常", "controllerName": "Win32-Front", "tasks": [
            {"id": "reward2", "taskName": "DailyRewards", "enabled": True}]},
        {"id": "adb", "name": "安卓", "controllerName": "ADB", "tasks": []}],
        "settings": {"webServerEnabled": True, "webServerPort": 12701}}
    (root / "config" / "mxu-MaaEnd.json").write_text(json.dumps(config), encoding="utf-8")
    store = Store(tmp_path / "data")
    store.set_setting("maaend_path", str(root))
    store.set_setting("starrail_path", str(tmp_path / "starrail-fixture"))
    store.set_setting("zzz_path", str(tmp_path / "zzz-fixture"))
    return Hub(store)


@pytest.fixture
def profile(hub):
    return hub.catalog.save("daily", 60, True)


@pytest.fixture(autouse=True)
def no_user_decision_wait(monkeypatch):
    # Fixture runs have no user at the platform: a failed item takes the timeout path immediately.
    monkeypatch.setattr("game_hub.native.adapter.DECISION_WAIT_SECONDS", 0)
