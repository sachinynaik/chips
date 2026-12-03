from __future__ import annotations

import math
import json

import httpx
import pytest

from chips.harvester.embedding import (
    E5HttpEmbedder,
    EmbeddingContractError,
    EmbeddingInfrastructureError,
    EmbeddingSpace,
    OllamaEmbedder,
    create_embedding_provider,
)


def _space() -> EmbeddingSpace:
    return EmbeddingSpace(
        provider="azimuth",
        model="intfloat/multilingual-e5-base",
        version="1.0.0",
        dimensions=3,
        metric="cosine",
        normalized=True,
        query_prefix="query: ",
        document_prefix="passage: ",
    )


def _client_factory(handler):
    transport = httpx.MockTransport(handler)

    def factory(**kwargs):
        return httpx.Client(transport=transport, **kwargs)

    return factory


def _embedding_response(vector: list[float], **overrides: object) -> dict:
    response: dict[str, object] = {
        "vector": vector,
        "model": "intfloat/multilingual-e5-base",
        "version": "1.0.0",
        "dimension": 3,
    }
    response.update(overrides)
    return response


def test_embed_query_applies_query_prefix_and_validates_embedding_space() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=_embedding_response([1.0, 0.0, 0.0]))

    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        client_factory=_client_factory(handler),
    )

    assert provider.embed_query("find verification artifacts") == [1.0, 0.0, 0.0]
    assert requests[0].url.path == "/embed"
    assert json.loads(requests[0].content) == {
        "text": "query: find verification artifacts"
    }


def test_embed_documents_applies_passage_prefix_to_each_input() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "embeddings": [
                    _embedding_response([1.0, 0.0, 0.0]),
                    _embedding_response([0.0, 1.0, 0.0]),
                ],
                "model": "intfloat/multilingual-e5-base",
                "version": "1.0.0",
            },
        )

    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        client_factory=_client_factory(handler),
    )

    assert provider.embed_documents(["first commit", "second commit"]) == [
        [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
    ]
    assert requests[0].url.path == "/embed/batch"
    assert json.loads(requests[0].content) == {
        "texts": ["passage: first commit", "passage: second commit"]
    }


def test_openai_e5_transport_applies_prefixes_and_validates_response_identity() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "model": "intfloat/multilingual-e5-base",
                "data": [
                    {"index": 1, "embedding": [0.0, 1.0, 0.0]},
                    {"index": 0, "embedding": [1.0, 0.0, 0.0]},
                ],
            },
        )

    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        api_style="openai",
        client_factory=_client_factory(handler),
    )

    assert provider.embed_documents(["first commit", "second commit"]) == [
        [1.0, 0.0, 0.0],
        [0.0, 1.0, 0.0],
    ]
    assert requests[0].url.path == "/v1/embeddings"
    assert json.loads(requests[0].content) == {
        "model": "intfloat/multilingual-e5-base",
        "input": ["passage: first commit", "passage: second commit"],
    }


def test_openai_e5_transport_applies_query_prefix() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "model": "intfloat/multilingual-e5-base",
                "data": [{"index": 0, "embedding": [1.0, 0.0, 0.0]}],
            },
        )

    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        api_style="openai",
        client_factory=_client_factory(handler),
    )

    assert provider.embed_query("find verification artifacts") == [1.0, 0.0, 0.0]
    assert json.loads(requests[0].content) == {
        "model": "intfloat/multilingual-e5-base",
        "input": ["query: find verification artifacts"],
    }


def test_openai_e5_transport_marks_unavailable_service_retryable() -> None:
    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        api_style="openai",
        client_factory=_client_factory(
            lambda request: httpx.Response(503, request=request)
        ),
    )

    with pytest.raises(EmbeddingInfrastructureError, match="retryable"):
        provider.embed_query("find verification artifacts")


def test_embed_documents_rejects_response_with_fewer_vectors_than_requested() -> None:
    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        client_factory=_client_factory(
            lambda request: httpx.Response(
                200,
                json={
                    "embeddings": [_embedding_response([1.0, 0.0, 0.0])],
                    "model": "intfloat/multilingual-e5-base",
                    "version": "1.0.0",
                },
            )
        ),
    )

    with pytest.raises(
        EmbeddingContractError, match=r"requested 2.*received 1"
    ):
        provider.embed_documents(["first commit", "second commit"])


