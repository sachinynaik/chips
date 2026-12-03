from __future__ import annotations

import math
import os
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, cast

import httpx


# A cold Ollama model load pulls ~1GB into memory before the first token; under
# load (e.g. a concurrent harvest backfill) requests also queue behind one
# another (Ollama serialises at NUM_PARALLEL=1). httpx's 5s default timeout is
# far too tight for that and throws an uncaught ReadTimeout that breaks both the
# harvester daemon and brief compile. Default generous; override per call site.
_DEFAULT_EMBED_TIMEOUT_SECONDS = 120.0
# The E5 service accepts at most 32 texts in one batch request.
_E5_MAX_DOCUMENT_BATCH_SIZE = 32


class EmbeddingContractError(ValueError):
    """Raised when an embedding response cannot safely join an embedding space."""


class EmbeddingInfrastructureError(RuntimeError):
    """Raised for retryable embedding-service failures outside CHIPS's control."""


@dataclass(frozen=True)
class EmbeddingSpace:
    """The complete identity of a vector space used for semantic retrieval."""

    provider: str
    model: str
    version: str
    dimensions: int
    metric: Literal["cosine"]
    normalized: bool
    query_prefix: str
    document_prefix: str

    def __post_init__(self) -> None:
        if not (
            self.provider.strip() and self.model.strip() and self.version.strip()
        ):
            raise ValueError("provider, model, and version are required")
        if self.dimensions < 1:
            raise ValueError("dimensions must be at least one")
        if self.metric != "cosine":
            raise ValueError("only cosine embedding spaces are supported")
        if not self.query_prefix or not self.document_prefix:
            raise ValueError("query_prefix and document_prefix are required")

    def identity(self) -> dict[str, object]:
        """Return the canonical provenance payload stored with a vector."""
        return {
            "provider": self.provider,
            "model": self.model,
            "version": self.version,
            "dimensions": self.dimensions,
            "metric": self.metric,
            "normalized": self.normalized,
            "query_prefix": self.query_prefix,
            "document_prefix": self.document_prefix,
        }


class EmbeddingProvider(Protocol):
    """A model-identified asymmetric retrieval embedding provider."""

    @property
    def embedding_space(self) -> EmbeddingSpace: ...

    @property
    def timeout_seconds(self) -> float: ...

    def embed_query(self, text: str) -> list[float]: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...


class TextEmbedder(Protocol):
    """Compatibility contract for existing query and document call sites."""

    @property
    def timeout_seconds(self) -> float: ...

    def embed(self, text: str) -> list[float]: ...

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]: ...


def embedding_space_identity(embedder: TextEmbedder) -> dict[str, object] | None:
    """Return provenance only from an explicit, validated embedding space."""
    embedding_space = getattr(embedder, "embedding_space", None)
    if not isinstance(embedding_space, EmbeddingSpace):
        return None
    return embedding_space.identity()


