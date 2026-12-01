"""Local CPU embedding client using FastEmbed (ONNX Runtime)."""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Sequence

logger = logging.getLogger(__name__)

_MODEL_CACHE: dict[tuple[str, int, str], object] = {}
_MODEL_LOCK = threading.Lock()


def _get_text_embedding(model_name: str, threads: int, cache_dir: str):
    key = (model_name, threads, cache_dir)
    cached = _MODEL_CACHE.get(key)
    if cached is not None:
        return cached
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(key)
        if cached is not None:
            return cached
        from fastembed import TextEmbedding

        kwargs: dict = {"model_name": model_name}
        if threads > 0:
            kwargs["threads"] = threads
        if cache_dir:
            kwargs["cache_dir"] = cache_dir
        started = time.perf_counter()
        logger.info(
            "Loading FastEmbed ONNX model '%s' (threads=%s)...",
            model_name,
            threads or "auto",
        )
        instance = TextEmbedding(**kwargs)
        logger.info(
            "FastEmbed model '%s' ready in %.2fs",
            model_name,
            time.perf_counter() - started,
        )
        _MODEL_CACHE[key] = instance
        return instance


class FastEmbedClient:
    """Local ONNX embedding client with batching, dimension validation, and checkpoints."""

    def __init__(
        self,
        model: str = "BAAI/bge-small-en-v1.5",
        batch_size: int = 32,
        threads: int = 0,
        cache_dir: str = "",
        expected_dim: int | None = None,
    ) -> None:
        self.model = model
        self.batch_size = max(1, int(batch_size))
        self.threads = max(0, int(threads))
        self.cache_dir = cache_dir or ""
        self.expected_dim = expected_dim

    def _validate(self, raw_vectors) -> list[list[float]]:
        normalized: list[list[float]] = []
        dim = self.expected_dim
        for vec in raw_vectors:
            values = (
                [float(x) for x in vec.tolist()]
                if hasattr(vec, "tolist")
                else [float(x) for x in vec]
            )
            if not values:
                raise RuntimeError("FastEmbed returned an empty embedding")
            if dim is None or dim <= 0:
                dim = len(values)
            elif len(values) != dim:
                raise RuntimeError(
                    f"Inconsistent FastEmbed dimension: got {len(values)}, expected {dim}"
                )
            normalized.append(values)
        return normalized

    def embed_documents(
        self,
        texts: Sequence[str],
        *,
        on_batch: Callable[[int, list[list[float]]], None] | None = None,
    ) -> list[list[float]]:
        """Embed a sequence of document chunks in batches."""
        if not texts:
            return []
        embedder = _get_text_embedding(self.model, self.threads, self.cache_dir)
        total = len(texts)
        total_batches = (total + self.batch_size - 1) // self.batch_size
        logger.info(
            "FastEmbed ONNX (%s): %d texts in %d batch(es) (batch_size=%d)",
            self.model,
            total,
            total_batches,
            self.batch_size,
        )
        output: list[list[float]] = []
        for batch_num, start in enumerate(range(0, total, self.batch_size), start=1):
            batch = list(texts[start : start + self.batch_size])
            started = time.perf_counter()
            raw = list(embedder.passage_embed(batch, batch_size=self.batch_size))
            vectors = self._validate(raw)
            elapsed = time.perf_counter() - started
            logger.info(
                "FastEmbed batch %d/%d finished: %d texts in %.2fs (%.0f ms/chunk)",
                batch_num,
                total_batches,
                len(batch),
                elapsed,
                (elapsed / max(1, len(batch))) * 1000.0,
            )
            output.extend(vectors)
            if on_batch is not None:
                on_batch(start, vectors)
        return output

    def embed_query(self, text: str) -> list[float]:
        """Embed a single search query."""
        embedder = _get_text_embedding(self.model, self.threads, self.cache_dir)
        raw = list(embedder.query_embed([text]))
        vectors = self._validate(raw)
        if not vectors:
            raise RuntimeError("FastEmbed returned no embedding for query")
        return vectors[0]