def test_embed_documents_chunks_over_service_limit_and_preserves_order() -> None:
    requests: list[httpx.Request] = []
    documents = [f"document-{index}" for index in range(33)]
    expected = [
        [math.cos(index), math.sin(index), 0.0]
        for index in range(len(documents))
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        texts = json.loads(request.content)["texts"]
        embeddings = [
            _embedding_response(expected[int(text.removeprefix("passage: document-"))])
            for text in texts
        ]
        return httpx.Response(
            200,
            json={
                "embeddings": embeddings,
                "model": "intfloat/multilingual-e5-base",
                "version": "1.0.0",
            },
        )

    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        client_factory=_client_factory(handler),
    )

    assert provider.embed_documents(documents) == expected
    assert [json.loads(request.content)["texts"] for request in requests] == [
        [f"passage: document-{index}" for index in range(32)],
        ["passage: document-32"],
    ]


def test_embed_documents_fails_closed_when_second_chunk_is_malformed() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(
                200,
                json={
                    "embeddings": [_embedding_response([1.0, 0.0, 0.0])] * 32,
                    "model": "intfloat/multilingual-e5-base",
                    "version": "1.0.0",
                },
            )
        return httpx.Response(
            200,
            json={
                "embeddings": [],
                "model": "intfloat/multilingual-e5-base",
                "version": "1.0.0",
            },
        )

    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        client_factory=_client_factory(handler),
    )

    with pytest.raises(EmbeddingContractError, match=r"requested 1.*received 0"):
        provider.embed_documents([f"document-{index}" for index in range(33)])

    assert len(requests) == 2


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (_embedding_response([1.0, 0.0, 0.0], model="fallback-model"), "model"),
        (_embedding_response([1.0, 0.0, 0.0], version="unknown"), "version"),
        (_embedding_response([1.0, 0.0], dimension=2), "dimension"),
        (_embedding_response([math.nan, 0.0, 0.0]), "finite"),
        (_embedding_response([0.5, 0.0, 0.0]), "normalized"),
    ],
)
def test_embed_query_fails_closed_on_incompatible_or_invalid_response(
    response: dict, reason: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if reason == "finite":
            return httpx.Response(
                200,
                content=(
                    b'{"vector":[NaN,0.0,0.0],'
                    b'"model":"intfloat/multilingual-e5-base",'
                    b'"version":"1.0.0","dimension":3}'
                ),
                headers={"content-type": "application/json"},
            )
        return httpx.Response(200, json=response)

    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        client_factory=_client_factory(handler),
    )

    with pytest.raises(EmbeddingContractError, match=reason):
        provider.embed_query("find evidence")


def test_embed_query_rejects_pre_prefixed_input() -> None:
    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        client_factory=_client_factory(
            lambda request: httpx.Response(
                200, json=_embedding_response([1.0, 0.0, 0.0])
            )
        ),
    )

    with pytest.raises(ValueError, match="already has an E5 prefix"):
        provider.embed_query("query: find evidence")


def test_embedding_space_rejects_noncanonical_configuration() -> None:
    with pytest.raises(ValueError, match="dimensions"):
        EmbeddingSpace(
            provider="azimuth",
            model="intfloat/multilingual-e5-base",
            version="1.0.0",
            dimensions=0,
            metric="cosine",
            normalized=True,
            query_prefix="query: ",
            document_prefix="passage: ",
        )


def test_embedding_space_has_a_canonical_storage_identity() -> None:
    assert _space().identity() == {
        "provider": "azimuth",
        "model": "intfloat/multilingual-e5-base",
        "version": "1.0.0",
        "dimensions": 3,
        "metric": "cosine",
        "normalized": True,
        "query_prefix": "query: ",
        "document_prefix": "passage: ",
    }