class E5HttpEmbedder:
    """Strict adapter for an E5 HTTP service with explicit vector-space identity."""

    def __init__(
        self,
        base_url: str,
        embedding_space: EmbeddingSpace,
        timeout: float = _DEFAULT_EMBED_TIMEOUT_SECONDS,
        api_style: Literal["chips", "openai"] = "chips",
        client_factory: Callable[..., httpx.Client] = httpx.Client,
    ) -> None:
        if api_style not in {"chips", "openai"}:
            raise ValueError("api_style must be 'chips' or 'openai'")
        self._base_url = base_url.rstrip("/")
        self._embedding_space = embedding_space
        self._timeout = timeout
        self._api_style: Literal["chips", "openai"] = api_style
        self._client_factory = client_factory

    @property
    def embedding_space(self) -> EmbeddingSpace:
        return self._embedding_space

    @property
    def timeout_seconds(self) -> float:
        return self._timeout

    @property
    def max_texts_per_request(self) -> int:
        """Texts one HTTP request carries; a larger embed_batch makes several (H8)."""
        return _E5_MAX_DOCUMENT_BATCH_SIZE

    @property
    def api_style(self) -> Literal["chips", "openai"]:
        """Return the explicitly selected HTTP wire contract."""
        return self._api_style

    def embed_query(self, text: str) -> list[float]:
        if self._api_style == "openai":
            return self._embed_openai([self._prefixed(text, query=True)])[0]
        payload = self._post("/embed", {"text": self._prefixed(text, query=True)})
        return self._validate_embedding(payload)

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        prefixed_texts = [self._prefixed(text, query=False) for text in texts]
        if self._api_style == "openai":
            results: list[list[float]] = []
            for start in range(0, len(prefixed_texts), _E5_MAX_DOCUMENT_BATCH_SIZE):
                results.extend(
                    self._embed_openai(
                        prefixed_texts[start : start + _E5_MAX_DOCUMENT_BATCH_SIZE]
                    )
                )
            return results
        results: list[list[float]] = []
        for start in range(0, len(prefixed_texts), _E5_MAX_DOCUMENT_BATCH_SIZE):
            chunk = prefixed_texts[start : start + _E5_MAX_DOCUMENT_BATCH_SIZE]
            payload = self._post("/embed/batch", {"texts": chunk})
            self._validate_response_identity(payload)
            embeddings = payload.get("embeddings")
            if not isinstance(embeddings, list) or len(embeddings) != len(chunk):
                received_count = len(embeddings) if isinstance(embeddings, list) else 0
                raise EmbeddingContractError(
                    "batch response embeddings count mismatch: "
                    f"requested {len(chunk)}, received {received_count}"
                )
            results.extend(self._validate_embedding(item) for item in embeddings)
        return results

    def embed(self, text: str) -> list[float]:
        """Embed a legacy single input as an asymmetric retrieval query."""
        return self.embed_query(text)

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed legacy batch inputs as asymmetric retrieval documents."""
        return self.embed_documents(texts)

    def _post(self, path: str, payload: dict[str, object]) -> Mapping[str, object]:
        try:
            with self._client_factory(timeout=self._timeout) as client:
                response = client.post(f"{self._base_url}{path}", json=payload)
                response.raise_for_status()
        except httpx.HTTPStatusError as error:
            if error.response.status_code >= 500:
                raise EmbeddingInfrastructureError(
                    "retryable embedding service failure "
                    f"({error.response.status_code})"
                ) from error
            raise EmbeddingContractError(
                f"embedding service rejected request ({error.response.status_code})"
            ) from error
        except httpx.TransportError as error:
            raise EmbeddingInfrastructureError(
                "retryable embedding service transport failure"
            ) from error
        body = response.json()
        if not isinstance(body, Mapping):
            raise EmbeddingContractError("embedding response must be a JSON object")
        return body

    def _embed_openai(self, prefixed_texts: Sequence[str]) -> list[list[float]]:
        payload = self._post(
            "/v1/embeddings",
            {"model": self._embedding_space.model, "input": list(prefixed_texts)},
        )
        model = payload.get("model")
        if model != self._embedding_space.model:
            raise EmbeddingContractError(
                "embedding response model does not match embedding space"
            )
        data = payload.get("data")
        if not isinstance(data, list) or len(data) != len(prefixed_texts):
            received_count = len(data) if isinstance(data, list) else 0
            raise EmbeddingContractError(
                "OpenAI embedding response count mismatch: "
                f"requested {len(prefixed_texts)}, received {received_count}"
            )

        results: list[list[float] | None] = [None] * len(prefixed_texts)
        for item in data:
            if not isinstance(item, Mapping):
                raise EmbeddingContractError("OpenAI embedding item must be a JSON object")
            index = item.get("index")
            if (
                not isinstance(index, int)
                or isinstance(index, bool)
                or not 0 <= index < len(results)
                or results[index] is not None
            ):
                raise EmbeddingContractError("OpenAI embedding response has invalid indices")
            results[index] = self._validate_embedding(
                {
                    "vector": item.get("embedding"),
                    "model": self._embedding_space.model,
                    "version": self._embedding_space.version,
                    "dimension": self._embedding_space.dimensions,
                }
            )
        if any(result is None for result in results):
            raise EmbeddingContractError("OpenAI embedding response has missing indices")
        return [result for result in results if result is not None]

    def _prefixed(self, text: str, *, query: bool) -> str:
        if not text.strip():
            raise ValueError("embedding text must not be blank")
        if text.startswith(
            (
                self._embedding_space.query_prefix,
                self._embedding_space.document_prefix,
            )
        ):
            raise ValueError("embedding text already has an E5 prefix")
        prefix = (
            self._embedding_space.query_prefix
            if query
            else self._embedding_space.document_prefix
        )
        return f"{prefix}{text}"

    def _validate_embedding(self, payload: object) -> list[float]:
        if not isinstance(payload, Mapping):
            raise EmbeddingContractError("embedding item must be a JSON object")
        self._validate_response_identity(payload)
        vector = payload.get("vector")
        if (
            not isinstance(vector, list)
            or len(vector) != self._embedding_space.dimensions
        ):
            raise EmbeddingContractError(
                "embedding vector dimension does not match embedding space"
            )
        if any(
            not isinstance(value, (int, float)) or isinstance(value, bool)
            for value in vector
        ):
            raise EmbeddingContractError("embedding vector values must be numeric")
        result = [float(value) for value in vector]
        if not all(math.isfinite(value) for value in result):
            raise EmbeddingContractError("embedding vector values must be finite")
        if self._embedding_space.normalized:
            norm = math.sqrt(sum(value * value for value in result))
            if not math.isclose(norm, 1.0, rel_tol=0.0, abs_tol=1e-3):
                raise EmbeddingContractError("embedding vector must be normalized")
        return result

    def _validate_response_identity(self, payload: Mapping[str, object]) -> None:
        model = payload.get("model")
        version = payload.get("version")
        dimension = payload.get("dimension", self._embedding_space.dimensions)
        if model != self._embedding_space.model:
            raise EmbeddingContractError(
                "embedding response model does not match embedding space"
            )
        if version != self._embedding_space.version:
            raise EmbeddingContractError(
                "embedding response version does not match embedding space"
            )
        if dimension != self._embedding_space.dimensions:
            raise EmbeddingContractError(
                "embedding response dimension does not match embedding space"
            )


class OllamaEmbedder:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout: float = _DEFAULT_EMBED_TIMEOUT_SECONDS,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._timeout = timeout

    @property
    def timeout_seconds(self) -> float:
        """Maximum duration of one embedding request, for lease-safety checks."""
        return self._timeout

    def embed(self, text: str) -> list[float]:
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{self._base_url}/api/embed",
                json={"model": self._model, "input": text},
            )
            resp.raise_for_status()
        return resp.json()["embeddings"][0]

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{self._base_url}/api/embed",
                json={"model": self._model, "input": list(texts)},
            )
            resp.raise_for_status()
        return resp.json()["embeddings"]


def create_embedding_provider(
    environment: Mapping[str, str] | None = None,
) -> TextEmbedder:
    """Create the configured embedding provider without probing or mutating storage."""
    env = os.environ if environment is None else environment
    provider = env.get("CHIPS_EMBEDDING_PROVIDER", "ollama").strip().lower()
    timeout = _embedding_timeout(env)

    if provider == "ollama":
        return OllamaEmbedder(
            base_url=env.get("OLLAMA_BASE_URL", "http://localhost:11434"),
            model=env.get("OLLAMA_MODEL", "nomic-embed-text"),
            timeout=timeout,
        )
    if provider == "e5":
        base_url = _required_environment(env, "CHIPS_E5_BASE_URL")
        model = _required_environment(env, "CHIPS_E5_MODEL")
        version = _required_environment(env, "CHIPS_E5_VERSION")
        dimensions = _required_int(env, "CHIPS_E5_DIMENSIONS")
        return E5HttpEmbedder(
            base_url=base_url,
            embedding_space=EmbeddingSpace(
                provider=env.get("CHIPS_E5_PROVIDER", "e5"),
                model=model,
                version=version,
                dimensions=dimensions,
                metric="cosine",
                normalized=True,
                query_prefix="query: ",
                document_prefix="passage: ",
            ),
            timeout=timeout,
            api_style=_e5_api_style(env),
        )
    raise ValueError(f"unsupported embedding provider: {provider!r}")


def _required_environment(environment: Mapping[str, str], name: str) -> str:
    value = environment.get(name, "").strip()
    if not value:
        raise ValueError(f"{name} is required for CHIPS_EMBEDDING_PROVIDER=e5")
    return value


def _required_int(environment: Mapping[str, str], name: str) -> int:
    value = _required_environment(environment, name)
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer") from exc


def _e5_api_style(
    environment: Mapping[str, str],
) -> Literal["chips", "openai"]:
    api_style = environment.get("CHIPS_E5_API_STYLE", "chips").strip().lower()
    if api_style not in {"chips", "openai"}:
        raise ValueError("CHIPS_E5_API_STYLE must be 'chips' or 'openai'")
    return cast(Literal["chips", "openai"], api_style)


def _embedding_timeout(environment: Mapping[str, str]) -> float:
    value = environment.get("CHIPS_EMBEDDING_TIMEOUT_SECONDS")
    if value is None:
        return _DEFAULT_EMBED_TIMEOUT_SECONDS
    try:
        timeout = float(value)
    except ValueError as exc:
        raise ValueError("CHIPS_EMBEDDING_TIMEOUT_SECONDS must be numeric") from exc
    if timeout <= 0:
        raise ValueError("CHIPS_EMBEDDING_TIMEOUT_SECONDS must be positive")
    return timeout
