from concurrent.futures import ThreadPoolExecutor

import pytest

from game_hub.store import Conflict, Store
from game_hub.worker import execute_one


def test_concurrent_duplicate_submissions_create_one_run(hub, profile):
    with ThreadPoolExecutor(max_workers=8) as pool:
        runs = list(pool.map(lambda i: hub.submit(profile["id"], f"request-{i}"), range(16)))
    assert len({result["run"]["id"] for result in runs}) == 1
    assert len(hub.store.runs()) == 1
    assert sum(not item["deduplicated"] for item in runs) == 1


def test_queue_claims_only_one_game_at_a_time(hub, profile):
    other = hub.catalog.save("quick", 60, True)
    first = hub.submit(profile["id"])["run"]
    second = hub.submit(other["id"])["run"]
    assert hub.store.claim()["id"] == first["id"]
    assert hub.store.claim() is None
    hub.store.finish(first["id"], "succeeded", "done")
    assert hub.store.claim()["id"] == second["id"]


def test_cancel_queued_does_not_dispatch(hub, profile):
    run = hub.submit(profile["id"])["run"]
    assert hub.store.cancel(run["id"])["status"] == "cancelled"
    assert hub.store.claim() is None


def test_running_cancellation_waits_for_adapter_confirmation(hub, profile):
    run = hub.submit(profile["id"])["run"]
    claimed = hub.store.claim()
    assert hub.store.cancel(run["id"])["status"] == "cancelling"

    class CancelAdapter:
        def execute(self, run, stopping):
            assert stopping()
            return "cancelled", "stop acknowledged"

    execute_one(hub.store, CancelAdapter(), claimed, lambda: hub.store.run(run["id"])["status"] == "cancelling")
    assert hub.store.run(run["id"])["status"] == "cancelled"


def test_recovery_does_not_replay_interrupted_task(hub, profile):
    first = hub.submit(profile["id"])["run"]
    hub.store.claim()
    # New store represents a platform restart, with data preserved on disk.
    restarted = Store(hub.store.directory)
    restarted.recover()
    assert restarted.run(first["id"])["status"] == "unknown"
    assert restarted.setting("queue_hold")
    second = hub.submit(profile["id"])["run"]
    assert second["id"] != first["id"]
    assert restarted.claim() is None
    restarted.resume()
    assert restarted.claim()["id"] == second["id"]


def test_worker_exception_pauses_queue(hub, profile):
    run = hub.submit(profile["id"])["run"]

    class BrokenAdapter:
        def execute(self, run, stopping):
            raise RuntimeError("unavailable")

    execute_one(hub.store, BrokenAdapter(), hub.store.claim(), lambda: False)
    assert hub.store.run(run["id"])["status"] == "unknown"
    assert hub.store.setting("queue_hold")


def test_idempotency_survives_terminal_state(hub, profile):
    first = hub.submit(profile["id"], "same")["run"]
    hub.store.finish(first["id"], "succeeded", "done")
    assert hub.submit(profile["id"], "same")["run"]["id"] == first["id"]
    other = hub.catalog.save("quick", 60, True)
    with pytest.raises(Conflict):
        hub.submit(other["id"], "same")


def test_event_cursor_returns_only_new_events(hub, profile):
    run = hub.submit(profile["id"])["run"]
    cursor = hub.store.events(run["id"])[-1]["seq"]
    hub.store.event(run["id"], "new event")
    assert [event["message"] for event in hub.store.events(run["id"], cursor)] == ["new event"]


def test_deduplicated_alias_stays_idempotent_after_completion(hub, profile):
    first = hub.submit(profile["id"], "original")["run"]
    assert hub.submit(profile["id"], "alias")["run"]["id"] == first["id"]
    hub.store.finish(first["id"], "succeeded", "done")
    assert hub.submit(profile["id"], "alias")["run"]["id"] == first["id"]
