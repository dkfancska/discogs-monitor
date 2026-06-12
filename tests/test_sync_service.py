"""Тесты последовательного pipeline синхронизации."""

import json
from unittest.mock import patch


def test_run_full_sync_order_and_status(app):
    """Шаги вызываются по порядку; пишутся last_synced и sync_status=done."""
    import sync_service
    from models import CachedResult

    calls = []

    with (
        patch.object(sync_service, "_step_collection", lambda owner: calls.append("collection")),
        patch.object(sync_service, "_step_wantlist", lambda owner: calls.append("wantlist")),
        patch.object(sync_service, "_step_prices", lambda owner: calls.append("prices")),
        patch.object(sync_service, "_step_countries", lambda owner: calls.append("countries")),
        patch.object(sync_service, "_step_covers_colors", lambda owner: calls.append("covers")),
    ):
        sync_service.run_full_sync(app)

    assert calls == ["collection", "wantlist", "prices", "countries", "covers"]

    with app.app_context():
        last = CachedResult.query.filter_by(username="__sync__", year=0, key="last_synced").first()
        status = CachedResult.query.filter_by(
            username="__sync__", year=0, key="sync_status"
        ).first()
        assert last is not None
        assert json.loads(status.value)["state"] == "done"


def test_run_full_sync_step_error_does_not_abort(app):
    """Падение одного шага не валит остальные; финальный статус done."""
    import sync_service
    from models import CachedResult

    calls = []

    def boom(owner):
        raise RuntimeError("API down")

    with (
        patch.object(sync_service, "_step_collection", boom),
        patch.object(sync_service, "_step_wantlist", lambda owner: calls.append("wantlist")),
        patch.object(sync_service, "_step_prices", lambda owner: calls.append("prices")),
        patch.object(sync_service, "_step_countries", lambda owner: calls.append("countries")),
        patch.object(sync_service, "_step_covers_colors", lambda owner: calls.append("covers")),
    ):
        sync_service.run_full_sync(app)

    assert calls == ["wantlist", "prices", "countries", "covers"]
    with app.app_context():
        status = CachedResult.query.filter_by(
            username="__sync__", year=0, key="sync_status"
        ).first()
        assert json.loads(status.value)["state"] == "done"


def test_run_full_sync_guard_skips_when_running(app):
    """Если sync_status=running и свежий — повторный запуск пропускается."""
    import sync_service

    with app.app_context():
        sync_service._set_status("running", "collection")

    called = []
    with patch.object(sync_service, "_step_collection", lambda owner: called.append("c")):
        sync_service.run_full_sync(app)
    assert called == []


def test_run_full_sync_proceeds_when_running_is_stale(app):
    """Если 'running' протух (старше _STALE_SECONDS) — синк всё равно запускается."""
    from datetime import datetime, timedelta, timezone

    import sync_service
    from models import CachedResult, db

    with app.app_context():
        old_ts = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
        db.session.add(
            CachedResult(
                username="__sync__",
                year=0,
                key="sync_status",
                value=json.dumps({"state": "running", "step": "collection", "ts": old_ts}),
            )
        )
        db.session.commit()

    called = []
    with (
        patch.object(sync_service, "_step_collection", lambda owner: called.append("c")),
        patch.object(sync_service, "_step_wantlist", lambda owner: None),
        patch.object(sync_service, "_step_prices", lambda owner: None),
        patch.object(sync_service, "_step_countries", lambda owner: None),
        patch.object(sync_service, "_step_covers_colors", lambda owner: None),
    ):
        sync_service.run_full_sync(app)

    assert called == ["c"]


def test_cli_sync_all_invokes_pipeline(app):
    """Команда `flask sync-all` вызывает run_full_sync."""
    from unittest.mock import patch

    runner = app.test_cli_runner()
    with patch("sync_service.run_full_sync") as mock_run:
        result = runner.invoke(args=["sync-all"])
    assert result.exit_code == 0
    assert mock_run.called
