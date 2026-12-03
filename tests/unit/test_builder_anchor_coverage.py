"""F4: a task anchor is covered only by structural evidence that defines it."""

from __future__ import annotations

from chips.compiler.builder import _structural_items_cover


def _item(path: str, name: str, body: str) -> dict:
    return {
        "item_id": f"struct:{path}:{name}",
        "text": f"[function] {name} ({path.rsplit('/', 1)[-1]}:1)\n{body}",
    }


def test_an_item_defining_the_anchor_covers_it() -> None:
    items = [_item("src/users.py", "get_user", "def get_user(uid):\n    return uid")]

    assert _structural_items_cover(items, ["get_user"]) is True


def test_a_longer_symbol_containing_the_anchor_does_not_cover_it() -> None:
    items = [_item("src/users.py", "get_user_by_id", "def get_user_by_id(uid):\n    return uid")]

    assert _structural_items_cover(items, ["get_user"]) is False


def test_a_call_site_does_not_cover_the_anchor() -> None:
    items = [_item("src/api.py", "handler", "def handler(r):\n    return get_user(r.uid)")]

    assert _structural_items_cover(items, ["get_user"]) is False


def test_every_anchor_needs_its_own_definition() -> None:
    items = [_item("src/users.py", "UserStore", "class UserStore:\n    pass")]

    assert _structural_items_cover(items, ["UserStore", "get_user"]) is False
