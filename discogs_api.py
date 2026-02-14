"""Клиент для работы с Discogs API."""

import json
import logging
import time
from datetime import datetime

import requests

from config import Config
from models import Release, db

logger = logging.getLogger(__name__)

# Базовый URL Discogs API
BASE_URL = "https://api.discogs.com"


class DiscogsClient:
    """Клиент для получения данных коллекции из Discogs API."""

    def __init__(self, token=None):
        self.token = token or Config.DISCOGS_PERSONAL_TOKEN
        self.user_agent = Config.DISCOGS_USER_AGENT
        self.rate_limit_delay = Config.DISCOGS_RATE_LIMIT_DELAY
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
            response = self.session.get(url, params=params, timeout=30)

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

    def get_marketplace_stats(self, release_id):
        """Получает рыночную статистику релиза (lowest_price)."""
        url = f"{BASE_URL}/marketplace/stats/{release_id}"
        return self._request(url)


def parse_release(item, username):
    """Парсит элемент коллекции Discogs в объект Release.

    Args:
        item: словарь из API (элемент releases[])
        username: имя пользователя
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

    # Жанры — объединяем genres и styles
    genres = info.get("genres", []) + info.get("styles", [])

    return Release(
        discogs_id=info.get("id", 0),
        title=info.get("title", "Unknown"),
        artist=artist_name,
        date_added=date_added,
        year_added=date_added.year,
        month_added=date_added.month,
        day_of_week_added=date_added.weekday(),
        release_year=info.get("year", 0) or None,
        genres=json.dumps(genres, ensure_ascii=False) if genres else "[]",
        label=label_name,
        format_type=format_type,
        country=info.get("country", ""),
        community_have=info.get("community", {}).get("have", 0),
        lowest_price=None,  # загружается отдельно при необходимости
        cover_url=info.get("cover_image", ""),
        username=username,
    )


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
        query = Release.query.filter_by(username=username)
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

    # Удаляем старые данные при force_refresh
    if force_refresh:
        Release.query.filter_by(username=username).delete()
        db.session.commit()

    # Парсим и сохраняем
    count = 0
    for item in raw_releases:
        release = parse_release(item, username)

        # Фильтр по году если указан (но сохраняем все для будущих запросов)
        existing = Release.query.filter_by(discogs_id=release.discogs_id, username=username).first()
        if not existing:
            db.session.add(release)
            count += 1

    db.session.commit()
    logger.info("Сохранено %d новых релизов для %s", count, username)
    return count


def fetch_prices(releases, limit=50):
    """Подгружает цены для релизов, у которых их ещё нет.

    Обращается к /marketplace/stats/{release_id} для каждого релиза.
    Ограничен лимитом запросов, чтобы не упереться в rate limit.

    Args:
        releases: список объектов Release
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
