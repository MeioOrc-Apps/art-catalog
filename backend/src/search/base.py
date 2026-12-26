from dataclasses import dataclass
from typing import Protocol


class ProviderError(RuntimeError):
    """Erro acionável ao consultar o provedor externo de busca de imagens."""


@dataclass(frozen=True)
class ImageResult:
    image_url: str
    title: str | None
    page_url: str | None
    width: int | None
    height: int | None
    fallback_image_url: str | None = None


class ImageSearchProvider(Protocol):
    async def search(
        self, query: str, limit: int = 30, start_offset: int = 0
    ) -> list[ImageResult]: ...

    async def spellcheck(self, query: str) -> str | None:
        return None
