import asyncio
import logging
import re
import unicodedata
from typing import Any

import httpx

from src.search.base import ImageResult, ImageSearchProvider, ProviderError

logger = logging.getLogger(__name__)

BASE_URL = "https://api.search.brave.com/res/v1/images/search"

_IGNORE_TOKENS = {
    "de",
    "da",
    "do",
    "dos",
    "das",
    "van",
    "von",
    "la",
    "le",
    "el",
    "the",
    "and",
    "art",
    "artist",
    "artwork",
}

_ART_HINT_WORDS = ("art", "obra", "paint", "illustr", "draw", "sculpt", "photo")
_SKIP_URL_SUBSTRINGS = ("favicon", "/sprite", "placeholder", "1x1", "blank.gif")
_SKIP_EXTENSIONS = (".svg", ".ico")


def _normalize_text(text: str) -> str:
    n = unicodedata.normalize("NFKD", text)
    n = n.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"\s+", " ", n).strip()


def _extract_tokens(query: str) -> list[str]:
    norm = _normalize_text(query)
    raw_tokens = re.findall(r"[a-z0-9]+", norm)
    tokens = [t for t in raw_tokens if len(t) >= 2 and t not in _IGNORE_TOKENS]
    return tokens if tokens else [t for t in raw_tokens if len(t) >= 2]


def _build_query_variants(query: str, start_offset: int) -> list[str]:
    cleaned = " ".join(query.strip().split())
    lower = cleaned.lower()
    has_art_hint = any(hint in lower for hint in _ART_HINT_WORDS)

    if start_offset > 0:
        variants = [
            f"{cleaned} painting",
            f"{cleaned} exhibition gallery",
            cleaned,
            f"{cleaned} art",
        ]
    elif has_art_hint:
        variants = [cleaned, f"{cleaned} artwork"]
    else:
        variants = [
            f"{cleaned} artwork",
            f"{cleaned} painting illustration",
            cleaned,
        ]

    # Deduplica preservando ordem
    deduped: list[str] = []
    seen: set[str] = set()
    for v in variants:
        key = v.lower()
        if key not in seen:
            seen.add(key)
            deduped.append(v)
    return deduped


def _is_obviously_bad_result(image_url: str, width: Any, height: Any) -> bool:
    url_lower = image_url.lower()
    path_only = url_lower.split("?", 1)[0].split("#", 1)[0]
    if not url_lower.startswith(("http://", "https://")):
        return True
    if path_only.endswith(_SKIP_EXTENSIONS):
        return True
    if any(s in url_lower for s in _SKIP_URL_SUBSTRINGS):
        return True
    if isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0:
        if max(width, height) < 300:
            return True
    return False


def _relevance_tier(
    tokens: list[str],
    compact_name: str,
    title: str,
    page_url: str,
    image_url: str,
) -> int:
    """Retorna 1 (melhor), 2 (parcial) ou 3 (outros resultados)."""
    if not tokens:
        return 1
    haystack = _normalize_text(f"{title} {page_url} {image_url}")
    compact_haystack = re.sub(r"[^a-z0-9]", "", haystack)

    if all(t in haystack for t in tokens) or (
        len(compact_name) >= 4 and compact_name in compact_haystack
    ):
        return 1
    if any(t in haystack for t in tokens):
        return 2
    return 3