def test_e5_legacy_methods_preserve_query_and_document_roles() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.path == "/embed":
            return httpx.Response(200, json=_embedding_response([1.0, 0.0, 0.0]))
        return httpx.Response(
            200,
            json={
                "embeddings": [_embedding_response([0.0, 1.0, 0.0])],
                "model": "intfloat/multilingual-e5-base",
                "version": "1.0.0",
            },
        )

    provider = E5HttpEmbedder(
        "http://embedding.local",
        _space(),
        client_factory=_client_factory(handler),
    )

    assert provider.embed("find the brief") == [1.0, 0.0, 0.0]
    assert provider.embed_batch(["commit evidence"]) == [[0.0, 1.0, 0.0]]
    assert json.loads(requests[0].content) == {"text": "query: find the brief"}
    assert json.loads(requests[1].content) == {"texts": ["passage: commit evidence"]}


def test_factory_defaults_to_ollama_for_existing_installations() -> None:
    provider = create_embedding_provider(
        {
            "OLLAMA_BASE_URL": "http://ollama.local",
            "OLLAMA_MODEL": "nomic-embed-text",
        }
    )

    assert isinstance(provider, OllamaEmbedder)


def test_factory_builds_strict_e5_provider_from_explicit_contract() -> None:
    provider = create_embedding_provider(
        {
            "CHIPS_EMBEDDING_PROVIDER": "e5",
            "CHIPS_E5_BASE_URL": "http://embedding.local",
            "CHIPS_E5_MODEL": "intfloat/multilingual-e5-base",
            "CHIPS_E5_VERSION": "1.0.0",
            "CHIPS_E5_DIMENSIONS": "768",
            "CHIPS_EMBEDDING_TIMEOUT_SECONDS": "30",
        }
    )

    assert isinstance(provider, E5HttpEmbedder)
    assert provider.embedding_space == EmbeddingSpace(
        provider="e5",
        model="intfloat/multilingual-e5-base",
        version="1.0.0",
        dimensions=768,
        metric="cosine",
        normalized=True,
        query_prefix="query: ",
        document_prefix="passage: ",
    )
    assert provider.timeout_seconds == 30.0


def test_factory_selects_openai_transport_only_when_explicitly_configured() -> None:
    provider = create_embedding_provider(
        {
            "CHIPS_EMBEDDING_PROVIDER": "e5",
            "CHIPS_E5_BASE_URL": "http://localhost:8080",
            "CHIPS_E5_MODEL": "intfloat/multilingual-e5-base",
            "CHIPS_E5_VERSION": "d128750597153bb5987e10b1c3493a34e5a4502a",
            "CHIPS_E5_DIMENSIONS": "768",
            "CHIPS_E5_API_STYLE": "openai",
        }
    )

    assert isinstance(provider, E5HttpEmbedder)
    assert provider.embedding_space.version == "d128750597153bb5987e10b1c3493a34e5a4502a"
    assert provider.api_style == "openai"


def test_factory_rejects_unknown_e5_transport_style() -> None:
    with pytest.raises(ValueError, match="CHIPS_E5_API_STYLE"):
        create_embedding_provider(
            {
                "CHIPS_EMBEDDING_PROVIDER": "e5",
                "CHIPS_E5_BASE_URL": "http://localhost:8080",
                "CHIPS_E5_MODEL": "intfloat/multilingual-e5-base",
                "CHIPS_E5_VERSION": "d128750597153bb5987e10b1c3493a34e5a4502a",
                "CHIPS_E5_DIMENSIONS": "768",
                "CHIPS_E5_API_STYLE": "guessed",
            }
        )


@pytest.mark.parametrize(
    ("environment", "message"),
    [
        ({"CHIPS_EMBEDDING_PROVIDER": "unknown"}, "unsupported embedding provider"),
        (
            {"CHIPS_EMBEDDING_PROVIDER": "e5", "CHIPS_E5_BASE_URL": "http://embedding.local"},
            "CHIPS_E5_MODEL",
        ),
        (
            {
                "CHIPS_EMBEDDING_PROVIDER": "e5",
                "CHIPS_E5_BASE_URL": "http://embedding.local",
                "CHIPS_E5_MODEL": "intfloat/multilingual-e5-base",
                "CHIPS_E5_VERSION": "1.0.0",
                "CHIPS_E5_DIMENSIONS": "not-a-number",
            },
            "CHIPS_E5_DIMENSIONS",
        ),
    ],
)
def test_factory_fails_closed_for_invalid_provider_configuration(
    environment: dict[str, str], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        create_embedding_provider(environment)
