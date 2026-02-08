"""Система достижений и бейджей."""

import json
import logging
from collections import Counter

from models import Achievement, db

logger = logging.getLogger(__name__)

# Определения достижений: (тип, название, описание, условие проверки)
ACHIEVEMENT_DEFINITIONS = [
    {
        "type": "collector_100",
        "name": "Коллекционер года",
        "description": "Добавлено 100+ релизов за год",
        "icon": "trophy",
    },
    {
        "type": "collector_50",
        "name": "Начинающий коллекционер",
        "description": "Добавлено 50+ релизов за год",
        "icon": "star",
    },
    {
        "type": "vinyl_hunter",
        "name": "Охотник за винилом",
        "description": "50+ виниловых пластинок за год",
        "icon": "disc",
    },
    {
        "type": "jazz_lover",
        "name": "Джазовый меломан",
        "description": "20+ джазовых релизов за год",
        "icon": "music",
    },
    {
        "type": "retro_fan",
        "name": "Ретро-фан",
        "description": "20+ релизов 60-70-х годов",
        "icon": "clock",
    },
    {
        "type": "loyal_fan",
        "name": "Верный фан",
        "description": "5+ релизов одного артиста",
        "icon": "heart",
    },
    {
        "type": "explorer",
        "name": "Исследователь",
        "description": "Релизы из 10+ стран",
        "icon": "globe",
    },
    {
        "type": "marathon",
        "name": "Марафонец",
        "description": "Streak 7+ дней подряд",
        "icon": "fire",
    },
    {
        "type": "format_diverse",
        "name": "Мультиформатчик",
        "description": "3+ разных формата носителей",
        "icon": "layers",
    },
    {
        "type": "decade_diverse",
        "name": "Путешественник во времени",
        "description": "Релизы из 5+ разных десятилетий",
        "icon": "calendar",
    },
]


def check_achievements(releases, stats, username, year):
    """Проверяет и выдаёт достижения на основе коллекции.

    Args:
        releases: список объектов Release
        stats: словарь статистики из StatsCalculator.get_all_stats()
        username: имя пользователя
        year: год

    Returns:
        список словарей с информацией о достижениях (unlocked + locked)
    """
    total = len(releases)
    results = []

    for defn in ACHIEVEMENT_DEFINITIONS:
        unlocked = _check_single(defn["type"], releases, stats, total)
        results.append(
            {
                **defn,
                "unlocked": unlocked,
            }
        )

        # Сохраняем в БД если разблокировано
        if unlocked:
            _save_achievement(username, defn["type"], year)

    unlocked_count = sum(1 for r in results if r["unlocked"])
    logger.info(
        "Достижения для %s/%d: %d/%d разблокировано",
        username,
        year,
        unlocked_count,
        len(results),
    )
    return results


def _check_single(achievement_type, releases, stats, total):
    """Проверяет одно конкретное достижение."""
    if achievement_type == "collector_100":
        return total >= 100

    if achievement_type == "collector_50":
        return total >= 50

    if achievement_type == "vinyl_hunter":
        vinyl_count = sum(1 for r in releases if r.format_type and "Vinyl" in r.format_type)
        return vinyl_count >= 50

    if achievement_type == "jazz_lover":
        jazz_count = 0
        for r in releases:
            try:
                genres = json.loads(r.genres) if r.genres else []
                if any("jazz" in g.lower() for g in genres):
                    jazz_count += 1
            except (json.JSONDecodeError, TypeError):
                pass
        return jazz_count >= 20

    if achievement_type == "retro_fan":
        retro_count = sum(1 for r in releases if r.release_year and 1960 <= r.release_year <= 1979)
        return retro_count >= 20

    if achievement_type == "loyal_fan":
        artist_counts = Counter(r.artist for r in releases)
        return any(c >= 5 for c in artist_counts.values())

    if achievement_type == "explorer":
        countries = {r.country for r in releases if r.country}
        return len(countries) >= 10

    if achievement_type == "marathon":
        return stats.get("streak", {}).get("days", 0) >= 7

    if achievement_type == "format_diverse":
        formats = {r.format_type for r in releases if r.format_type}
        return len(formats) >= 3

    if achievement_type == "decade_diverse":
        decades = set()
        for r in releases:
            if r.release_year and r.release_year > 0:
                decades.add((r.release_year // 10) * 10)
        return len(decades) >= 5

    return False


def _save_achievement(username, achievement_type, year):
    """Сохраняет достижение в БД если ещё не сохранено."""
    existing = Achievement.query.filter_by(
        username=username, achievement_type=achievement_type, year=year
    ).first()
    if not existing:
        db.session.add(Achievement(username=username, achievement_type=achievement_type, year=year))
        db.session.commit()
