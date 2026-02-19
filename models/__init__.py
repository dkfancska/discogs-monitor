"""Модели базы данных для кеширования данных Discogs."""

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

from models.cached_result import CachedResult  # noqa: E402
from models.master_release import MasterRelease  # noqa: E402
from models.playlist_album import PlaylistAlbum  # noqa: E402
from models.release import Release  # noqa: E402
from models.release_image import ReleaseImage  # noqa: E402
from models.spotify_album import SpotifyAlbum  # noqa: E402
from models.spotify_playlist import SpotifyPlaylist  # noqa: E402
from models.user_release import UserRelease  # noqa: E402
from models.vinyl_search_result import VinylSearchResult  # noqa: E402
from models.wantlist_item import WantlistItem  # noqa: E402

__all__ = [
    "db",
    "MasterRelease",
    "PlaylistAlbum",
    "Release",
    "ReleaseImage",
    "SpotifyAlbum",
    "SpotifyPlaylist",
    "UserRelease",
    "VinylSearchResult",
    "CachedResult",
    "WantlistItem",
]
