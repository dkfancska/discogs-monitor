"""Тесты для системы достижений."""

from unittest.mock import MagicMock

from achievements import _check_single


def _make_release(**kwargs):
    """Создаёт мок-объект Release."""
    defaults = {
        "format_type": "Vinyl",
        "genres": '["Rock"]',
        "artist": "Test",
        "release_year": 2000,
        "country": "US",
    }
    defaults.update(kwargs)
    mock = MagicMock()
    for key, value in defaults.items():
        setattr(mock, key, value)
    return mock


class TestCollectorAchievements:
    def test_collector_100_unlocked(self):
        releases = [_make_release() for _ in range(100)]
        assert _check_single("collector_100", releases, {}, 100) is True

    def test_collector_100_locked(self):
        releases = [_make_release() for _ in range(50)]
        assert _check_single("collector_100", releases, {}, 50) is False

    def test_collector_50_unlocked(self):
        releases = [_make_release() for _ in range(50)]
        assert _check_single("collector_50", releases, {}, 50) is True


class TestVinylHunter:
    def test_vinyl_hunter_unlocked(self):
        releases = [_make_release(format_type="Vinyl") for _ in range(50)]
        assert _check_single("vinyl_hunter", releases, {}, 50) is True

    def test_vinyl_hunter_locked_cd(self):
        releases = [_make_release(format_type="CD") for _ in range(50)]
        assert _check_single("vinyl_hunter", releases, {}, 50) is False


class TestJazzLover:
    def test_jazz_lover_unlocked(self):
        releases = [_make_release(genres='["Jazz", "Bop"]') for _ in range(20)]
        assert _check_single("jazz_lover", releases, {}, 20) is True

    def test_jazz_lover_locked(self):
        releases = [_make_release(genres='["Rock"]') for _ in range(20)]
        assert _check_single("jazz_lover", releases, {}, 20) is False


class TestRetroFan:
    def test_retro_fan_unlocked(self):
        releases = [_make_release(release_year=1970) for _ in range(20)]
        assert _check_single("retro_fan", releases, {}, 20) is True

    def test_retro_fan_locked_modern(self):
        releases = [_make_release(release_year=2020) for _ in range(20)]
        assert _check_single("retro_fan", releases, {}, 20) is False


class TestLoyalFan:
    def test_loyal_fan_unlocked(self):
        releases = [_make_release(artist="Same Artist") for _ in range(5)]
        assert _check_single("loyal_fan", releases, {}, 5) is True

    def test_loyal_fan_locked(self):
        releases = [_make_release(artist=f"Artist {i}") for i in range(5)]
        assert _check_single("loyal_fan", releases, {}, 5) is False


class TestExplorer:
    def test_explorer_unlocked(self):
        countries = ["US", "UK", "DE", "JP", "FR", "IT", "BR", "CA", "AU", "NL"]
        releases = [_make_release(country=c) for c in countries]
        assert _check_single("explorer", releases, {}, 10) is True

    def test_explorer_locked(self):
        releases = [_make_release(country="US") for _ in range(20)]
        assert _check_single("explorer", releases, {}, 20) is False


class TestMarathon:
    def test_marathon_unlocked(self):
        stats = {"streak": {"days": 7}}
        assert _check_single("marathon", [], stats, 0) is True

    def test_marathon_locked(self):
        stats = {"streak": {"days": 3}}
        assert _check_single("marathon", [], stats, 0) is False


class TestFormatDiverse:
    def test_format_diverse_unlocked(self):
        releases = [
            _make_release(format_type="Vinyl"),
            _make_release(format_type="CD"),
            _make_release(format_type="Cassette"),
        ]
        assert _check_single("format_diverse", releases, {}, 3) is True


class TestDecadeDiverse:
    def test_decade_diverse_unlocked(self):
        years = [1960, 1975, 1985, 1995, 2005]
        releases = [_make_release(release_year=y) for y in years]
        assert _check_single("decade_diverse", releases, {}, 5) is True

    def test_decade_diverse_locked(self):
        releases = [_make_release(release_year=2020) for _ in range(10)]
        assert _check_single("decade_diverse", releases, {}, 10) is False
