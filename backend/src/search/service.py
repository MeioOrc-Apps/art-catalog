import asyncio
import logging
from datetime import UTC, datetime

from fastapi import BackgroundTasks
from slugify import slugify
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.artworks.repository import ArtworkRepository
from src.artworks.schemas import ArtistOut, SearchResponse
from src.common.url_validator import make_safe_async_client
from src.core import database
from src.search.base import ImageResult, ProviderError
from src.search.providers.mock import MockProvider
from src.storage.images import ProcessedImage, process

logger = logging.getLogger(__name__)

_BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,pt-BR;q=0.8,pt;q=0.7",
}

_DOWNLOAD_CONCURRENCY = 5


async def _process_with_semaphore(
    sem: asyncio.Semaphore,
    result: ImageResult,
    artist_slug: str,
    known_phashes: set[str],
    client,
) -> tuple[ImageResult, ProcessedImage | None]:
    async with sem:
        pi = await process(
            result,
            artist_slug=artist_slug,
            known_phashes=known_phashes,
            client=client,
        )
        return result, pi


async def perform_search_task(
    artist_slug: str,
    artist_name: str,
    limit: int,
    provider,
    start_offset: int = 0,
):
    logger.info(
        "Starting background search task for %s (limit=%d, offset=%d)",
        artist_slug,
        limit,
        start_offset,
    )
    async with database.async_session_maker() as session:
        repo = ArtworkRepository(session)
        artist = await repo.get_artist_by_slug(artist_slug)
        if not artist:
            return

        try:
            known_phashes = await repo.list_phashes_for_artist(artist.id)
            existing_count = len(artist.artworks)

            is_mock = isinstance(provider, MockProvider)
            candidate_limit = limit if is_mock else min(max(limit * 2, 60), 200)
            results = await provider.search(
                artist_name, candidate_limit, start_offset=start_offset
            )
            logger.info("got %d candidate results for %s", len(results), artist_name)

            saved_count = 0
            sem = asyncio.Semaphore(_DOWNLOAD_CONCURRENCY)

            async with make_safe_async_client(
                timeout=15,
                follow_redirects=True,
                headers=_BROWSER_HEADERS,
            ) as client:
                for batch_start in range(0, len(results), _DOWNLOAD_CONCURRENCY):
                    if saved_count >= limit:
                        break
                    batch = results[batch_start : batch_start + _DOWNLOAD_CONCURRENCY]
                    processed_batch = await asyncio.gather(
                        *[
                            _process_with_semaphore(
                                sem, r, artist.slug, known_phashes, client
                            )
                            for r in batch
                        ]
                    )

                    for r, pi in processed_batch:
                        if saved_count >= limit:
                            break
                        if pi is None:
                            continue
                        try:
                            async with session.begin_nested():
                                await repo.persist_artworks(artist, [(r, pi)])
                            saved_count += 1
                            if pi.phash:
                                known_phashes.add(pi.phash)
                        except IntegrityError:
                            logger.info(
                                "skip (duplicate phash constraint): %s", r.image_url
                            )

                    await session.commit()

            artist.last_searched_at = datetime.now(UTC)
            if len(results) > 0 and saved_count == 0 and existing_count == 0:
                artist.sync_status = "error"
                artist.sync_error = (
                    "Encontramos resultados, mas não foi possível baixar nenhuma imagem "
                    "válida dos sites de origem. Tente novamente ou faça upload manual."
                )
            else:
                artist.sync_status = "ready"
                artist.sync_error = None
            await session.commit()
            logger.info(
                "Finished search task for %s: saved=%d, candidates=%d, status=%s",
                artist_slug,
                saved_count,
                len(results),
                artist.sync_status,
            )
        except ProviderError as exc:
            await session.rollback()
            logger.warning("Provider error in search for %s: %s", artist_name, exc)
            artist = await repo.get_artist_by_slug(artist_slug)
            if artist:
                artist.sync_status = "error"
                artist.sync_error = str(exc)
                artist.last_searched_at = datetime.now(UTC)
                await session.commit()
        except Exception as exc:
            await session.rollback()
            logger.exception("Error in background search for %s: %s", artist_name, exc)
            artist = await repo.get_artist_by_slug(artist_slug)
            if artist:
                artist.sync_status = "error"
                artist.sync_error = (
                    "Ocorreu um erro inesperado ao buscar obras. Tente novamente."
                )
                artist.last_searched_at = datetime.now(UTC)
                await session.commit()


class SearchService:
    def __init__(
        self, session: AsyncSession, provider, background_tasks: BackgroundTasks
    ):
        self._session = session
        self._provider = provider
        self._background_tasks = background_tasks
        self._repo = ArtworkRepository(session)

    async def search(
        self, artist_name: str, limit: int = 30, refresh: bool = False
    ) -> SearchResponse:
        canonical_normalized = " ".join(artist_name.strip().split())
        slug = slugify(canonical_normalized)

        if not refresh:
            cached = await self._repo.get_artist_with_artworks(slug)
            if cached is not None:
                if cached.sync_status == "error":
                    # Não deixar artista travado em erro no cache — retenta automaticamente
                    refresh = True
                elif cached.last_searched_at is not None or cached.sync_status == "processing":
                    return SearchResponse(
                        matched=True, artist=ArtistOut.model_validate(cached)
                    )

        artist = await self._repo.get_artist_by_slug(slug)
        if artist is None and not refresh:
            similar = await self._repo.find_similar_artists(canonical_normalized)
            if similar:
                return SearchResponse(
                    matched=False,
                    suggestion=similar[0].canonical_name,
                    suggestions=[a.canonical_name for a in similar],
                )

            if hasattr(self._provider, "spellcheck"):
                correction = await self._provider.spellcheck(canonical_normalized)
                if correction:
                    return SearchResponse(
                        matched=False,
                        suggestion=correction,
                        suggestions=[correction],
                    )

        if artist is None:
            artist = await self._repo.get_or_create_artist(canonical_normalized)

        if artist.sync_status != "processing" or refresh:
            artist.sync_status = "processing"
            artist.sync_error = None
            await self._session.commit()

            start_offset = 0
            if refresh:
                existing = await self._repo.get_artist_with_artworks(artist.slug)
                if existing:
                    start_offset = len(existing.artworks)

            self._background_tasks.add_task(
                perform_search_task,
                artist_slug=artist.slug,
                artist_name=artist_name,
                limit=limit,
                provider=self._provider,
                start_offset=start_offset,
            )

        artist_out = await self._repo.get_artist_with_artworks(artist.slug)
        return SearchResponse(
            matched=True, artist=ArtistOut.model_validate(artist_out)
        )