class BraveProvider(ImageSearchProvider):
    def __init__(self, api_key: str, request_delay: float = 1.1):
        self._key = api_key
        self._request_delay = request_delay

    async def spellcheck(self, query: str) -> str | None:
        # Evita gastar 1 req/s extra antes da busca principal; a própria busca
        # envia spellcheck=true e a dedup local já protege contra duplicatas.
        return None

    async def _fetch_query(
        self,
        client: httpx.AsyncClient,
        q: str,
        count: int,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "q": q,
            "count": max(1, min(count, 200)),
            "safesearch": "off",
            "spellcheck": "true",
        }
        headers = {
            "X-Subscription-Token": self._key,
            "Accept": "application/json",
        }

        max_429_retries = 3
        did_5xx_retry = False

        for attempt in range(max_429_retries + 1):
            try:
                resp = await client.get(BASE_URL, params=params, headers=headers)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if not did_5xx_retry:
                    did_5xx_retry = True
                    logger.warning("brave network error for q=%r, retrying: %s", q, exc)
                    if self._request_delay > 0:
                        await asyncio.sleep(self._request_delay)
                    continue
                logger.warning("brave network error for q=%r: %s", q, exc)
                raise ProviderError(
                    "Erro de conexão ao consultar a Brave API. Tente novamente em instantes."
                ) from exc

            status = resp.status_code
            if status == 200:
                data = resp.json()
                return data.get("results", []) or []

            if status in (401, 403):
                logger.warning("brave auth error http %d: %s", status, resp.text[:300])
                raise ProviderError(
                    "Chave da Brave API inválida ou sem permissão. Verifique BRAVE_API_KEY."
                )

            if status == 422:
                logger.warning("brave validation error http 422 for q=%r: %s", q, resp.text[:500])
                raise ProviderError("Erro nos parâmetros enviados à Brave API.")

            if status == 429:
                if attempt < max_429_retries:
                    retry_after_raw = resp.headers.get("Retry-After")
                    delay = 1.2 * (2 ** attempt)
                    if retry_after_raw:
                        try:
                            delay = max(delay, float(retry_after_raw))
                        except ValueError:
                            pass
                    logger.warning(
                        "brave rate limited (429) for q=%r, retry %d/%d in %.1fs",
                        q,
                        attempt + 1,
                        max_429_retries,
                        delay,
                    )
                    if self._request_delay > 0:
                        await asyncio.sleep(delay)
                    continue
                raise ProviderError(
                    "Limite de requisições da Brave API atingido. Tente novamente em alguns segundos."
                )

            if status >= 500:
                if not did_5xx_retry:
                    did_5xx_retry = True
                    logger.warning("brave http %d for q=%r, retrying", status, q)
                    if self._request_delay > 0:
                        await asyncio.sleep(self._request_delay)
                    continue
                raise ProviderError(
                    "A Brave API está temporariamente indisponível. Tente novamente em instantes."
                )

            logger.warning("brave unexpected http %d for q=%r: %s", status, q, resp.text[:300])
            raise ProviderError(f"Erro inesperado da Brave API (HTTP {status}).")

        return []

    async def search(
        self, query: str, limit: int = 30, start_offset: int = 0
    ) -> list[ImageResult]:
        variants = _build_query_variants(query, start_offset)
        tokens = _extract_tokens(query)
        compact_name = "".join(tokens)
        count = min(max(limit * 3, 60), 200)

        tiers: dict[int, list[ImageResult]] = {1: [], 2: [], 3: []}
        seen_urls: set[str] = set()
        first_error: ProviderError | None = None

        async with httpx.AsyncClient(timeout=15) as client:
            for idx, q in enumerate(variants):
                relevant_count = len(tiers[1]) + len(tiers[2])
                if relevant_count >= limit:
                    break

                if idx > 0 and self._request_delay > 0:
                    await asyncio.sleep(self._request_delay)

                try:
                    raw = await self._fetch_query(client, q, count)
                except ProviderError as exc:
                    if first_error is None:
                        first_error = exc
                    # Erros de autenticação/parâmetro não se resolvem em outras variações
                    if "BRAVE_API_KEY" in str(exc) or "parâmetros" in str(exc):
                        if not seen_urls:
                            raise
                        break
                    # Rate limit / rede: se já temos resultados parciais, retorna-os
                    if seen_urls:
                        break
                    continue

                for r in raw:
                    props = r.get("properties") or {}
                    image_url = props.get("url")
                    if not image_url or image_url in seen_urls:
                        continue

                    width = props.get("width")
                    height = props.get("height")
                    if _is_obviously_bad_result(image_url, width, height):
                        continue

                    title = r.get("title") or f"{query} - result"
                    page_url = r.get("url") or ""
                    thumbnail_url = (r.get("thumbnail") or {}).get("src")

                    tier = _relevance_tier(tokens, compact_name, title, page_url, image_url)
                    seen_urls.add(image_url)
                    tiers[tier].append(
                        ImageResult(
                            image_url=image_url,
                            title=title,
                            page_url=page_url or None,
                            width=width if isinstance(width, int) else None,
                            height=height if isinstance(height, int) else None,
                            fallback_image_url=thumbnail_url,
                        )
                    )

        ranked = tiers[1] + tiers[2] + tiers[3]
        if not ranked and first_error is not None:
            raise first_error

        result = ranked[:limit]
        logger.info(
            "brave returned %d results for %r (tier1=%d, tier2=%d, tier3=%d, limit=%d)",
            len(result),
            query,
            len(tiers[1]),
            len(tiers[2]),
            len(tiers[3]),
            limit,
        )
        return result
