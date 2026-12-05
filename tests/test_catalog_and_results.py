import json

import pytest

from game_hub.adapters import classify_result, update_items
from game_hub.catalog import read_json
from game_hub.redact import redact
from game_hub.store import Conflict


def test_config_change_requires_review(hub, profile):
    path = hub.catalog.root / "config" / "mxu-MaaEnd.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    config["instances"][0]["tasks"][0]["optionValues"]["medicine"] = True
    path.write_text(json.dumps(config), encoding="utf-8")
    with pytest.raises(Conflict, match="变化"):
        hub.submit(profile["id"])
    updated = hub.catalog.save("daily", 60, True)
    assert hub.submit(updated["id"])["run"]["status"] == "queued"


def test_disabled_profile_and_non_pc_instance_rejected(hub, profile):
    hub.catalog.save("daily", 60, False)
    with pytest.raises(ValueError, match="停用"):
        hub.submit(profile["id"])
    with pytest.raises(ValueError, match="PC"):
        hub.catalog.save("adb", 60, True)


def test_disabled_tasks_not_counted_and_options_not_exposed(hub, profile):
    assert len(profile["tasks"]) == 1
    assert "optionValues" not in json.dumps(hub.overview())


def test_tool_success_requires_all_expected_tasks(hub, profile):
    items = [{**task, "status": "pending"} for task in profile["tasks"]]
    state = {"is_running": False, "task_run_state": {"overall_status": "Succeeded", "statuses": {}}}
    assert classify_result(items, state)[0] == "unknown"
    state["task_run_state"]["statuses"] = {"reward": "succeeded"}
    latest = update_items(items, state)
    assert classify_result(latest, state)[0] == "succeeded"
    state["is_running"] = True
    assert classify_result(latest, state) is None


def test_redacts_common_secrets_and_account_identifiers():
    output = redact('token=abc password:secret Bearer abc.def 13812345678 test@example.com')
    for secret in ("=abc", ":secret", "abc.def", "13812345678", "test@example.com"):
        assert secret not in output


def test_maa_resource_declarations_allow_comments_and_trailing_commas(tmp_path):
    path = tmp_path / "task.json"
    path.write_text('{\n // Maa resource comment\n "task": [{"name":"test",}],\n}', encoding="utf-8")
    assert read_json(path) == {"task": [{"name": "test"}]}
