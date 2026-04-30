"""рефакторинг: унификация релизов через master_releases

Revision ID: 8789b2126421
Revises: 48eada6189ff
Create Date: 2026-02-21 13:36:24.371000

"""

import json

import sqlalchemy as sa
from alembic import op
from sqlalchemy.sql import text

# revision identifiers, used by Alembic.
revision = "8789b2126421"
down_revision = "48eada6189ff"
branch_labels = None
depends_on = None


def data_migration(conn):
    """Мигрируем данные из старых таблиц в новые."""
    # 1. SpotifyAlbum → MasterRelease
    albums = conn.execute(
        text(
            "SELECT id, spotify_album_id, name, artist, release_year, image_url, album_type, total_tracks "
            "FROM spotify_albums"
        )
    ).fetchall()

    album_id_to_master_id = {}
    for row in albums:
        # Ищем существующий MasterRelease по spotify_album_id
        existing = conn.execute(
            text("SELECT id FROM master_releases WHERE spotify_album_id = :sid"),
            {"sid": row.spotify_album_id},
        ).fetchone()

        if existing:
            master_id = existing.id
        else:
            conn.execute(
                text(
                    "INSERT INTO master_releases "
                    "(spotify_album_id, title, artist, year, image_url, album_type, total_tracks) "
                    "VALUES (:sid, :title, :artist, :year, :image_url, :album_type, :total_tracks)"
                ),
                {
                    "sid": row.spotify_album_id,
                    "title": row.name,
                    "artist": row.artist,
                    "year": row.release_year,
                    "image_url": row.image_url,
                    "album_type": row.album_type,
                    "total_tracks": row.total_tracks,
                },
            )
            master_id = conn.execute(text("SELECT last_insert_rowid()")).scalar()

        album_id_to_master_id[row.id] = master_id

    # 2. PlaylistAlbum → PlaylistMaster
    playlist_albums = conn.execute(
        text("SELECT playlist_id, album_id, track_names FROM playlist_albums")
    ).fetchall()

    for pa in playlist_albums:
        master_id = album_id_to_master_id.get(pa.album_id)
        if master_id is None:
            continue
        existing = conn.execute(
            text(
                "SELECT id FROM playlist_masters WHERE playlist_id = :pid AND master_release_id = :mid"
            ),
            {"pid": pa.playlist_id, "mid": master_id},
        ).fetchone()
        if not existing:
            conn.execute(
                text(
                    "INSERT INTO playlist_masters (playlist_id, master_release_id, track_names) "
                    "VALUES (:pid, :mid, :tracks)"
                ),
                {"pid": pa.playlist_id, "mid": master_id, "tracks": pa.track_names},
            )

    # 3. VinylSearchResult → Release + ReleaseImage
    vinyl_results = conn.execute(
        text(
            "SELECT id, album_id, discogs_id, discogs_url, title, format_description, "
            "label, country, year, lowest_price, num_for_sale, cover_url, images_json "
            "FROM vinyl_search_results"
        )
    ).fetchall()

    for vr in vinyl_results:
        master_id = album_id_to_master_id.get(vr.album_id)
        if master_id is None:
            continue

        # Ищем артиста по master_id
        master_row = conn.execute(
            text("SELECT artist, title FROM master_releases WHERE id = :mid"), {"mid": master_id}
        ).fetchone()
        artist = master_row.artist if master_row else ""
        title = vr.title or (master_row.title if master_row else "")

        release_id = None
        if vr.discogs_id:
            # Обновляем существующий Release или создаём новый
            existing_release = conn.execute(
                text("SELECT id FROM releases WHERE discogs_id = :did"), {"did": vr.discogs_id}
            ).fetchone()

            if existing_release:
                release_id = existing_release.id
                conn.execute(
                    text("UPDATE releases SET master_release_id = :mid WHERE id = :rid"),
                    {"mid": master_id, "rid": release_id},
                )
            else:
                conn.execute(
                    text(
                        "INSERT INTO releases "
                        "(discogs_id, discogs_url, title, artist, release_year, "
                        "format_description, label, country, lowest_price, num_for_sale, "
                        "cover_url, master_release_id) "
                        "VALUES (:did, :durl, :title, :artist, :year, :fmt, :label, :country, "
                        ":price, :nfs, :cover, :mid)"
                    ),
                    {
                        "did": vr.discogs_id,
                        "durl": vr.discogs_url,
                        "title": title,
                        "artist": artist,
                        "year": vr.year,
                        "fmt": vr.format_description,
                        "label": vr.label,
                        "country": vr.country,
                        "price": vr.lowest_price,
                        "nfs": vr.num_for_sale,
                        "cover": vr.cover_url,
                        "mid": master_id,
                    },
                )
                release_id = conn.execute(text("SELECT last_insert_rowid()")).scalar()
        else:
            # Нет discogs_id — создаём Release без него
            conn.execute(
                text(
                    "INSERT INTO releases "
                    "(title, artist, release_year, format_description, label, country, "
                    "lowest_price, num_for_sale, cover_url, master_release_id) "
                    "VALUES (:title, :artist, :year, :fmt, :label, :country, "
                    ":price, :nfs, :cover, :mid)"
                ),
                {
                    "title": title,
                    "artist": artist,
                    "year": vr.year,
                    "fmt": vr.format_description,
                    "label": vr.label,
                    "country": vr.country,
                    "price": vr.lowest_price,
                    "nfs": vr.num_for_sale,
                    "cover": vr.cover_url,
                    "mid": master_id,
                },
            )
            release_id = conn.execute(text("SELECT last_insert_rowid()")).scalar()

        # Мигрируем изображения из images_json → release_images
        if release_id and vr.images_json:
            try:
                images = json.loads(vr.images_json)
                for pos, img_url in enumerate(images):
                    conn.execute(
                        text(
                            "INSERT OR IGNORE INTO release_images (release_id, image_url, position) "
                            "VALUES (:rid, :url, :pos)"
                        ),
                        {"rid": release_id, "url": img_url, "pos": pos},
                    )
            except (json.JSONDecodeError, TypeError):
                pass


