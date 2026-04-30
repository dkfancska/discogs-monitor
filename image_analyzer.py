"""Анализ цветов обложек альбомов с помощью Pillow + кеширование изображений."""

import hashlib
import logging
from collections import Counter
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image

from config import Config

logger = logging.getLogger(__name__)

# Директория для кеша обложек
COVER_CACHE_DIR = Path(__file__).parent / "static" / "cache" / "covers"

_DOWNLOAD_HEADERS = {"User-Agent": Config.DISCOGS_USER_AGENT}


def _ensure_cache_dir():
    COVER_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _url_to_cache_path(url):
    """Генерирует путь кеша для URL обложки."""
    url_hash = hashlib.md5(url.encode()).hexdigest()
    return COVER_CACHE_DIR / f"{url_hash}.jpg"


def download_cover(url):
    """Скачивает обложку с кешированием на диск.

    Returns:
        bytes содержимого изображения или None при ошибке
    """
    _ensure_cache_dir()
    cache_path = _url_to_cache_path(url)

    # Читаем из кеша если есть
    if cache_path.exists():
        return cache_path.read_bytes()

    # Скачиваем
    try:
        response = requests.get(url, timeout=10, headers=_DOWNLOAD_HEADERS)
        response.raise_for_status()
        cache_path.write_bytes(response.content)
        return response.content
    except Exception:
        logger.debug("Не удалось скачать обложку: %s", url)
        return None


def get_cached_cover_url(original_url):
    """Возвращает локальный URL кешированной обложки или оригинальный URL."""
    cache_path = _url_to_cache_path(original_url)
    if cache_path.exists():
        return f"/static/cache/covers/{cache_path.name}"
    return original_url


def cache_covers(cover_urls, limit=60):
    """Пре-кеширует обложки на диск.

    Args:
        cover_urls: список URL обложек
        limit: максимальное кол-во для кеширования
    """
    _ensure_cache_dir()
    for url in cover_urls[:limit]:
        cache_path = _url_to_cache_path(url)
        if not cache_path.exists():
            download_cover(url)


def get_dominant_colors(cover_urls, num_colors=5, sample_limit=30):
    """Извлекает доминирующие цвета из набора обложек.

    Использует кеш обложек на диске.

    Returns:
        список словарей {'hex': '#RRGGBB', 'rgb': (R, G, B), 'count': N}
    """
    color_counter = Counter()
    urls = cover_urls[:sample_limit]

    for url in urls:
        try:
            colors = _analyze_single_cover(url)
            color_counter.update(colors)
        except Exception:
            logger.debug("Не удалось проанализировать обложку: %s", url)
            continue

    if not color_counter:
        return []

    top_colors = color_counter.most_common(num_colors)
    return [
        {
            "hex": "#{:02x}{:02x}{:02x}".format(*rgb),
            "rgb": rgb,
            "count": count,
        }
        for rgb, count in top_colors
    ]


def _analyze_single_cover(url, size=(50, 50)):
    """Анализирует одну обложку и возвращает квантованные цвета.

    Использует кешированное изображение если доступно.
    """
    image_data = download_cover(url)
    if image_data is None:
        return {}

    img = Image.open(BytesIO(image_data))
    img = img.convert("RGB")
    img = img.resize(size)

    # Квантуем до 8 цветов
    quantized = img.quantize(colors=8, method=Image.Quantize.MEDIANCUT)
    palette = quantized.getpalette()
    pixel_counts = Counter(quantized.getdata())

    colors = {}
    for pixel_index, count in pixel_counts.items():
        r = palette[pixel_index * 3]
        g = palette[pixel_index * 3 + 1]
        b = palette[pixel_index * 3 + 2]

        # Округляем до ближайших 16
        r = (r // 16) * 16
        g = (g // 16) * 16
        b = (b // 16) * 16

        # Пропускаем почти чёрные и почти белые
        if r + g + b < 30 or r + g + b > 720:
            continue

        rgb = (r, g, b)
        colors[rgb] = colors.get(rgb, 0) + count

    return colors
