"""Тесты роутов single-user витрины."""

from tests.conftest import seed_release, seed_wantlist  # noqa: F401


def test_owner_in_config(app):
    assert app.config["OWNER_USERNAME"] == "testowner"


def test_index_empty_state(client):
    """Пустой кеш → empty-state с подсказкой про синхронизацию."""
    resp = client.get("/")
    assert resp.status_code == 200