def _table_exists(conn, table_name):
    result = conn.execute(
        text("SELECT name FROM sqlite_master WHERE type='table' AND name=:name"),
        {"name": table_name},
    ).fetchone()
    return result is not None


def _column_exists(conn, table_name, column_name):
    rows = conn.execute(text(f"PRAGMA table_info({table_name})")).fetchall()
    return any(row[1] == column_name for row in rows)


def upgrade():
    conn = op.get_bind()

    # Создаём новую таблицу только если её ещё нет
    if not _table_exists(conn, "playlist_masters"):
        op.create_table(
            "playlist_masters",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("playlist_id", sa.Integer(), nullable=False),
            sa.Column("master_release_id", sa.Integer(), nullable=False),
            sa.Column("track_names", sa.Text(), nullable=True),
            sa.ForeignKeyConstraint(
                ["master_release_id"],
                ["master_releases.id"],
            ),
            sa.ForeignKeyConstraint(
                ["playlist_id"],
                ["spotify_playlists.id"],
            ),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("playlist_id", "master_release_id", name="uq_playlist_master"),
        )

    # Добавляем новые колонки (batch_alter пересоздаёт таблицу — всегда безопасно)
    with op.batch_alter_table("master_releases", schema=None) as batch_op:
        if not _column_exists(conn, "master_releases", "spotify_album_id"):
            batch_op.add_column(sa.Column("spotify_album_id", sa.String(length=100), nullable=True))
        if not _column_exists(conn, "master_releases", "image_url"):
            batch_op.add_column(sa.Column("image_url", sa.String(length=1000), nullable=True))
        if not _column_exists(conn, "master_releases", "album_type"):
            batch_op.add_column(sa.Column("album_type", sa.String(length=50), nullable=True))
        if not _column_exists(conn, "master_releases", "total_tracks"):
            batch_op.add_column(sa.Column("total_tracks", sa.Integer(), nullable=True))
        batch_op.alter_column("discogs_master_id", existing_type=sa.INTEGER(), nullable=True)
        batch_op.create_index(
            batch_op.f("ix_master_releases_spotify_album_id"), ["spotify_album_id"], unique=True
        )

    with op.batch_alter_table("releases", schema=None) as batch_op:
        if not _column_exists(conn, "releases", "discogs_url"):
            batch_op.add_column(sa.Column("discogs_url", sa.String(length=1000), nullable=True))
        batch_op.alter_column("discogs_id", existing_type=sa.INTEGER(), nullable=True)
        if _column_exists(conn, "releases", "condition_stats"):
            batch_op.drop_column("condition_stats")

    # Мигрируем данные до удаления старых таблиц
    data_migration(conn)

    # Удаляем старые таблицы
    op.drop_table("playlist_albums")
    op.drop_table("vinyl_search_results")
    op.drop_table("spotify_albums")

    # Удаляем неиспользуемые таблицы
    with op.batch_alter_table("achievements", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_achievements_username"))
    op.drop_table("achievements")

    with op.batch_alter_table("user_goals", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_user_goals_username"))
    op.drop_table("user_goals")


def downgrade():
    # ### commands auto generated by Alembic - please adjust! ###
    with op.batch_alter_table("releases", schema=None) as batch_op:
        batch_op.add_column(sa.Column("condition_stats", sa.TEXT(), nullable=True))
        batch_op.alter_column("discogs_id", existing_type=sa.INTEGER(), nullable=False)
        batch_op.drop_column("discogs_url")

    with op.batch_alter_table("master_releases", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_master_releases_spotify_album_id"))
        batch_op.alter_column("discogs_master_id", existing_type=sa.INTEGER(), nullable=False)
        batch_op.drop_column("total_tracks")
        batch_op.drop_column("album_type")
        batch_op.drop_column("image_url")
        batch_op.drop_column("spotify_album_id")

    op.create_table(
        "user_goals",
        sa.Column("id", sa.INTEGER(), nullable=False),
        sa.Column("username", sa.VARCHAR(length=200), nullable=False),
        sa.Column("year", sa.INTEGER(), nullable=False),
        sa.Column("target_count", sa.INTEGER(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username", "year", name=op.f("uq_user_goal")),
    )
    with op.batch_alter_table("user_goals", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_user_goals_username"), ["username"], unique=False)

    op.create_table(
        "achievements",
        sa.Column("id", sa.INTEGER(), nullable=False),
        sa.Column("username", sa.VARCHAR(length=200), nullable=False),
        sa.Column("achievement_type", sa.VARCHAR(length=100), nullable=False),
        sa.Column("unlocked_date", sa.DATETIME(), nullable=False),
        sa.Column("year", sa.INTEGER(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("username", "achievement_type", "year", name=op.f("uq_achievement")),
    )
    with op.batch_alter_table("achievements", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_achievements_username"), ["username"], unique=False)

    op.create_table(
        "spotify_albums",
        sa.Column("id", sa.INTEGER(), nullable=False),
        sa.Column("spotify_album_id", sa.VARCHAR(length=100), nullable=False),
        sa.Column("name", sa.VARCHAR(length=500), nullable=False),
        sa.Column("artist", sa.VARCHAR(length=500), nullable=False),
        sa.Column("release_year", sa.INTEGER(), nullable=True),
        sa.Column("image_url", sa.VARCHAR(length=1000), nullable=True),
        sa.Column("album_type", sa.VARCHAR(length=50), nullable=True),
        sa.Column("total_tracks", sa.INTEGER(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("spotify_album_id"),
    )
    op.create_table(
        "vinyl_search_results",
        sa.Column("id", sa.INTEGER(), nullable=False),
        sa.Column("album_id", sa.INTEGER(), nullable=False),
        sa.Column("discogs_id", sa.INTEGER(), nullable=True),
        sa.Column("discogs_url", sa.VARCHAR(length=1000), nullable=True),
        sa.Column("title", sa.VARCHAR(length=500), nullable=True),
        sa.Column("format_description", sa.VARCHAR(length=500), nullable=True),
        sa.Column("label", sa.VARCHAR(length=500), nullable=True),
        sa.Column("country", sa.VARCHAR(length=200), nullable=True),
        sa.Column("year", sa.INTEGER(), nullable=True),
        sa.Column("lowest_price", sa.FLOAT(), nullable=True),
        sa.Column("num_for_sale", sa.INTEGER(), nullable=True),
        sa.Column("cover_url", sa.VARCHAR(length=1000), nullable=True),
        sa.Column("searched_at", sa.DATETIME(), nullable=True),
        sa.Column("images_json", sa.VARCHAR(length=1000), nullable=True),
        sa.ForeignKeyConstraint(
            ["album_id"],
            ["spotify_albums.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "playlist_albums",
        sa.Column("id", sa.INTEGER(), nullable=False),
        sa.Column("playlist_id", sa.INTEGER(), nullable=False),
        sa.Column("album_id", sa.INTEGER(), nullable=False),
        sa.Column("track_names", sa.TEXT(), nullable=True),
        sa.ForeignKeyConstraint(
            ["album_id"],
            ["spotify_albums.id"],
        ),
        sa.ForeignKeyConstraint(
            ["playlist_id"],
            ["spotify_playlists.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("playlist_id", "album_id", name=op.f("uq_playlist_album")),
    )
    op.drop_table("playlist_masters")
    # ### end Alembic commands ###
