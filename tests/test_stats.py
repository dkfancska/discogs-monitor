"""Тесты для StatsCalculator."""

from datetime import datetime
from unittest.mock import MagicMock

import pytest

from stats_calculator import StatsCalculator


def _make_release(**kwargs):
    """Создаёт мок-объект Release с заданными полями."""
    defaults = {
        "discogs_id": 1,
        "title": "Test Album",
        "artist": "Test Artist",
        "date_added": datetime(2024, 6, 15),
        "year_added": 2024,
        "month_added": 6,
        "day_of_week_added": 5,
        "release_year": 2020,
        "genres": '["Rock", "Alternative"]',
        "label": "Test Label",
        "format_type": "Vinyl",
        "country": "US",
        "community_have": 100,
        "lowest_price": 25.0,
        "cover_url": "https://example.com/cover.jpg",
        "username": "testuser",
    }
    defaults.update(kwargs)
    mock = MagicMock()
    for key, value in defaults.items():
        setattr(mock, key, value)
    return mock


@pytest.fixture
def sample_releases():
    """Набор тестовых релизов."""
    return [
        _make_release(
            discogs_id=1,
            artist="Artist A",
            title="Album 1",
            date_added=datetime(2024, 1, 10),
            month_added=1,
            day_of_week_added=2,
            release_year=1975,
            genres='["Rock", "Classic Rock"]',
            label="Label X",
            format_type="Vinyl",
            country="UK",
            community_have=50,
        ),
        _make_release(
            discogs_id=2,
            artist="Artist B",
            title="Album 2",
            date_added=datetime(2024, 1, 11),
            month_added=1,
            day_of_week_added=3,
            release_year=1985,
            genres='["Electronic"]',
            label="Label Y",
            format_type="CD",
            country="DE",
            community_have=200,
        ),
        _make_release(
            discogs_id=3,
            artist="Artist A",
            title="Album 3",
            date_added=datetime(2024, 3, 5),
            month_added=3,
            day_of_week_added=1,
            release_year=2010,
            genres='["Rock", "Indie"]',
            label="Label X",
            format_type="Vinyl",
            country="US",
            community_have=500,
        ),
        _make_release(
            discogs_id=4,
            artist="Artist C",
            title="Album 4",
            date_added=datetime(2024, 6, 20),
            month_added=6,
            day_of_week_added=3,
            release_year=1965,
            genres='["Jazz"]',
            label="Label Z",
            format_type="Vinyl",
            country="US",
            community_have=10,
        ),
    ]


class TestBasicStats:
    def test_total_count(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        assert calc.total_count == 4

    def test_first_and_last_release(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        basic = calc.basic_stats()

        assert basic["first_release"]["artist"] == "Artist A"
        assert basic["first_release"]["title"] == "Album 1"
        assert basic["last_release"]["artist"] == "Artist C"
        assert basic["last_release"]["title"] == "Album 4"

    def test_most_active_month(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        basic = calc.basic_stats()
        # Январь имеет 2 релиза — самый активный
        assert basic["most_active_month"] == "Январь"
        assert basic["most_active_month_count"] == 2

    def test_empty_releases(self):
        calc = StatsCalculator([])
        result = calc.get_all_stats()
        assert result["total_count"] == 0


class TestMonthlyStats:
    def test_monthly_distribution(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        monthly = calc.monthly_stats()

        assert len(monthly["labels"]) == 12
        assert monthly["data"][0] == 2  # Январь
        assert monthly["data"][2] == 1  # Март
        assert monthly["data"][5] == 1  # Июнь
        assert sum(monthly["data"]) == 4


class TestGenreStats:
    def test_top_genres(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        genres = calc.genre_stats()

        assert "Rock" in genres["labels"]
        assert len(genres["labels"]) <= 5


class TestTopArtists:
    def test_artist_ranking(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        artists = calc.top_artists()

        # Artist A имеет 2 релиза — должен быть первым
        assert artists["labels"][0] == "Artist A"
        assert artists["data"][0] == 2


class TestTopLabels:
    def test_label_ranking(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        labels = calc.top_labels()

        # Label X имеет 2 релиза
        assert labels["labels"][0] == "Label X"
        assert labels["data"][0] == 2


class TestDecadeStats:
    def test_decades(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        decades = calc.decade_stats()

        # 1960, 1970, 1980, 2010
        assert len(decades["labels"]) == 4
        assert "1970-е" in decades["labels"]
        assert "1960-е" in decades["labels"]


class TestStreak:
    def test_consecutive_days(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        streak = calc.longest_streak()

        # 10 и 11 января — streak 2
        assert streak["days"] == 2

    def test_single_release(self):
        releases = [_make_release(date_added=datetime(2024, 5, 1))]
        calc = StatsCalculator(releases)
        streak = calc.longest_streak()
        assert streak["days"] == 1


class TestRarest:
    def test_rarest_release(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        rarest = calc.rarest_release()

        # Album 4 имеет community_have=10
        assert rarest["artist"] == "Artist C"
        assert rarest["copies"] == 10


class TestVintageStats:
    def test_vintage(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        vintage = calc.vintage_stats()

        assert vintage["oldest"] == 1965
        assert vintage["newest"] == 2010
        assert vintage["average_year"] > 0


class TestWeekdayStats:
    def test_weekday_distribution(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        weekdays = calc.weekday_stats()

        assert len(weekdays["labels"]) == 7
        assert sum(weekdays["data"]) == 4


class TestCountryStats:
    def test_countries(self, sample_releases):
        calc = StatsCalculator(sample_releases)
        countries = calc.country_stats()

        assert "US" in countries["labels"]
        # US имеет 2 релиза
        us_idx = countries["labels"].index("US")
        assert countries["data"][us_idx] == 2
