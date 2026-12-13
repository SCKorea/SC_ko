"""Catalog validation and lossless append-only localization composition.

This module has no extraction, Git, XML, or third-party dependencies.
"""

from collections import defaultdict
from dataclasses import dataclass, field
import hashlib
import io
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Callable, Mapping
import warnings
import zipfile
import zlib

SCHEMA_VERSION = 2
ID_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]*")
TAG_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
HASH_PATTERN = re.compile(r"[0-9a-f]{64}")
BOM = b"\xef\xbb\xbf"
INI_LIMIT = 150 * 1024 * 1024
ZIP_LIMIT = 256 * 1024 * 1024


class FeaturePriorityWarning(UserWarning):
    """Two selected features share a priority and will use ID ordering."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON property: {key}")
        result[key] = value
    return result


def read_json_bytes(data: bytes):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique_object)


def json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def zip_ini_bytes(data: bytes) -> bytes:
    """Create a reproducible transport ZIP containing one global.ini."""
    output = io.BytesIO()
    entry = zipfile.ZipInfo("global.ini", date_time=(1980, 1, 1, 0, 0, 0))
    entry.compress_type = zipfile.ZIP_DEFLATED
    entry.create_system = 3
    entry.external_attr = 0o100644 << 16
    with zipfile.ZipFile(output, "w") as archive:
        archive.writestr(entry, data, compresslevel=9)
    return output.getvalue()


def read_ini_asset_bytes(data: bytes, asset: str, *, ini_limit=INI_LIMIT) -> bytes:
    """Read a direct INI or the sole INI in a ZIP, without extracting paths."""
    if asset.endswith(".ini"):
        if len(data) > ini_limit:
            raise ValueError(f"INI exceeds the supported size: {asset}")
        return data
    if not asset.endswith(".zip"):
        raise ValueError(f"Unsupported INI asset: {asset}")
    if len(data) > ZIP_LIMIT:
        raise ValueError(f"ZIP exceeds the supported size: {asset}")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = [entry for entry in archive.infolist()
                       if not entry.is_dir() and entry.filename.lower().endswith(".ini")]
            if not entries:
                raise FileNotFoundError(f"INI file is missing from release asset: {asset}")
            if len(entries) != 1:
                raise ValueError(f"ZIP must contain exactly one INI: {asset}")
            entry = entries[0]
            if entry.file_size > ini_limit:
                raise ValueError(f"INI exceeds the supported size: {asset}")
            with archive.open(entry) as stream:
                result = stream.read(ini_limit + 1)
            if len(result) > ini_limit:
                raise ValueError(f"INI exceeds the supported size: {asset}")
            return result
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, zlib.error) as error:
        raise ValueError(f"Invalid INI ZIP: {asset}") from error


@dataclass(frozen=True)
class Feature:
    id: str
    name: str
    description: str
    prior: int
    generator: str
    flags: tuple[str, ...] = ()
    config: dict = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class Catalog:
    features: tuple[Feature, ...]
    default_selection: tuple[str, ...]
    definition: dict = field(compare=False, repr=False)
    _by_id: dict[str, Feature] = field(init=False, compare=False, repr=False)

    def __post_init__(self):
        object.__setattr__(self, "_by_id", {feature.id: feature for feature in self.features})

    @classmethod
    def from_dict(cls, definition: dict):
        if not isinstance(definition, dict) or type(definition.get("schema_version")) is not int:
            raise ValueError("Catalog schema_version must be the integer 2")
        if definition["schema_version"] != SCHEMA_VERSION:
            raise ValueError("Unsupported catalog schema")
        entries = definition.get("variants")
        defaults = definition.get("default_selection")
        if not isinstance(entries, list) or not isinstance(defaults, list):
            raise ValueError("variants and default_selection must be lists")
        features = []
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                raise ValueError("Feature must be an object")
            identifier = entry.get("id")
            if (not isinstance(identifier, str) or not ID_PATTERN.fullmatch(identifier)
                    or identifier == "base" or identifier in seen):
                raise ValueError(f"Invalid, reserved, or duplicate feature ID: {identifier}")
            seen.add(identifier)
            name, description = entry.get("name"), entry.get("description")
            generator, prior = entry.get("generator"), entry.get("prior")
            if not isinstance(name, str) or not name.strip() or not isinstance(description, str):
                raise ValueError(f"name and description must be strings: {identifier}")
            if not isinstance(generator, str) or not generator:
                raise ValueError(f"generator is required: {identifier}")
            if type(prior) is not int or not 0 <= prior <= 2147483647:
                raise ValueError(f"prior must be a nonnegative 32-bit integer: {identifier}")
            flags = entry.get("flags", [])
            if (not isinstance(flags, list) or any(not isinstance(flag, str) for flag in flags)
                    or len(set(flags)) != len(flags)):
                raise ValueError(f"flags must be unique strings: {identifier}")
            features.append(Feature(identifier, name, description, prior, generator, tuple(flags), dict(entry)))
        catalog = cls(tuple(features), tuple(defaults), definition)
        catalog.ordered_selection(defaults)
        return catalog

    @classmethod
    def from_bytes(cls, data: bytes):
        return cls.from_dict(read_json_bytes(data))

    @property
    def by_id(self):
        return self._by_id

    def ordered_selection(self, identifiers):
        identifiers = list(identifiers)
        if any(not isinstance(identifier, str) for identifier in identifiers):
            raise ValueError("Selected IDs must be strings")
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("Duplicate selected feature ID")
        options = self.by_id
        unknown = set(identifiers) - options.keys()
        if unknown:
            raise ValueError(f"Unknown selected feature IDs: {', '.join(sorted(unknown))}")
        return tuple(sorted(identifiers, key=lambda identifier: (options[identifier].prior, identifier)))

    def priority_warnings(self, identifiers):
        groups = defaultdict(list)
        for identifier in self.ordered_selection(identifiers):
            groups[self.by_id[identifier].prior].append(identifier)
        return [
            f"부가기능 prior={prior}가 같습니다: {', '.join(group)}. ID 순서로 연결합니다."
            for prior, group in sorted(groups.items()) if len(group) > 1
        ]


def _validate_record(key, value, label):
    if (not isinstance(key, str) or not key or key != key.strip()
            or any(character in key for character in "=\r\n\0")):
        raise ValueError(f"Invalid INI key in {label}: {key!r}")
    if not isinstance(value, str) or any(character in value for character in "\r\n\0"):
        raise ValueError(f"Invalid INI value in {label}: {key}")


def read_ini_bytes(data: bytes, *, label="INI", allow_empty=False) -> dict[str, str]:
    text = data.decode("utf-8-sig")
    entries = {}
    lines = text.split("\n")
    for index, line in enumerate(lines):
        if index == len(lines) - 1 and line == "":
            continue
        line = line.removesuffix("\r")
        key, separator, value = line.partition("=")
        if not separator:
            raise ValueError(f"Malformed INI line in {label}: {index + 1}")
        _validate_record(key, value, label)
        if key in entries:
            raise ValueError(f"Duplicate INI key in {label}: {key}")
        entries[key] = value
    if not entries and not allow_empty:
        raise ValueError(f"Empty base INI: {label}")
    return entries


def ini_bytes(entries: Mapping[str, str], *, sort_keys=False) -> bytes:
    keys = sorted(entries) if sort_keys else entries
    lines = []
    for key in keys:
        _validate_record(key, entries[key], "output")
        lines.append(f"{key}={entries[key]}\n")
    return BOM + "".join(lines).encode("utf-8")


def compose_bytes(base: bytes, catalog: Catalog, parts: Mapping[str, bytes], identifiers,
                  warning_sink: Callable[[str], None] | None = None) -> bytes:
    selected = catalog.ordered_selection(identifiers)
    entries = read_ini_bytes(base, label="base")
    suffixes = {}
    for identifier in selected:
        if identifier not in parts:
            raise ValueError(f"Missing selected feature file: {identifier}")
        suffixes[identifier] = read_ini_bytes(parts[identifier], label=identifier, allow_empty=True)
        unknown = suffixes[identifier].keys() - entries.keys()
        if unknown:
            raise ValueError(f"Feature {identifier} has unknown base keys: {', '.join(sorted(unknown))}")
    for message in catalog.priority_warnings(selected):
        if warning_sink is None:
            warnings.warn(message, FeaturePriorityWarning, stacklevel=2)
        else:
            warning_sink(message)
    return ini_bytes({
        key: value + "".join(suffixes[identifier].get(key, "") for identifier in selected)
        for key, value in entries.items()
    })


def atomic_write(path: Path, data: bytes):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def validate_tag(tag):
    if not isinstance(tag, str) or not TAG_PATTERN.fullmatch(tag):
        raise ValueError("Tag contains unsupported characters")


def validate_manifest(manifest: dict, catalog: Catalog, tag: str | None = None):
    if not isinstance(manifest, dict) or type(manifest.get("schema_version")) is not int:
        raise ValueError("Invalid manifest schema")
    if manifest["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported manifest schema")
    actual_tag = manifest.get("tag")
    validate_tag(actual_tag)
    if tag is not None and actual_tag != tag:
        raise ValueError("Manifest tag differs from the selected release")
    if not isinstance(manifest.get("target_game_version"), str) or not re.fullmatch(
            r"[0-9]+\.[0-9]+\.[0-9]+", manifest["target_game_version"]):
        raise ValueError("Invalid target game version")
    features = manifest.get("features")
    if not isinstance(features, dict) or set(features) != set(catalog.by_id):
        raise ValueError("Manifest feature IDs differ from the catalog")
    descriptors = [
        ("catalog", manifest.get("catalog"), "variants.json", (f"sc-ko-{actual_tag}-variants.json",), False),
        ("base", manifest.get("base"), "base/global.ini",
         (f"sc-ko-{actual_tag}-base.ini", f"sc-ko-{actual_tag}-base.zip"), True),
    ] + [
        (identifier, descriptor, f"features/{identifier}.ini",
         (f"sc-ko-{actual_tag}-{identifier}.ini", f"sc-ko-{actual_tag}-{identifier}.zip"), True)
        for identifier, descriptor in features.items()
    ]
    for label, descriptor, path, assets, needs_count in descriptors:
        if (not isinstance(descriptor, dict) or descriptor.get("path") != path
                or descriptor.get("asset") not in assets):
            raise ValueError(f"Unexpected manifest file: {label}")
        digest = descriptor.get("sha256")
        if not isinstance(digest, str) or not HASH_PATTERN.fullmatch(digest):
            raise ValueError(f"Invalid checksum: {label}")
        compressed = descriptor["asset"].endswith(".zip")
        if compressed or "asset_sha256" in descriptor:
            asset_digest = descriptor.get("asset_sha256")
            if not isinstance(asset_digest, str) or not HASH_PATTERN.fullmatch(asset_digest):
                raise ValueError(f"Invalid asset checksum: {label}")
            if not compressed and asset_digest != digest:
                raise ValueError(f"Direct asset checksum differs from its content: {label}")
        if needs_count:
            count = descriptor.get("entries")
            if type(count) is not int or not 0 <= count <= 2147483647 or (label == "base" and count == 0):
                raise ValueError(f"Invalid entry count: {label}")
    return manifest
