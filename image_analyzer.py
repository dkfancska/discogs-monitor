"""Анализ цветов обложек альбомов с помощью Pillow."""

import logging
from collections import Counter
from io import BytesIO

import requests
from PIL import Image

logger = logging.getLogger(__name__)


def get_dominant_colors(cover_urls, num_colors=5, sample_limit=30):
    """Извлекает доминирующие цвета из набора обложек.

    Args:
        cover_urls: список URL обложек
        num_colors: количество доминирующих цветов для возврата
        sample_limit: максимальное количество обложек для анализа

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

    # Возвращаем топ цветов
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

    Уменьшаем изображение и квантуем палитру до 8 цветов для скорости.
    """
    response = requests.get(url, timeout=10)
    response.raise_for_status()

    img = Image.open(BytesIO(response.content))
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

        # Округляем до ближайших 16, чтобы похожие цвета объединялись
        r = (r // 16) * 16
        g = (g // 16) * 16
        b = (b // 16) * 16

        # Пропускаем почти чёрные и почти белые
        if r + g + b < 30 or r + g + b > 720:
            continue

        rgb = (r, g, b)
        colors[rgb] = colors.get(rgb, 0) + count

    return colors
