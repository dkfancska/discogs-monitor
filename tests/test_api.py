"""Тесты для Discogs API клиента."""

from unittest.mock import MagicMock, patch

from discogs_api import DiscogsClient, parse_release


class TestParseRelease:
    def test_basic_parsing(self):
        """Тест парсинга базовых полей релиза."""
        item = {
            "date_added": "2024-03-15T10:30:00-07:00",
            "basic_information": {
                "id": 12345,
                "title": "Test Album",
                "artists": [{"name": "Test Artist"}],
                "labels": [{"name": "Test Label"}],
                "formats": [{"name": "Vinyl"}],
                "genres": ["Rock"],
                "styles": ["Indie Rock"],
                "year": 2020,
                "cover_image": "https://example.com/cover.jpg",
                "country": "US",
                "community": {"have": 150},
                "master_id": 99999,
            },
        }

        release, user_release, master_id = parse_release(item, "testuser")

        assert release.discogs_id == 12345
        assert release.title == "Test Album"
        assert release.artist == "Test Artist"
        assert release.label == "Test Label"
        assert release.format_type == "Vinyl"
        assert release.country == "US"
        assert release.community_have == 150
        assert user_release.username == "testuser"
        assert user_release.year_added == 2024
        assert user_release.month_added == 3
        assert master_id == 99999

    def test_multiple_artists(self):
        """Тест парсинга нескольких артистов."""
        item = {
            "date_added": "2024-01-01T00:00:00+00:00",
            "basic_information": {
                "id": 1,
                "title": "Collab",
                "artists": [{"name": "Artist A"}, {"name": "Artist B"}],
                "labels": [],
                "formats": [],
                "genres": [],
                "styles": [],
                "year": 2023,
                "cover_image": "",
                "country": "",
                "community": {},
            },
        }

        release, _user_release, _master_id = parse_release(item, "user")
        assert release.artist == "Artist A, Artist B"

    def test_empty_fields(self):
        """Тест парсинга с пустыми полями."""
        item = {
            "date_added": "2024-01-01T00:00:00+00:00",
            "basic_information": {
                "id": 1,
                "title": "Minimal",
                "artists": [],
                "labels": [],
                "formats": [],
                "genres": [],
                "styles": [],
                "year": 0,
                "cover_image": "",
                "country": "",
                "community": {},
            },
        }

        release, _user_release, master_id = parse_release(item, "user")
        assert release.artist == "Unknown"
        assert release.label == ""
        assert release.format_type == ""
        assert release.release_year is None
        assert master_id is None

    def test_master_id_parsing(self):
        """Тест парсинга master_id."""
        item = {
            "date_added": "2024-01-01T00:00:00+00:00",
            "basic_information": {
                "id": 1,
                "title": "With Master",
                "artists": [{"name": "Artist"}],
                "labels": [],
                "formats": [],
                "genres": [],
                "styles": [],
                "year": 2024,
                "cover_image": "",
                "country": "",
                "community": {},
                "master_id": 55555,
            },
        }

        _release, _user_release, master_id = parse_release(item, "user")
        assert master_id == 55555

    def test_master_id_zero_is_none(self):
        """Тест: master_id=0 → None."""
        item = {
            "date_added": "2024-01-01T00:00:00+00:00",
            "basic_information": {
                "id": 1,
                "title": "No Master",
                "artists": [{"name": "Artist"}],
                "labels": [],
                "formats": [],
                "genres": [],
                "styles": [],
                "year": 2024,
                "cover_image": "",
                "country": "",
                "community": {},
                "master_id": 0,
            },
        }

        _release, _user_release, master_id = parse_release(item, "user")
        assert master_id is None


class TestDiscogsClient:
    """После миграции на TokenPool конструктор не принимает token —
    токены берутся из пула (см. discogs_api._get_token_pool)."""

    def _make_bucket(self):
        """Подменяет TokenBucket чтобы _request не блокировался на rate limit."""
        bucket = MagicMock()
        bucket.token = "test-token"
        bucket.wait = MagicMock()
        bucket.update_from_headers = MagicMock()
        return bucket

    @patch("discogs_api._get_token_pool")
    def test_request_success(self, mock_get_pool):
        """Тест успешного запроса к API."""
        pool = MagicMock()
        pool.acquire.return_value = self._make_bucket()
        mock_get_pool.return_value = pool

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.headers = {"X-Discogs-Ratelimit-Remaining": "50"}
        mock_response.json.return_value = {"releases": []}
        mock_response.raise_for_status = MagicMock()

        client = DiscogsClient()
        client.session = MagicMock()
        client.session.get.return_value = mock_response

        result = client.get_collection_items("testuser")
        assert result == {"releases": []}

    @patch("discogs_api._get_token_pool")
    def test_request_404(self, mock_get_pool):
        """Тест обработки 404 ошибки."""
        import requests

        pool = MagicMock()
        pool.acquire.return_value = self._make_bucket()
        mock_get_pool.return_value = pool

        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_response.headers = {"X-Discogs-Ratelimit-Remaining": "50"}
        mock_response.raise_for_status.side_effect = requests.exceptions.HTTPError(
            response=mock_response
        )

        client = DiscogsClient()
        client.session = MagicMock()
        client.session.get.return_value = mock_response

        result = client._request("https://api.discogs.com/test")
        assert result is None
