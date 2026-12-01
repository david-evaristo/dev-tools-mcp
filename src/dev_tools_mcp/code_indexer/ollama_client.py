"""Ollama HTTP embedding client with optional batch concurrency."""

from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence

logger = logging.getLogger(__name__)


class OllamaEmbeddingClient:
    """Embedding client for local/remote Ollama servers."""

    def __init__(
        self,
        base_url: str,
        model: str,
        batch_size: int = 16,
        timeout: int = 300,
        keep_alive: str = "10m",
        retries: int = 3,
        expected_dim: int | None = None,
        use_nomic_prefixes: bool = True,
        truncate: bool = True,
        concurrency: int = 1,
    ) -> None:
        self.endpoint = base_url.rstrip("/") + "/api/embed"
        self.model = model
        self.batch_size = max(1, batch_size)
        self.timeout = max(1, timeout)
        self.keep_alive = keep_alive
        self.retries = max(1, retries)
        self.expected_dim = expected_dim
        self.use_nomic_prefixes = use_nomic_prefixes and "nomic-embed-text" in model
        self.truncate = truncate
        self.concurrency = max(1, concurrency)

    def _prefix(self, texts: Sequence[str], task: str) -> list[str]:
        prefix = f"{task}: "
        if not self.use_nomic_prefixes:
            return list(texts)
        return [
            text if text.lstrip().startswith(prefix) else prefix + text
            for text in texts
        ]

    def _request(self, batch: list[str]) -> tuple[list[list[float]], dict]:
        payload = {
            "model": self.model,
            "input": batch,
            "keep_alive": self.keep_alive,
            "truncate": self.truncate,
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.endpoint,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )

        for attempt in range(self.retries):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    result = json.loads(response.read().decode("utf-8"))
                vectors = result.get("embeddings")
                if not isinstance(vectors, list) or len(vectors) != len(batch):
                    raise RuntimeError(
                        "Ollama returned an embedding count different from the batch size"
                    )
                normalized: list[list[float]] = []
                dimension = self.expected_dim
                for vector in vectors:
                    if not isinstance(vector, list) or not vector:
                        raise RuntimeError("Ollama returned an empty/invalid embedding")
                    values = [float(value) for value in vector]
                    if dimension is None:
                        dimension = len(values)
                    if len(values) != dimension:
                        raise RuntimeError(
                            f"Inconsistent dimension: {len(values)} != {dimension}"
                        )
                    normalized.append(values)
                return normalized, result

            except urllib.error.HTTPError as exc:
                retryable = exc.code in {408, 429, 500, 502, 503, 504}
                if not retryable or attempt + 1 >= self.retries:
                    detail = exc.read().decode("utf-8", errors="replace")
                    raise RuntimeError(
                        f"Ollama HTTP {exc.code}: {detail[:500]}"
                    ) from exc
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                if attempt + 1 >= self.retries:
                    raise RuntimeError(f"Ollama communication failure: {exc}") from exc

            delay = min(2**attempt, 15)
            logger.warning("Temporary Ollama failure; retrying in %ss", delay)
            time.sleep(delay)

        raise RuntimeError("Unable to generate embeddings")

    def embed_documents(
        self,
        texts: Sequence[str],
        *,
        on_batch: Callable[[int, list[list[float]]], None] | None = None,
    ) -> list[list[float]]:
        """Embed a sequence of document chunks."""
        return self._embed(self._prefix(texts, "search_document"), on_batch=on_batch)

    def embed_query(self, text: str) -> list[float]:
        """Embed a single search query."""
        vectors = self._embed(self._prefix([text], "search_query"))
        return vectors[0]

    def _embed(
        self,
        texts: Sequence[str],
        *,
        on_batch: Callable[[int, list[list[float]]], None] | None = None,
    ) -> list[list[float]]:
        if not texts:
            return []
        batches = [
            (start, list(texts[start : start + self.batch_size]))
            for start in range(0, len(texts), self.batch_size)
        ]
        total_batches = len(batches)

        logger.info(
            "Starting Ollama embeddings: %d texts in %d batch(es) (batch_size=%d, concurrency=%d)",
            len(texts),
            total_batches,
            self.batch_size,
            min(self.concurrency, total_batches) if total_batches > 1 and self.concurrency > 1 else 1,
        )

        if total_batches == 1 or self.concurrency <= 1:
            output: list[list[float]] = []
            for batch_number, (start_idx, batch) in enumerate(batches, start=1):
                started = time.perf_counter()
                vectors, _metrics = self._request(batch)
                output.extend(vectors)
                logger.info(
                    "Ollama batch %d/%d finished: %d texts in %.2fs",
                    batch_number,
                    total_batches,
                    len(batch),
                    time.perf_counter() - started,
                )
                if on_batch is not None:
                    on_batch(start_idx, vectors)
            return output

        from concurrent.futures import ThreadPoolExecutor

        def _process_batch(
            item: tuple[int, tuple[int, list[str]]],
        ) -> tuple[int, int, list[list[float]]]:
            batch_num, (start_idx, batch) = item
            started = time.perf_counter()
            vectors, _metrics = self._request(batch)
            logger.info(
                "Ollama batch %d/%d finished: %d texts in %.2fs",
                batch_num,
                total_batches,
                len(batch),
                time.perf_counter() - started,
            )
            return batch_num, start_idx, vectors

        max_workers = min(self.concurrency, total_batches)
        ordered_results: list[tuple[int, list[list[float]]]] = []
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            for batch_num, start_idx, vectors in executor.map(
                _process_batch, enumerate(batches, start=1)
            ):
                ordered_results.append((batch_num, vectors))
                if on_batch is not None:
                    on_batch(start_idx, vectors)

        output = []
        for _, vectors in ordered_results:
            output.extend(vectors)
        return output
