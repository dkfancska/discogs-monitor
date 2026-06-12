"""Тесты роутов single-user витрины."""

from tests.conftest import seed_release, seed_wantlist  # noqa: F401


def test_owner_in_config(app):
    assert app.config["OWNER_USERNAME"] == "testowner"


def test_index_empty_state(client):
    """Пустой кеш → empty-state с подсказкой про синхронизацию."""
    resp = client.get("/")
    assert resp.status_code == 200


def test_sync_status_idle(client):
    resp = client.get("/api/sync/status")
    assert resp.status_code == 200
    assert resp.get_json()["state"] == "idle"


def test_sync_start_enqueues(client):
    from unittest.mock import patch

    with patch("tasks.trigger_full_sync") as mock_task:
        resp = client.post("/api/sync")
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "started"
    assert mock_task.called
