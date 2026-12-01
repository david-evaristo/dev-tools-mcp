"""Embedding provider orchestration (FastEmbed ONNX, Ollama, and none)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Sequence

from dev_tools_mcp import config
from dev_tools_mcp.code_indexer.fastembed_client import FastEmbedClient
from dev_tools_mcp.code_indexer.ollama_client import OllamaEmbeddingClient

logger = logging.getLogger(__name__)


def _fastembed_client() -> FastEmbedClient:
    model = getattr(config, "CODE_INDEX_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
    return FastEmbedClient(
        model=model,
        batch_size=int(getattr(config, "CODE_INDEX_FASTEMBED_BATCH_SIZE", 32)),
        threads=int(getattr(config, "CODE_INDEX_FASTEMBED_THREADS", 0)),
        cache_dir=str(getattr(config, "CODE_INDEX_FASTEMBED_CACHE_DIR", "")),
        expected_dim=int(getattr(config, "CODE_INDEX_EMBED_DIM", 384)),
    )


def _ollama_client() -> OllamaEmbeddingClient:
    model = getattr(config, "CODE_INDEX_EMBED_MODEL", "nomic-embed-text")
    return OllamaEmbeddingClient(
        base_url=getattr(config, "CODE_INDEX_OLLAMA_URL", "http://localhost:11434"),
        model=model,
        batch_size=int(getattr(config, "CODE_INDEX_OLLAMA_BATCH_SIZE", 16)),
        timeout=int(getattr(config, "CODE_INDEX_OLLAMA_TIMEOUT", 300)),
        keep_alive=str(getattr(config, "CODE_INDEX_OLLAMA_KEEP_ALIVE", "10m")),
        retries=int(getattr(config, "CODE_INDEX_OLLAMA_RETRIES", 3)),
        expected_dim=int(getattr(config, "CODE_INDEX_EMBED_DIM", 768)),
        use_nomic_prefixes=bool(getattr(config, "CODE_INDEX_NOMIC_PREFIXES", True)),
        truncate=bool(getattr(config, "CODE_INDEX_OLLAMA_TRUNCATE", True)),
        concurrency=int(getattr(config, "CODE_INDEX_OLLAMA_CONCURRENCY", 1)),
    )


async def embed_documents(
    texts: Sequence[str],
    *,
    task_type: str = "RETRIEVAL_DOCUMENT",
    on_batch: Callable[[int, list[list[float]]], None] | None = None,
) -> list[list[float]]:
    """Generate embeddings for document chunks using the configured provider."""
    del task_type
    provider = getattr(config, "CODE_INDEX_EMBED_PROVIDER", "fastembed").lower()
    if provider == "none":
        return []
    if provider == "fastembed":
        return await asyncio.to_thread(
            _fastembed_client().embed_documents, texts, on_batch=on_batch
        )
    if provider == "ollama":
        return await asyncio.to_thread(
            _ollama_client().embed_documents, texts, on_batch=on_batch
        )
    raise ValueError(f"Unsupported embedding provider: {provider}")


async def embed_query(text: str) -> list[float]:
    """Generate an embedding vector for a search query."""
    provider = getattr(config, "CODE_INDEX_EMBED_PROVIDER", "fastembed").lower()
    if provider == "none":
        return []
    if provider == "fastembed":
        return await asyncio.to_thread(_fastembed_client().embed_query, text)
    if provider == "ollama":
        return await asyncio.to_thread(_ollama_client().embed_query, text)
    raise ValueError(f"Unsupported embedding provider: {provider}")
