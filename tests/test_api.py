import json

from fastapi.testclient import TestClient

from game_hub.app import create_app


def client_for(hub):
    return TestClient(create_app(hub.store.directory, start_worker=False))


def test_entry_document_does_not_cache_an_old_release(hub):
    with client_for(hub) as client:
        response=client.get('/?desktop_session=fixture')
        assert response.status_code==200
        assert response.headers['cache-control']=='no-store'


def test_http_task_lifecycle(hub):
    with client_for(hub) as client:
        profile = client.post("/api/profiles", json={"instance_id": "daily", "timeout_seconds": 60}).json()
        response = client.post("/api/runs", json={"profile_id": profile["id"], "request_key": "http-test"})
        assert response.status_code == 200
        run_id = response.json()["run"]["id"]
        assert "snapshot" not in response.json()["run"]
        assert client.get(f"/api/runs/{run_id}").json()["status"] == "queued"
        assert client.post(f"/api/runs/{run_id}/cancel").json()["status"] == "cancelled"
        assert client.get("/api/runs/missing").status_code == 404


def test_untrusted_browser_origins_and_hosts_rejected(hub):
    with client_for(hub) as client:
        assert client.post("/api/runs", headers={"Origin": "https://evil.example"}, json={}).status_code == 403
        assert client.get("/api/overview", headers={"Host": "evil.example"}).status_code == 400
        assert client.get("/api/overview", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403


def test_mcp_initialize_and_list_tools(hub):
    with client_for(hub) as client:
        headers = {"Accept": "application/json, text/event-stream"}
        response = client.post("/mcp/", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}})
        # MCP's own DNS-rebinding protection accepts loopback hosts, not testserver.
        if response.status_code == 421:
            headers["Host"] = "127.0.0.1:17321"
            response = client.post("/mcp/", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}})
        assert response.status_code == 200, response.text
        response = client.post("/mcp/", headers=headers, json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        assert response.status_code == 200, response.text
        names = {tool["name"] for tool in response.json()["result"]["tools"]}
        assert {"list_games", "submit_daily", "get_run", "cancel_run", "get_run_logs"} <= names


def test_bad_parameters_and_resume_confirmation(hub):
    with client_for(hub) as client:
        assert client.post("/api/profiles", json={"instance_id": "daily", "timeout_seconds": 0}).status_code == 422
        assert client.post("/api/queue/resume", json={"checked_tools_stopped": False}).status_code == 400
        assert client.post("/api/queue/resume", json={"checked_tools_stopped": True}).status_code == 200


def test_mcp_and_rest_share_the_same_tasks(hub, profile):
    with client_for(hub) as client:
        headers = {"Accept": "application/json, text/event-stream", "Host": "127.0.0.1:17321"}

        def call(name, arguments):
            response = client.post("/mcp/", headers=headers, json={"jsonrpc": "2.0", "id": 1,
                "method": "tools/call", "params": {"name": name, "arguments": arguments}})
            assert response.status_code == 200, response.text
            result = response.json()["result"]
            assert not result.get("isError"), result
            return result.get("structuredContent") or json.loads(result["content"][0]["text"])

        submitted = call("submit_daily", {"profile_id": profile["id"], "request_key": "mcp-request"})
        run_id = submitted["run"]["id"]
        assert client.get(f"/api/runs/{run_id}").json()["status"] == "queued"
        assert call("get_run", {"run_id": run_id})["status"] == "queued"
        assert call("cancel_run", {"run_id": run_id})["status"] == "cancelled"
        assert client.get(f"/api/runs/{run_id}").json()["status"] == "cancelled"
