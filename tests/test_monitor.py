import httpx

from game_hub.adapters import MaaEndAdapter


class AliveProcess:
    def poll(self):
        return None


def test_monitor_collects_task_success_from_mxu_state(hub, profile):
    hub.submit(profile["id"])
    run = hub.store.claim()
    root = hub.catalog.root

    def handle(request):
        if request.url.path == "/api/interface":
            return httpx.Response(200, json={"basePath": str(root), "interface": {"name": "MaaEnd"}})
        if request.url.path == "/api/maa/state":
            return httpx.Response(200, json={"instances": {"daily": {"is_running": False,
                "task_run_state": {"overall_status": "Succeeded", "statuses": {"reward": "succeeded"}}}}})
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = MaaEndAdapter(hub.store)._monitor(client, AliveProcess(), root, run, lambda: False)
    assert result[0] == "succeeded"
    assert hub.store.run(run["id"])["items"][0]["status"] == "succeeded"


def test_monitor_cancellation_posts_stop_and_waits_for_idle(hub, profile, monkeypatch):
    hub.submit(profile["id"])
    run = hub.store.claim()
    root = hub.catalog.root
    stopped = False
    monkeypatch.setattr("game_hub.adapters.time.sleep", lambda _: None)

    def handle(request):
        nonlocal stopped
        if request.url.path == "/api/interface":
            return httpx.Response(200, json={"basePath": str(root), "interface": {"name": "MaaEnd"}})
        if request.url.path.endswith("/tasks/stop"):
            stopped = True
            return httpx.Response(200, json={"ok": True})
        if request.url.path == "/api/maa/state":
            return httpx.Response(200, json={"instances": {"daily": {"is_running": not stopped,
                "task_run_state": {"overall_status": "Running", "statuses": {"reward": "running"}}}}})
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = MaaEndAdapter(hub.store)._monitor(client, AliveProcess(), root, run, lambda: True)
    assert stopped
    assert result[0] == "cancelled"


def test_queue_dispatch_rechecks_saved_options(hub, profile):
    hub.submit(profile["id"])
    run = hub.store.claim()
    # Disable after submission; an already queued request must not execute it.
    hub.catalog.save("daily", 60, False)
    try:
        MaaEndAdapter(hub.store).execute(run, lambda: False)
    except ValueError as exc:
        assert "停用" in str(exc)
    else:
        raise AssertionError("Disabled profile must never launch the tool")
