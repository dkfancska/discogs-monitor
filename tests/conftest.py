"""Фикстуры pytest: приложение, клиент, сид коллекции/wantlist."""

from datetime import datetime

import pytest

from config import Config


@pytest.fixture
def app(tmp_path):
    from app import create_app
    from models import db

    cfg = type(
        "_TestConfig",
        (Config,),
        {
            "TESTING": True,
            "OWNER_USERNAME": "testowner",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path}/test.db",
        },
    )
    application = create_app(cfg)
    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def seed_release(
    *,
    discogs_id,
    title="Album",
    artist="Artist",
    year_added=2024,
    month=6,
    day_of_week=5,
    release_year=2000,
    genres='["Rock"]',
    label="Label",
    country="US",
    cover_url="https://example.com/c.jpg",
    owner="testowner",
    master_year=None,
):
    """Создаёт MasterRelease+Release+UserRelease для owner. Вызывать внутри app_context."""
    from models import MasterRelease, Release, UserRelease, db

    master = MasterRelease(
        discogs_master_id=discogs_id + 100000,
        title=title,
        artist=artist,
        year=master_year,
    )
    db.session.add(master)
    db.session.flush()
    release = Release(
        discogs_id=discogs_id,
        title=title,
        artist=artist,
        release_year=release_year,
        genres=genres,
        label=label,
        format_type="Vinyl",
        country=country,
        community_have=100,
        cover_url=cover_url,
        master_release_id=master.id,
    )
    db.session.add(release)
    db.session.flush()
    ur = UserRelease(
        username=owner,
        release_id=release.id,
        date_added=datetime(year_added, month, 15),
        year_added=year_added,
        month_added=month,
        day_of_week_added=day_of_week,
    )
    db.session.add(ur)
    db.session.commit()
    return release


def seed_wantlist(*, discogs_id, title="Want", artist="WantArtist", owner="testowner"):
    """Создаёт Release+WantlistItem для owner. Вызывать внутри app_context."""
    from models import Release, WantlistItem, db

    release = Release(
        discogs_id=discogs_id,
        title=title,
        artist=artist,
        cover_url="https://example.com/w.jpg",
        genres='["Jazz"]',
        label="WL",
    )
    db.session.add(release)
    db.session.flush()
    wi = WantlistItem(
        username=owner,
        release_id=release.id,
        date_added=datetime(2024, 1, 1),
    )
    db.session.add(wi)
    db.session.commit()
    return wi
