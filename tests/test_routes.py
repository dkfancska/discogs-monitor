"""Тесты роутов single-user витрины."""

from tests.conftest import seed_release, seed_wantlist  # noqa: F401


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok"}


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


def test_year_stats_renders(client, app):
    with app.app_context():
        seed_release(discogs_id=1, year_added=2024, artist="A")
        seed_release(discogs_id=2, year_added=2024, artist="B")
    resp = client.get("/year/2024")
    assert resp.status_code == 200


def test_year_stats_all_time(client, app):
    with app.app_context():
        seed_release(discogs_id=1, year_added=2023)
        seed_release(discogs_id=2, year_added=2024)
    resp = client.get("/year/0")
    assert resp.status_code == 200


def test_year_stats_empty_redirects(client):
    resp = client.get("/year/1999")
    assert resp.status_code in (302, 303)


def test_index_shows_counters(client, app):
    with app.app_context():
        seed_release(discogs_id=1, artist="A", genres='["Rock"]')
        seed_release(discogs_id=2, artist="B", genres='["Jazz"]')
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "stat-records" in body
    assert ">2<" in body


def test_index_empty_state_hint(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "sync-empty" in resp.get_data(as_text=True)


def test_years_lists_years(client, app):
    with app.app_context():
        seed_release(discogs_id=1, year_added=2023)
        seed_release(discogs_id=2, year_added=2024)
        seed_release(discogs_id=3, year_added=2024)
    resp = client.get("/years")
    assert resp.status_code == 200
    body = resp.get_data(as_text=True)
    assert "/year/2024" in body
    assert "/year/2023" in body
    assert "/year/0" in body


def test_wishlist_renders(client, app):
    with app.app_context():
        seed_wantlist(discogs_id=10, title="W1")
    resp = client.get("/wishlist")
    assert resp.status_code == 200


def test_wishlist_empty_state(client):
    resp = client.get("/wishlist")
    assert resp.status_code == 200
    assert "sync-empty" in resp.get_data(as_text=True)


def test_wishlist_data_api(client, app):
    with app.app_context():
        seed_wantlist(discogs_id=11)
    resp = client.get("/api/wishlist/data")
    assert resp.status_code == 200
    assert resp.get_json()["total_count"] == 1


def test_compare_renders(client, app):
    with app.app_context():
        seed_release(discogs_id=1, year_added=2024)
    resp = client.get("/compare")
    assert resp.status_code == 200


def test_navbar_has_tabs(client):
    body = client.get("/").get_data(as_text=True)
    assert "/years" in body
    assert "/wishlist" in body
    assert "/playlists" in body
    assert 'id="navSyncBtn"' in body


def test_wsgi_exposes_app(monkeypatch):
    monkeypatch.setenv("DISABLE_HUEY_WORKER", "1")
    import wsgi

    assert wsgi.app is not None
    assert hasattr(wsgi.app, "wsgi_app")


def test_wishlist_groups_by_master(client, app):
    from datetime import datetime

    from models import MasterRelease, Release, WantlistItem, db

    with app.app_context():
        master = MasterRelease(discogs_master_id=777, title="M", artist="MA", year=2001)
        db.session.add(master)
        db.session.flush()
        rel = Release(
            discogs_id=70,
            title="M",
            artist="MA",
            cover_url="https://example.com/c.jpg",
            genres='["Rock"]',
            label="L",
            master_release_id=master.id,
        )
        db.session.add(rel)
        db.session.flush()
        db.session.add(
            WantlistItem(username="testowner", release_id=rel.id, date_added=datetime(2024, 1, 1))
        )
        db.session.commit()

    resp = client.get("/wishlist")
    assert resp.status_code == 200
    assert "/wishlist/master/" in resp.get_data(as_text=True)
