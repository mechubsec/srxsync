"""Inventory loader — parses YAML into typed dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class InventoryError(ValueError):
    """Raised on malformed or invalid inventory files."""


@dataclass(frozen=True)
class Auth:
    provider: str
    path: str | None = None
    key: str | None = None


@dataclass(frozen=True)
class Device:
    host: str
    auth: Auth


@dataclass(frozen=True)
class Target:
    host: str
    auth: Auth
    include: list[str]
    zone_map: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Inventory:
    source: Device
    targets: list[Target]


class _UniqueKeyLoader(yaml.SafeLoader):  # type: ignore[misc]  # PyYAML is untyped
    """SafeLoader that rejects a key written twice in the same mapping."""

    # Checked at compose time, before `<<` merges add legitimately overridden keys.
    def compose_mapping_node(self, anchor: Any) -> Any:
        node = super().compose_mapping_node(anchor)
        seen: set[str] = set()
        for key_node, _ in node.value:
            if not isinstance(key_node, yaml.ScalarNode) or key_node.value == "<<":
                continue
            if key_node.value in seen:
                line = key_node.start_mark.line + 1
                raise InventoryError(f"duplicate key {key_node.value!r} on line {line}")
            seen.add(key_node.value)
        return node


def load_inventory(path: Path, *, known_categories: set[str]) -> Inventory:
    """Parse and validate an inventory YAML file."""
    if not path.exists():
        raise InventoryError(f"inventory file not found: {path}")
    try:
        # _UniqueKeyLoader subclasses SafeLoader, so no arbitrary objects.
        data = yaml.load(path.read_text(), Loader=_UniqueKeyLoader)  # nosec B506
    except yaml.YAMLError as exc:
        raise InventoryError(f"invalid YAML: {exc}") from exc
    if not isinstance(data, dict):
        raise InventoryError("inventory root must be a mapping")
    _check_keys("inventory", data, {"source", "targets"})

    if "source" not in data:
        raise InventoryError("missing required key: source")
    source = _parse_device(data["source"])

    raw_targets = data.get("targets")
    if not isinstance(raw_targets, list) or not raw_targets:
        raise InventoryError("targets must be a non-empty list")
    targets = [_parse_target(t, known_categories=known_categories) for t in raw_targets]
    _check_unique_hosts(source, targets)

    return Inventory(source=source, targets=targets)


def _check_keys(where: str, raw: Any, allowed: set[str]) -> None:
    """Reject non-mappings and unrecognised keys, so a typo is not silently ignored."""
    if not isinstance(raw, dict):
        raise InventoryError(f"{where} must be a mapping")
    unknown = sorted(str(key) for key in raw.keys() - allowed)
    if unknown:
        raise InventoryError(
            f"{where} has unknown keys: {unknown} (allowed: {', '.join(sorted(allowed))})"
        )


def _check_unique_hosts(source: Device, targets: list[Target]) -> None:
    """Each device may appear once; host names compare case-insensitively."""
    source_host = str(source.host).lower()
    seen: set[str] = set()
    for target in targets:
        host = str(target.host).lower()
        if host == source_host:
            raise InventoryError(f"target {target.host} is also the source")
        if host in seen:
            raise InventoryError(f"target {target.host} is listed more than once")
        seen.add(host)


def _parse_auth(raw: dict[str, Any]) -> Auth:
    _check_keys("auth", raw, {"provider", "path", "key"})
    if "provider" not in raw:
        raise InventoryError("auth missing provider")
    return Auth(provider=raw["provider"], path=raw.get("path"), key=raw.get("key"))


def _parse_device(raw: dict[str, Any]) -> Device:
    _check_keys("source", raw, {"host", "auth"})
    if "host" not in raw:
        raise InventoryError("device missing host")
    if "auth" not in raw:
        raise InventoryError(f"device {raw.get('host')} missing auth")
    return Device(host=raw["host"], auth=_parse_auth(raw["auth"]))


def _parse_target(raw: dict[str, Any], *, known_categories: set[str]) -> Target:
    _check_keys("target", raw, {"host", "auth", "include", "zone_map"})
    if "host" not in raw:
        raise InventoryError("target missing host")
    if "auth" not in raw:
        raise InventoryError(f"target {raw['host']} missing auth")
    if "include" not in raw:
        raise InventoryError(f"target {raw['host']} missing include")
    include = list(raw["include"])
    if not include:
        raise InventoryError(f"target {raw['host']} include must be non-empty")
    unknown = [c for c in include if c not in known_categories]
    if unknown:
        raise InventoryError(f"target {raw['host']} has unknown categories: {unknown}")
    return Target(
        host=raw["host"],
        auth=_parse_auth(raw["auth"]),
        include=include,
        zone_map=_parse_zone_map(raw["host"], raw.get("zone_map")),
    )


def _parse_zone_map(host: str, raw: Any) -> dict[str, str]:
    """Validate a target's master→slave zone_map; None or absent means no translation."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise InventoryError(f"target {host} zone_map must be a mapping")
    for master_zone, slave_zone in raw.items():
        valid = (
            isinstance(master_zone, str)
            and isinstance(slave_zone, str)
            and master_zone
            and slave_zone
        )
        if not valid:
            raise InventoryError(
                f"target {host} zone_map entries must be non-empty strings: "
                f"{master_zone!r}: {slave_zone!r}"
            )
    return dict(raw)
