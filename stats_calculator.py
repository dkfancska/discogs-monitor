"""Класс для расчёта статистики коллекции."""

import json
import logging
from collections import Counter
from datetime import timedelta

logger = logging.getLogger(__name__)

# Названия месяцев на русском
MONTH_NAMES = {
    1: "Январь",
    2: "Февраль",
    3: "Март",
    4: "Апрель",
    5: "Май",
    6: "Июнь",
    7: "Июль",
    8: "Август",
    9: "Сентябрь",
    10: "Октябрь",
    11: "Ноябрь",
    12: "Декабрь",
}

DAY_NAMES = {
    0: "Понедельник",
    1: "Вторник",
    2: "Среда",
    3: "Четверг",
    4: "Пятница",
    5: "Суббота",
    6: "Воскресенье",
}


class StatsCalculator:
    """Вычисляет статистику по списку релизов."""

    def __init__(self, releases):
        """
        Args:
            releases: список объектов Release
        """
        self.releases = releases
        self.total_count = len(releases)

    def get_all_stats(self):
        """Возвращает полный набор статистики."""
        if not self.releases:
            return {"total_count": 0}

        return {
            "total_count": self.total_count,
            "basic": self.basic_stats(),
            "monthly": self.monthly_stats(),
            "genres": self.genre_stats(),
            "top_artists": self.top_artists(limit=10),
            "top_artists_visual": self.top_artists_with_covers(limit=6),
            "top_labels": self.top_labels(limit=10),
            "decades": self.decade_stats(),
            "countries": self.country_stats(),
            "formats": self.format_stats(),
            "weekdays": self.weekday_stats(),
            "streak": self.longest_streak(),
            "rarest": self.rarest_release(),
            "vintage": self.vintage_stats(),
            "prices": self.price_stats(),
            "monthly_releases": self.monthly_releases_with_covers(),
        }

    def basic_stats(self):
        """Основная статистика: первый/последний релиз, активный месяц."""
        sorted_releases = sorted(self.releases, key=lambda r: r.date_added)
        first = sorted_releases[0]
        last = sorted_releases[-1]

        # Самый активный месяц
        month_counts = Counter(r.month_added for r in self.releases)
        most_active_month_num = month_counts.most_common(1)[0][0]

        return {
            "first_release": {
                "title": first.title,
                "artist": first.artist,
                "date": first.date_added.strftime("%d.%m.%Y"),
                "cover_url": first.cover_url,
            },
            "last_release": {
                "title": last.title,
                "artist": last.artist,
                "date": last.date_added.strftime("%d.%m.%Y"),
                "cover_url": last.cover_url,
            },
            "most_active_month": MONTH_NAMES.get(most_active_month_num, ""),
            "most_active_month_count": month_counts[most_active_month_num],
        }

    def monthly_stats(self):
        """Статистика по месяцам для графика timeline."""
        month_counts = Counter(r.month_added for r in self.releases)
        return {
            "labels": [MONTH_NAMES[m] for m in range(1, 13)],
            "data": [month_counts.get(m, 0) for m in range(1, 13)],
        }

    def genre_stats(self, limit=5):
        """Топ жанров с процентами."""
        all_genres = []
        for r in self.releases:
            try:
                genres = json.loads(r.genres) if r.genres else []
                all_genres.extend(genres)
            except (json.JSONDecodeError, TypeError):
                pass

        genre_counts = Counter(all_genres)
        top = genre_counts.most_common(limit)
        total = sum(c for _, c in top)

        return {
            "labels": [g for g, _ in top],
            "data": [c for _, c in top],
            "percentages": [round(c / total * 100, 1) if total else 0 for _, c in top],
        }

    def top_artists(self, limit=10):
        """Топ артистов по количеству релизов."""
        artist_counts = Counter(r.artist for r in self.releases)
        top = artist_counts.most_common(limit)
        return {"labels": [a for a, _ in top], "data": [c for _, c in top]}

    def top_artists_with_covers(self, limit=6):
        """Топ артистов с обложкой-представителем для визуальной сетки."""
        artist_counts = Counter(r.artist for r in self.releases)
        # Один проход по релизам — собираем первую обложку для каждого артиста
        artist_covers: dict[str, str] = {}
        for r in self.releases:
            if r.cover_url and r.artist not in artist_covers:
                artist_covers[r.artist] = r.cover_url
        top = artist_counts.most_common(limit)
        return [
            {"name": name, "count": count, "cover_url": artist_covers.get(name)}
            for name, count in top
        ]

    def monthly_releases_with_covers(self):
        """Релизы по месяцам с обложками для визуализации."""
        from collections import defaultdict

        monthly = defaultdict(list)
        for r in self.releases:
            if r.cover_url:
                monthly[r.month_added].append(
                    {"title": r.title, "artist": r.artist, "cover_url": r.cover_url}
                )

        result = {}
        for m in range(1, 13):
            releases = monthly.get(m, [])
            result[MONTH_NAMES[m]] = releases
        return result

    def top_labels(self, limit=10):
        """Топ лейблов по количеству релизов."""
        label_counts = Counter(r.label for r in self.releases if r.label)
        top = label_counts.most_common(limit)
        return {"labels": [name for name, _ in top], "data": [c for _, c in top]}

    def decade_stats(self):
        """Распределение по десятилетиям года выпуска."""
        decade_counts = Counter()
        for r in self.releases:
            if r.release_year and r.release_year > 0:
                decade = (r.release_year // 10) * 10
                decade_counts[decade] += 1

        sorted_decades = sorted(decade_counts.items())
        return {
            "labels": [f"{d}-е" for d, _ in sorted_decades],
            "data": [c for _, c in sorted_decades],
        }

    def country_stats(self, limit=15):
        """Статистика по странам происхождения. Sentinel "—" игнорируется."""
        country_counts = Counter(r.country for r in self.releases if r.country and r.country != "—")
        top = country_counts.most_common(limit)
        return {"labels": [c for c, _ in top], "data": [n for _, n in top]}

    def format_stats(self):
        """Распределение по форматам носителей."""
        format_counts = Counter(r.format_type for r in self.releases if r.format_type)
        top = format_counts.most_common(10)
        total = sum(c for _, c in top)
        return {
            "labels": [f for f, _ in top],
            "data": [c for _, c in top],
            "percentages": [round(c / total * 100, 1) if total else 0 for _, c in top],
        }

    def weekday_stats(self):
        """Самый продуктивный день недели."""
        day_counts = Counter(r.day_of_week_added for r in self.releases)
        most_active_day = day_counts.most_common(1)[0][0] if day_counts else 0
        return {
            "labels": [DAY_NAMES[d] for d in range(7)],
            "data": [day_counts.get(d, 0) for d in range(7)],
            "most_active": DAY_NAMES.get(most_active_day, ""),
        }

    def longest_streak(self):
        """Самая длинная серия дней подряд с добавлениями."""
        if not self.releases:
            return {"days": 0, "start": "", "end": ""}

        dates = sorted({r.date_added.date() for r in self.releases})

        max_streak = 1
        current_streak = 1
        max_start = dates[0]
        current_start = dates[0]

        for i in range(1, len(dates)):
            if dates[i] - dates[i - 1] == timedelta(days=1):
                current_streak += 1
            else:
                if current_streak > max_streak:
                    max_streak = current_streak
                    max_start = current_start
                current_streak = 1
                current_start = dates[i]

        if current_streak > max_streak:
            max_streak = current_streak
            max_start = current_start

        streak_end = max_start + timedelta(days=max_streak - 1)
        return {
            "days": max_streak,
            "start": max_start.strftime("%d.%m.%Y"),
            "end": streak_end.strftime("%d.%m.%Y"),
        }

    def rarest_release(self):
        """Самый редкий релиз (наименьшее количество копий в Discogs)."""
        releases_with_have = [r for r in self.releases if r.community_have and r.community_have > 0]
        if not releases_with_have:
            return None

        rarest = min(releases_with_have, key=lambda r: r.community_have)
        return {
            "title": rarest.title,
            "artist": rarest.artist,
            "copies": rarest.community_have,
            "cover_url": rarest.cover_url,
        }

    def vintage_stats(self):
        """Средний возраст релизов и распределение."""
        years = [r.release_year for r in self.releases if r.release_year and r.release_year > 0]
        if not years:
            return {"average_year": 0, "average_age": 0, "median_year": 0}

        current_year = self.releases[0].year_added
        ages = [current_year - y for y in years]
        sorted_years = sorted(years)

        return {
            "average_year": round(sum(years) / len(years)),
            "average_age": round(sum(ages) / len(ages), 1),
            "median_year": sorted_years[len(sorted_years) // 2],
            "oldest": min(years),
            "newest": max(years),
        }

    def price_stats(self):
        """Статистика по ценам: средняя, медиана, общая, самый дорогой/дешёвый."""
        priced = [r for r in self.releases if r.lowest_price and r.lowest_price > 0]
        if not priced:
            return None

        prices = [r.lowest_price for r in priced]
        sorted_prices = sorted(prices)

        cheapest = min(priced, key=lambda r: r.lowest_price)
        most_expensive = max(priced, key=lambda r: r.lowest_price)

        return {
            "count": len(priced),
            "average": round(sum(prices) / len(prices), 2),
            "median": sorted_prices[len(sorted_prices) // 2],
            "total": round(sum(prices), 2),
            "cheapest": {
                "title": cheapest.title,
                "artist": cheapest.artist,
                "price": cheapest.lowest_price,
                "cover_url": cheapest.cover_url,
            },
            "most_expensive": {
                "title": most_expensive.title,
                "artist": most_expensive.artist,
                "price": most_expensive.lowest_price,
                "cover_url": most_expensive.cover_url,
            },
        }

    def heatmap_data(self):
        """Данные для heatmap-календаря активности."""
        date_counts = Counter(r.date_added.strftime("%Y-%m-%d") for r in self.releases)
        return dict(date_counts)

    def artist_cloud_data(self):
        """Данные для word cloud артистов."""
        artist_counts = Counter(r.artist for r in self.releases)
        return dict(artist_counts)

    def cover_urls(self):
        """Список URL обложек для галереи."""
        return [r.cover_url for r in self.releases if r.cover_url]
