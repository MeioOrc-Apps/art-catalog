"""Tests for BraveProvider — verifies valid API params, query variants, ranking, retries, and errors."""
import httpx
import pytest
import respx

from src.search.base import ProviderError
from src.search.providers.brave import BraveProvider

BRAVE_URL = "https://api.search.brave.com/res/v1/images/search"


def _make_results(
    prefix: str,
    count: int,
    artist: str = "Ludovic Dubois",
    with_thumb: bool = True,
) -> list[dict]:
    items = []
    for i in range(count):
        entry: dict = {
            "title": f"{artist} Artwork {i}",
            "url": f"https://gallery.example/{prefix}/{i}",
            "properties": {
                "url": f"https://img.example/{prefix}/{i}.jpg",
                "width": 1400,
                "height": 1000,
            },
        }
        if with_thumb:
            entry["thumbnail"] = {"src": f"https://imgs.search.brave.com/{prefix}/{i}.jpg"}
        items.append(entry)
    return items


@pytest.mark.asyncio
class TestBraveProviderParamsAndQueries:
    async def test_sends_only_valid_brave_params_and_no_artstation(self):
        provider = BraveProvider("fake-key", request_delay=0)
        raw = _make_results("ld", 30, artist="Ludovic Dubois")

        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(BRAVE_URL).mock(
                return_value=httpx.Response(200, json={"results": raw})
            )
            results = await provider.search("Ludovic Dubois", limit=20)

        assert len(results) == 20
        assert len(route.calls) == 1
        req = route.calls[0].request
        assert "offset" not in req.url.params
        assert "size" not in req.url.params
        assert "+artstation" not in req.url.params.get("q", "")
        assert req.url.params.get("safesearch") == "off"
        assert req.url.params.get("spellcheck") == "true"
        assert int(req.url.params.get("count", "0")) >= 60
        assert results[0].fallback_image_url == "https://imgs.search.brave.com/ld/0.jpg"

    async def test_spellcheck_returns_none_to_save_quota(self):
        provider = BraveProvider("fake-key", request_delay=0)
        with respx.mock(assert_all_called=True) as mock:
            # Nenhuma chamada HTTP deve ser feita
            result = await provider.spellcheck("Ludovic Dubois")
            assert result is None
            assert len(mock.calls) == 0

    async def test_ranks_results_with_accents_and_keeps_generic_titles(self):
        provider = BraveProvider("fake-key", request_delay=0)
        raw = [
            {
                "title": "Untitled",
                "url": "https://cdn.example/gallery/1",
                "properties": {"url": "https://cdn.example/img/hash123.jpg", "width": 1200, "height": 900},
            },
            {
                "title": "Obra de Dubois em exposição",
                "url": "https://museu.example/1",
                "properties": {"url": "https://museu.example/img/2.jpg", "width": 1200, "height": 900},
            },
            {
                "title": "Ludóvic Dubois — Pintura",
                "url": "https://galeria.example/ludovic",
                "properties": {"url": "https://galeria.example/img/3.jpg", "width": 1600, "height": 1200},
            },
            {
                "title": "Icon",
                "url": "https://galeria.example/icon",
                "properties": {"url": "https://galeria.example/favicon.svg", "width": 32, "height": 32},
            },
            {
                "title": "Tiny thumb",
                "url": "https://galeria.example/tiny",
                "properties": {"url": "https://galeria.example/img/tiny.jpg", "width": 200, "height": 150},
            },
        ]

        with respx.mock(assert_all_called=False) as mock:
            mock.get(BRAVE_URL).mock(return_value=httpx.Response(200, json={"results": raw}))
            results = await provider.search("Ludovic Dubois", limit=10)

        assert [r.image_url for r in results] == [
            "https://galeria.example/img/3.jpg",  # Tier 1 (accent-normalized full match)
            "https://museu.example/img/2.jpg",    # Tier 2 (partial token match)
            "https://cdn.example/img/hash123.jpg",  # Tier 3 (generic title kept)
        ]

    async def test_uses_multiple_variants_when_first_has_few_results(self):
        provider = BraveProvider("fake-key", request_delay=0)
        page_a = _make_results("a", 5, artist="Ludovic Dubois")
        page_b = _make_results("b", 10, artist="Ludovic Dubois")
        responses = iter([page_a, page_b, []])

        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"results": next(responses)})

        with respx.mock(assert_all_called=False) as mock:
            route = mock.get(BRAVE_URL).mock(side_effect=handler)
            results = await provider.search("Ludovic Dubois", limit=12)

        assert len(results) == 12
        assert len(route.calls) == 2

    async def test_dedups_across_query_variants(self):
        provider = BraveProvider("fake-key", request_delay=0)
        shared = _make_results("shared", 5, artist="Monet")
        responses = iter([shared, shared, shared])

        def handler(_: httpx.Request) -> httpx.Response:
            return httpx.Response(200, json={"results": next(responses)})

        with respx.mock(assert_all_called=False) as mock:
            mock.get(BRAVE_URL).mock(side_effect=handler)
            results = await provider.search("Monet", limit=20)

        urls = [r.image_url for r in results]
        assert len(urls) == 5
        assert len(urls) == len(set(urls))


@pytest.mark.asyncio
class TestBraveProviderRetriesAndErrors:
    async def test_retries_on_429_and_succeeds(self):
        provider = BraveProvider("fake-key", request_delay=0)
        raw = _make_results("ok", 5, artist="Egon Schiele")
        calls = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(200, json={"results": raw})

        with respx.mock(assert_all_called=False) as mock:
            mock.get(BRAVE_URL).mock(side_effect=handler)
            results = await provider.search("Egon Schiele", limit=5)

        assert len(results) == 5
        assert calls == 2

    async def test_raises_provider_error_on_401(self):
        provider = BraveProvider("bad-key", request_delay=0)
        with respx.mock(assert_all_called=False) as mock:
            mock.get(BRAVE_URL).mock(return_value=httpx.Response(401, text="Unauthorized"))
            with pytest.raises(ProviderError, match="BRAVE_API_KEY"):
                await provider.search("Ludovic Dubois", limit=10)

    async def test_raises_provider_error_on_422(self):
        provider = BraveProvider("fake-key", request_delay=0)
        with respx.mock(assert_all_called=False) as mock:
            mock.get(BRAVE_URL).mock(return_value=httpx.Response(422, text="Invalid param"))
            with pytest.raises(ProviderError, match="parâmetros"):
                await provider.search("Ludovic Dubois", limit=10)

    async def test_returns_partial_results_if_later_variant_hits_429(self):
        provider = BraveProvider("fake-key", request_delay=0)
        raw = _make_results("partial", 4, artist="Ludovic Dubois")
        calls = 0

        def handler(_: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(200, json={"results": raw})
            return httpx.Response(429)

        with respx.mock(assert_all_called=False) as mock:
            mock.get(BRAVE_URL).mock(side_effect=handler)
            results = await provider.search("Ludovic Dubois", limit=10)

        assert len(results) == 4
