"""Versioned, lossless persistence format for citable evidence bundles."""

from __future__ import annotations

from typing import Any, Mapping
from uuid import UUID

from chips.compiler.models import EvidenceBundle, EvidenceItem


EVIDENCE_BUNDLE_SCHEMA_VERSION = 1


def evidence_bundle_to_payload(bundle: EvidenceBundle) -> dict[str, Any]:
    def item_payload(item: EvidenceItem) -> dict[str, Any]:
        return {
            "evidence_id": item.evidence_id,
            "kind": item.kind,
            "label": item.label,
            "text": item.text,
            "weight": item.weight,
            "constraint_kind": item.constraint_kind,
            "target": item.target,
            "refs": item.refs,
        }

    return {
        "schema_version": EVIDENCE_BUNDLE_SCHEMA_VERSION,
        "bundle_id": str(bundle.bundle_id),
        "constraints": [item_payload(item) for item in bundle.constraints],
        "evidence": [item_payload(item) for item in bundle.evidence],
    }


def evidence_bundle_from_payload(payload: Mapping[str, Any]) -> EvidenceBundle:
    if payload.get("schema_version") != EVIDENCE_BUNDLE_SCHEMA_VERSION:
        raise ValueError("unsupported evidence bundle schema_version")
    try:
        bundle_id = UUID(str(payload["bundle_id"]))
    except (KeyError, ValueError) as exc:
        raise ValueError("evidence bundle has invalid bundle_id") from exc

    def decode_items(layer: str) -> list[EvidenceItem]:
        raw_items = payload.get(layer)
        if not isinstance(raw_items, list):
            raise ValueError(f"evidence bundle {layer} must be a list")
        items: list[EvidenceItem] = []
        for raw_item in raw_items:
            if not isinstance(raw_item, Mapping):
                raise ValueError("evidence bundle item must be an object")
            for field in ("evidence_id", "kind", "label", "text"):
                if not isinstance(raw_item.get(field), str) or not raw_item[field]:
                    raise ValueError(f"evidence bundle item has invalid {field}")
            target = raw_item.get("target", {})
            refs = raw_item.get("refs", {})
            if not isinstance(target, dict) or not isinstance(refs, dict):
                raise ValueError("evidence bundle item target and refs must be objects")
            items.append(
                EvidenceItem(
                    evidence_id=raw_item["evidence_id"],
                    kind=raw_item["kind"],  # type: ignore[arg-type]
                    label=raw_item["label"],
                    text=raw_item["text"],
                    weight=float(raw_item.get("weight", 0.0)),
                    constraint_kind=raw_item.get("constraint_kind"),  # type: ignore[arg-type]
                    target=target,
                    refs=refs,
                )
            )
        return items

    constraints = decode_items("constraints")
    evidence = decode_items("evidence")
    all_ids = [item.evidence_id for item in (*constraints, *evidence)]
    if len(all_ids) != len(set(all_ids)):
        raise ValueError("evidence bundle IDs must be unique")
    return EvidenceBundle(bundle_id=bundle_id, constraints=constraints, evidence=evidence)
