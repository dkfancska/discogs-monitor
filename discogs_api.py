"""Клиент для работы с Discogs API."""

import json
import logging
import re
import threading
import time
from datetime import datetime

import requests

from config import Config
from models import MasterRelease, Release, ReleaseImage, UserRelease, WantlistItem, db

logger = logging.getLogger(__name__)

# Базовый URL Discogs API
BASE_URL = "https://api.discogs.com"

# Прогресс синхронизации wantlist по username
_sync_progress = {}

# Убирает (Deluxe Edition), (Special Edition) и подобное из названия для поиска
_EDITION_SUFFIX_RE = re.compile(
    r"\s*\([^)]*(?:deluxe|special|remastered?|expanded|anniversary|bonus|limited|collector)[^)]*\)\s*",
    re.IGNORECASE,
)


def _clean_title_for_search(title):
    """Удаляет edition-суффиксы из названия для улучшения поиска."""
    if not title:
        return title
    cleaned = _EDITION_SUFFIX_RE.sub(" ", title)
    return " ".join(cleaned.split()).strip()


def get_sync_progress(username):
    """Возвращает текущий прогресс синхронизации wantlist."""
    return _sync_progress.get(username, {"status": "idle"})


class DiscogsClient:
    """Клиент для получения данных коллекции из Discogs API."""

    def __init__(self, token=None):
        self.token = token or Config.DISCOGS_PERSONAL_TOKEN
        self.user_agent = Config.DISCOGS_USER_AGENT
        self.rate_limit_delay = Config.DISCOGS_RATE_LIMIT_DELAY
        self._request_lock = threading.Lock()
        self._last_request_time = 0.0
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": self.user_agent,
                "Authorization": f"Discogs token={self.token}" if self.token else "",
            }
        )

    def _request(self, url, params=None):
        """Выполняет GET-запрос с обработкой rate limit."""
        try:
            with self._request_lock:
                elapsed = time.time() - self._last_request_time
                if elapsed < self.rate_limit_delay:
                    time.sleep(self.rate_limit_delay - elapsed)
                response = self.session.get(url, params=params, timeout=30)
                self._last_request_time = time.time()

            # Обработка rate limit
            remaining = int(response.headers.get("X-Discogs-Ratelimit-Remaining", 60))
            if remaining < 5:
                wait_time = self.rate_limit_delay * 2
                logger.warning("Rate limit близок к исчерпанию, ожидание %.1f сек", wait_time)
                time.sleep(wait_time)

            if response.status_code == 429:
                # Rate limit превышен
                retry_after = int(response.headers.get("Retry-After", 60))
                logger.warning("Rate limit превышен, ожидание %d сек", retry_after)
                time.sleep(retry_after)
                return self._request(url, params)

            response.raise_for_status()
            return response.json()

        except requests.exceptions.HTTPError as e:
            if e.response.status_code == 404:
                logger.error("Пользователь или ресурс не найден: %s", url)
                return None
            raise

    def get_collection_items(self, username, folder_id=0, page=1, per_page=100):
        """Получает страницу коллекции пользователя.

        Args:
            username: имя пользователя Discogs
            folder_id: ID папки (0 = вся коллекция)
            page: номер страницы
            per_page: элементов на страницу (макс. 100)
        """
        url = f"{BASE_URL}/users/{username}/collection/folders/{folder_id}/releases"
        params = {
            "page": page,
            "per_page": per_page,
            "sort": "added",
            "sort_order": "desc",
        }
        return self._request(url, params)

    def get_all_collection(self, username):
        """Загружает всю коллекцию пользователя с пагинацией."""
        all_releases = []
        page = 1

        while True:
            data = self.get_collection_items(username, page=page)
            if data is None:
                logger.error("Не удалось получить коллекцию для %s", username)
                return None

            releases = data.get("releases", [])
            all_releases.extend(releases)

            pagination = data.get("pagination", {})
            total_pages = pagination.get("pages", 1)
            logger.info(
                "Загружена страница %d/%d (%d релизов)",
                page,
                total_pages,
                len(releases),
            )

            if page >= total_pages:
                break

            page += 1
            time.sleep(self.rate_limit_delay)

        logger.info("Всего загружено %d релизов для %s", len(all_releases), username)
        return all_releases

    def get_release_details(self, release_id):
        """Получает детальную информацию о релизе."""
        url = f"{BASE_URL}/releases/{release_id}"
        return self._request(url)

    def get_master_release(self, master_id):
        """Получает данные мастер-релиза (оригинальный год и т.д.)."""
        url = f"{BASE_URL}/masters/{master_id}"
        return self._request(url)

    def get_marketplace_stats(self, release_id):
        """Получает рыночную статистику релиза (lowest_price)."""
        url = f"{BASE_URL}/marketplace/stats/{release_id}"
        return self._request(url)

    def search_vinyl(self, artist, album):
        """Ищет виниловые издания на Discogs.

        Returns:
            список релизов или пустой список
        """
        album = _clean_title_for_search(album) or album
        url = f"{BASE_URL}/database/search"
        params = {
            "type": "release",
            "format": "Vinyl",
            "artist": artist,
            "release_title": album,
            "per_page": 10,
        }
        data = self._request(url, params)
        if not data:
            return []
        return data.get("results", [])

    def get_wantlist_items(self, username, page=1, per_page=100):
        """Получает страницу списка желаний пользователя."""
        url = f"{BASE_URL}/users/{username}/wants"
        params = {"page": page, "per_page": per_page}
        return self._request(url, params)

    def get_all_wantlist(self, username):
        """Загружает весь список желаний пользователя с пагинацией."""
        all_wants = []
        page = 1

        while True:
            data = self.get_wantlist_items(username, page=page)
            if data is None:
                logger.error("Не удалось получить wantlist для %s", username)
                return None

            wants = data.get("wants", [])
            all_wants.extend(wants)

            pagination = data.get("pagination", {})
            total_pages = pagination.get("pages", 1)
            logger.info(
                "Wantlist: страница %d/%d (%d элементов)",
                page,
                total_pages,
                len(wants),
            )

            if page >= total_pages:
                break

            page += 1
            time.sleep(self.rate_limit_delay)

        logger.info("Всего загружено %d want-элементов для %s", len(all_wants), username)
        return all_wants


