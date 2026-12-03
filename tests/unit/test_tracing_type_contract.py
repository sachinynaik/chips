from __future__ import annotations

from typing import Iterator, get_type_hints

from chips.observability.tracing import SpanWriter, start_span


def test_start_span_exposes_attribute_writable_span_contract() -> None:
    """Enabled callers may safely write attributes after the None guard."""
    return_type = get_type_hints(start_span)["return"]

    assert return_type == Iterator[SpanWriter | None]
