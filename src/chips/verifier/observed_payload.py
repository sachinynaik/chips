"""Immutable JSON values for content-addressed external observations."""

from __future__ import annotations

from typing import Any, Never, Self


class FrozenJsonDict(dict[str, Any]):
    """A JSON object which preserves ``dict`` serialization but forbids mutation."""

    @staticmethod
    def _immutable(*_args: object, **_kwargs: object) -> Never:
        raise TypeError("observed payload is immutable")

    __delitem__ = _immutable
    __setitem__ = _immutable
    clear = _immutable
    pop = _immutable
    setdefault = _immutable
    update = _immutable

    def __ior__(self, value: Any) -> Self:
        self._immutable(value)

    def popitem(self) -> tuple[str, Any]:
        self._immutable()


class FrozenJsonList(list[Any]):
    """A JSON array which preserves ``list`` serialization but forbids mutation."""

    @staticmethod
    def _immutable(*_args: object, **_kwargs: object) -> Never:
        raise TypeError("observed payload is immutable")

    __delitem__ = _immutable
    __setitem__ = _immutable
    append = _immutable
    clear = _immutable
    extend = _immutable
    insert = _immutable
    pop = _immutable
    remove = _immutable
    reverse = _immutable
    sort = _immutable

    def __iadd__(self, value: Any) -> Self:
        self._immutable(value)

    def __imul__(self, value: Any) -> Self:
        self._immutable(value)


def freeze_json_payload(payload: dict[str, Any]) -> FrozenJsonDict:
    """Detach and deeply freeze a JSON object at an evidence boundary."""
    value = _freeze_json_value(payload)
    assert isinstance(value, FrozenJsonDict)
    return value


def _freeze_json_value(value: Any) -> Any:
    if value is None or isinstance(value, str | int | float | bool):
        return value
    if isinstance(value, dict):
        frozen = FrozenJsonDict()
        for key, child in value.items():
            if not isinstance(key, str):
                raise TypeError("observed payload object keys must be strings")
            dict.__setitem__(frozen, key, _freeze_json_value(child))
        return frozen
    if isinstance(value, list):
        frozen_list = FrozenJsonList()
        list.extend(frozen_list, (_freeze_json_value(child) for child in value))
        return frozen_list
    raise TypeError("observed payload must contain only JSON values")
