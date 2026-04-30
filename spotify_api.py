"""Клиент для работы с Spotify API (Client Credentials Flow)."""

import json
import logging
import re
import time
from collections import defaultdict

import requests

from config import Config

logger = logging.getLogger(__name__)

SPOTIFY_AUTH_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API_URL = "https://api.spotify.com/v1"


class SpotifyClient:
    """Клиент Spotify API с автообновлением токена."""

    def __init__(self, client_id=None, client_secret=None):
        self.client_id = client_id or Config.SPOTIFY_CLIENT_ID
        self.client_secret = client_secret or Config.SPOTIFY_CLIENT_SECRET
        self._token = None
        self._token_expires = 0

    def _ensure_token(self):
        """Получает или обновляет access token через Client Credentials."""
        if self._token and time.time() < self._token_expires - 60:
            return
        resp = requests.post(
            SPOTIFY_AUTH_URL,
            data={"grant_type": "client_credentials"},
            auth=(self.client_id, self.client_secret),
            timeout=10,
        )
        resp.raise_for_status()
        data = resp.json()
        self._token = data["access_token"]
        self._token_expires = time.time() + data.get("expires_in", 3600)
        logger.info("Spotify token получен, expires_in=%d", data.get("expires_in", 3600))

    def _request(self, url, params=None):
        """GET-запрос к Spotify API."""
        self._ensure_token()
        resp = requests.get(
            url,
            params=params,
            headers={"Authorization": f"Bearer {self._token}"},
            timeout=15,
        )
        resp.raise_for_status()
        return resp.json()

    def get_playlist(self, playlist_id):
        """Метаданные плейлиста."""
        url = f"{SPOTIFY_API_URL}/playlists/{playlist_id}"
        return self._request(
            url, params={"fields": "id,name,description,images,owner,tracks.total"}
        )

    def get_playlist_tracks(self, playlist_id):
        """Все треки плейлиста с пагинацией."""
        all_items = []
        url = f"{SPOTIFY_API_URL}/playlists/{playlist_id}/tracks"
        params = {
            "fields": "items(track(name,album(id,name,artists,release_date,images,album_type,total_tracks))),next",
            "limit": 100,
        }

        while url:
            data = self._request(url, params=params)
            items = data.get("items", [])
            all_items.extend(items)
            url = data.get("next")
            params = None  # next URL уже содержит параметры

        return all_items

    def extract_albums(self, playlist_id):
        """Извлекает уникальные альбомы из плейлиста, группируя треки.

        Фильтрует: только album_type in ('album', 'compilation').

        Returns:
            список словарей с полями альбома + track_names
        """
        items = self.get_playlist_tracks(playlist_id)

        # Группируем треки по album.id
        album_tracks = defaultdict(list)
        album_data = {}

        for item in items:
            track = item.get("track")
            if not track or not track.get("album"):
                continue
            album = track["album"]
            album_id = album.get("id")
            if not album_id:
                continue

            album_type = album.get("album_type", "")
            if album_type not in ("album", "compilation"):
                continue

            if album_id not in album_data:
                artists = album.get("artists", [])
                artist_name = (
                    ", ".join(a.get("name", "") for a in artists) if artists else "Unknown"
                )
                images = album.get("images", [])
                image_url = images[0]["url"] if images else ""

                release_date = album.get("release_date", "")
                release_year = None
                if release_date:
                    try:
                        release_year = int(release_date[:4])
                    except (ValueError, IndexError):
                        pass

                album_data[album_id] = {
                    "spotify_album_id": album_id,
                    "name": album.get("name", "Unknown"),
                    "artist": artist_name,
                    "release_year": release_year,
                    "image_url": image_url,
                    "album_type": album_type,
                    "total_tracks": album.get("total_tracks"),
                }

            album_tracks[album_id].append(track.get("name", ""))

        # Собираем результат
        result = []
        for album_id, data in album_data.items():
            data["track_names"] = album_tracks[album_id]
            result.append(data)

        return result


def parse_playlist_url(url):
    """Извлекает playlist_id из Spotify URL.

    Поддерживает форматы:
    - https://open.spotify.com/playlist/XXXXX
    - https://open.spotify.com/playlist/XXXXX?si=...
    - spotify:playlist:XXXXX
    """
    match = re.search(r"playlist[/:]([a-zA-Z0-9]+)", url)
    return match.group(1) if match else None


def sync_playlist(playlist_url):
    """Синхронизирует Spotify-плейлист в БД.

    Returns:
        SpotifyPlaylist или None при ошибке
    """
    from models import MasterRelease, PlaylistMaster, SpotifyPlaylist, db

    playlist_id = parse_playlist_url(playlist_url)
    if not playlist_id:
        return None

    client = SpotifyClient()

    # Метаданные плейлиста
    meta = client.get_playlist(playlist_id)
    if not meta:
        return None

    images = meta.get("images", [])
    image_url = images[0]["url"] if images else ""

    playlist = SpotifyPlaylist.query.filter_by(spotify_id=playlist_id).first()
    if playlist:
        playlist.name = meta.get("name", "")
        playlist.description = meta.get("description", "")
        playlist.image_url = image_url
        playlist.owner_name = meta.get("owner", {}).get("display_name", "")
        playlist.total_tracks = meta.get("tracks", {}).get("total", 0)
        # Удаляем старые связи для переиндексации
        PlaylistMaster.query.filter_by(playlist_id=playlist.id).delete()
    else:
        playlist = SpotifyPlaylist(
            spotify_id=playlist_id,
            name=meta.get("name", ""),
            description=meta.get("description", ""),
            image_url=image_url,
            owner_name=meta.get("owner", {}).get("display_name", ""),
            total_tracks=meta.get("tracks", {}).get("total", 0),
        )
        db.session.add(playlist)
        db.session.flush()

    # Альбомы → MasterRelease
    albums_data = client.extract_albums(playlist_id)

    for data in albums_data:
        track_names = data.pop("track_names")
        spotify_album_id = data["spotify_album_id"]

        master = MasterRelease.query.filter_by(spotify_album_id=spotify_album_id).first()
        if not master:
            master = MasterRelease(
                spotify_album_id=spotify_album_id,
                title=data["name"],
                artist=data["artist"],
                year=data.get("release_year"),
                image_url=data.get("image_url"),
                album_type=data.get("album_type"),
                total_tracks=data.get("total_tracks"),
            )
            db.session.add(master)
            db.session.flush()
        else:
            master.title = data["name"]
            master.artist = data["artist"]
            master.year = data.get("release_year")
            master.image_url = data.get("image_url")
            master.album_type = data.get("album_type")
            master.total_tracks = data.get("total_tracks")

        pm = PlaylistMaster(
            playlist_id=playlist.id,
            master_release_id=master.id,
            track_names=json.dumps(track_names, ensure_ascii=False),
        )
        db.session.add(pm)

    db.session.commit()
    logger.info("Синхронизирован плейлист '%s': %d альбомов", playlist.name, len(albums_data))
    return playlist
