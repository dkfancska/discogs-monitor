"""Регрессия: миграции должны собирать схему БД с нуля (свежий деплой).

До фикса начальная миграция была автоген-дифом против старой БД и на пустой
базе падала с `no such index: ix_achievements_username`.
"""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_migrations_bootstrap_fresh_db(tmp_path):
    db_path = tmp_path / "fresh.db"
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite:///{db_path}",
        "FLASK_APP": "app",
        "DISABLE_HUEY_WORKER": "1",
    }
    result = subprocess.run(
        [sys.executable, "-m", "flask", "db", "upgrade"],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"flask db upgrade на пустой БД упал:\n{result.stderr}"
    assert db_path.exists()

    tables = {
        row[0]
        for row in sqlite3.connect(db_path).execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    expected = {
        "master_releases",
        "releases",
        "user_releases",
        "wantlist_items",
        "spotify_playlists",
        "playlist_masters",
        "release_images",
        "cached_results",
    }
    assert expected <= tables, f"не созданы таблицы: {expected - tables}"