def _save_release_images(release, images_data):
    """Сохраняет изображения релиза в БД, если ещё не сохранены."""
    if not images_data or ReleaseImage.query.filter_by(release_id=release.id).first():
        return
    for pos, img in enumerate(images_data):
        ri = ReleaseImage(
            release_id=release.id,
            image_url=img.get("uri", img.get("resource_url", "")),
            thumbnail_url=img.get("uri150", ""),
            image_type=img.get("type", "secondary"),
            width=img.get("width"),
            height=img.get("height"),
            position=pos,
        )
        db.session.add(ri)


def _build_format_description(formats):
    """Собирает полное описание формата: 'Vinyl, 10", EP, Limited Edition, Black/Gray Marble'."""
    if not formats:
        return ""
    fmt = formats[0]
    parts = [fmt.get("name", "")]
    parts.extend(fmt.get("descriptions", []))
    if fmt.get("text"):
        parts.append(fmt["text"])
    return ", ".join(p for p in parts if p)


def parse_release(item, username):
    """Парсит элемент коллекции Discogs в объекты Release и UserRelease.

    Args:
        item: словарь из API (элемент releases[])
        username: имя пользователя

    Returns:
        кортеж (Release, UserRelease, master_id или None)
    """
    info = item.get("basic_information", {})
    date_added_str = item.get("date_added", "")

    # Парсинг даты добавления
    try:
        date_added = datetime.fromisoformat(date_added_str.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        date_added = datetime.now()

    # Артисты — берём первого или объединяем
    artists = info.get("artists", [])
    artist_name = ", ".join(a.get("name", "") for a in artists) if artists else "Unknown"

    # Лейблы — берём первый
    labels = info.get("labels", [])
    label_name = labels[0].get("name", "") if labels else ""

    # Форматы — берём первый
    formats = info.get("formats", [])
    format_type = formats[0].get("name", "") if formats else ""
    format_description = _build_format_description(formats)

    # Жанры — объединяем genres и styles
    genres = info.get("genres", []) + info.get("styles", [])

    # master_id из API
    master_id = info.get("master_id") or None

    release = Release(
        discogs_id=info.get("id", 0),
        title=info.get("title", "Unknown"),
        artist=artist_name,
        release_year=info.get("year", 0) or None,
        genres=json.dumps(genres, ensure_ascii=False) if genres else "[]",
        label=label_name,
        format_type=format_type,
        format_description=format_description,
        country=info.get("country", ""),
        community_have=info.get("community", {}).get("have", 0),
        cover_url=info.get("cover_image", ""),
    )

    user_release = UserRelease(
        username=username,
        date_added=date_added,
        year_added=date_added.year,
        month_added=date_added.month,
        day_of_week_added=date_added.weekday(),
        lowest_price=None,
        is_manual_price=False,
    )

    return release, user_release, master_id


def parse_wantlist_item(item, username):
    """Парсит элемент wantlist Discogs в объекты Release и WantlistItem.

    Returns:
        кортеж (Release, WantlistItem, master_id или None)
    """
    info = item.get("basic_information", {})
    date_added_str = item.get("date_added", "")

    try:
        date_added = datetime.fromisoformat(date_added_str.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        date_added = datetime.now()

    artists = info.get("artists", [])
    artist_name = ", ".join(a.get("name", "") for a in artists) if artists else "Unknown"

    labels = info.get("labels", [])
    label_name = labels[0].get("name", "") if labels else ""

    formats = info.get("formats", [])
    format_type = formats[0].get("name", "") if formats else ""
    format_description = _build_format_description(formats)

    genres = info.get("genres", []) + info.get("styles", [])
    master_id = info.get("master_id") or None

    release = Release(
        discogs_id=info.get("id", 0),
        title=info.get("title", "Unknown"),
        artist=artist_name,
        release_year=info.get("year", 0) or None,
        genres=json.dumps(genres, ensure_ascii=False) if genres else "[]",
        label=label_name,
        format_type=format_type,
        format_description=format_description,
        country=info.get("country", ""),
        community_have=info.get("community", {}).get("have", 0),
        cover_url=info.get("cover_image", ""),
    )

    wantlist_item = WantlistItem(
        username=username,
        date_added=date_added,
        rating=item.get("rating", 0) or None,
        notes=item.get("notes", "") or None,
    )

    return release, wantlist_item, master_id


def sync_wantlist(username, force_refresh=False):
    """Синхронизирует wantlist пользователя с БД.

    Returns:
        количество синхронизированных элементов или None при ошибке
    """
    if not force_refresh:
        cached_count = WantlistItem.query.filter_by(username=username).count()
        if cached_count > 0:
            logger.info("Найдено %d кешированных want-элементов для %s", cached_count, username)
            return cached_count

    _sync_progress[username] = {"status": "syncing", "current": 0, "total": 0}

    client = DiscogsClient()
    raw_wants = client.get_all_wantlist(username)
    if raw_wants is None:
        _sync_progress[username] = {"status": "error", "message": "Не удалось загрузить wantlist"}
        return None

    total = len(raw_wants)
    _sync_progress[username] = {"status": "syncing", "current": 0, "total": total}

    if force_refresh:
        WantlistItem.query.filter_by(username=username).delete()
        db.session.commit()

    count = 0
    with db.session.no_autoflush:
        for idx, item in enumerate(raw_wants):
            _sync_progress[username] = {"status": "syncing", "current": idx + 1, "total": total}
            release_obj, wantlist_obj, master_id = parse_wantlist_item(item, username)

            existing_release = Release.query.filter_by(discogs_id=release_obj.discogs_id).first()
            if not existing_release:
                db.session.add(release_obj)
                db.session.flush()
                existing_release = release_obj

            # Дозапрашиваем полный формат, если basic_information не вернул детали
            if (
                not existing_release.format_description
                or existing_release.format_description == existing_release.format_type
            ):
                try:
                    full_data = client.get_release_details(existing_release.discogs_id)
                    if full_data:
                        full_desc = _build_format_description(full_data.get("formats", []))
                        if full_desc and full_desc != existing_release.format_type:
                            existing_release.format_description = full_desc
                        _save_release_images(existing_release, full_data.get("images", []))
                    time.sleep(client.rate_limit_delay)
                except Exception:
                    logger.debug(
                        "Не удалось получить детали релиза %d", existing_release.discogs_id
                    )

            if master_id:
                master = MasterRelease.query.filter_by(discogs_master_id=master_id).first()
                if not master:
                    master = MasterRelease(
                        discogs_master_id=master_id,
                        title=existing_release.title,
                        artist=existing_release.artist,
                    )
                    try:
                        master_data = client.get_master_release(master_id)
                        if master_data:
                            master.year = master_data.get("year") or None
                    except Exception:
                        logger.debug("Не удалось получить мастер-релиз %d", master_id)
                    db.session.add(master)
                    db.session.flush()
                if not existing_release.master_release_id:
                    existing_release.master_release_id = master.id

            existing_wi = WantlistItem.query.filter_by(
                release_id=existing_release.id, username=username
            ).first()
            if not existing_wi:
                wantlist_obj.release_id = existing_release.id
                db.session.add(wantlist_obj)
                count += 1

    db.session.commit()
    logger.info("Сохранено %d новых want-элементов для %s", count, username)
    _sync_progress[username] = {"status": "done", "count": count}
    return count


def sync_collection(username, year=None, force_refresh=False):
    """Синхронизирует коллекцию пользователя с БД.

    Args:
        username: имя пользователя Discogs
        year: если указан, фильтрует по году добавления
        force_refresh: принудительное обновление кеша

    Returns:
        количество синхронизированных релизов или None при ошибке
    """
    # Проверяем кеш
    if not force_refresh:
        query = UserRelease.query.filter_by(username=username)
        if year:
            query = query.filter_by(year_added=year)
        cached_count = query.count()
        if cached_count > 0:
            logger.info("Найдено %d кешированных релизов для %s", cached_count, username)
            return cached_count

    # Загружаем из API
    client = DiscogsClient()
    raw_releases = client.get_all_collection(username)
    if raw_releases is None:
        return None

    # Удаляем привязки пользователя при force_refresh (Release общие — не трогаем)
    if force_refresh:
        UserRelease.query.filter_by(username=username).delete()
        db.session.commit()

    # Парсим и сохраняем
    count = 0
    for item in raw_releases:
        release_obj, user_release_obj, master_id = parse_release(item, username)

        # Ищем/создаём Release по discogs_id
        existing_release = Release.query.filter_by(discogs_id=release_obj.discogs_id).first()
        if not existing_release:
            db.session.add(release_obj)
            db.session.flush()
            existing_release = release_obj

        # Ищем/создаём MasterRelease
        if master_id:
            master = MasterRelease.query.filter_by(discogs_master_id=master_id).first()
            if not master:
                master = MasterRelease(
                    discogs_master_id=master_id,
                    title=existing_release.title,
                    artist=existing_release.artist,
                )
                # Год оригинального альбома — из API /masters/{id}
                try:
                    master_data = client.get_master_release(master_id)
                    if master_data:
                        master.year = master_data.get("year") or None
                        print(master.year, master.title)
                except Exception:
                    logger.debug("Не удалось получить мастер-релиз %d", master_id)
                db.session.add(master)
                db.session.flush()
            if not existing_release.master_release_id:
                existing_release.master_release_id = master.id

        # Создаём UserRelease (привязка user↔release)
        existing_ur = UserRelease.query.filter_by(
            release_id=existing_release.id, username=username
        ).first()
        if not existing_ur:
            user_release_obj.release_id = existing_release.id
            db.session.add(user_release_obj)
            count += 1

    db.session.commit()
    logger.info("Сохранено %d новых релизов для %s", count, username)
    return count


def fetch_prices(releases, limit=50):
    """Подгружает цены для релизов, у которых их ещё нет.

    Обращается к /marketplace/stats/{release_id} для каждого релиза.
    Ограничен лимитом запросов, чтобы не упереться в rate limit.

    Args:
        releases: список объектов UserRelease
        limit: максимальное кол-во запросов за раз

    Returns:
        кол-во обновлённых цен
    """
    need_price = [r for r in releases if r.lowest_price is None and not r.is_manual_price]
    if not need_price:
        return 0

    client = DiscogsClient()
    updated = 0

    for release in need_price[:limit]:
        try:
            data = client.get_marketplace_stats(release.discogs_id)
            if data and data.get("lowest_price"):
                price_val = data["lowest_price"].get("value")
                if price_val is not None:
                    release.lowest_price = float(price_val)
                    updated += 1
            time.sleep(client.rate_limit_delay)
        except Exception:
            logger.debug("Не удалось получить цену для %d", release.discogs_id)
            continue

    if updated:
        db.session.commit()
        logger.info("Обновлено %d цен", updated)

    return updated
