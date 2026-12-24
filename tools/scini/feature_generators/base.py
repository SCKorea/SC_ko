"""Lightweight specification and execution context for feature suffix generators."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from ..features import Feature

T = TypeVar("T")

ROOT_DIR = Path(__file__).resolve().parent.parent.parent.parent
TOOLS_DIR = ROOT_DIR / "tools"


@dataclass(frozen=True)
class GenerationContext:
    """Shared read-only inputs and per-run memoization cache passed to generators."""

    original: dict[str, str]
    translated: dict[str, str]
    dataforge_dir: Path | None = None
    repo_root: Path = ROOT_DIR
    input_bytes: Mapping[str, bytes] = field(default_factory=dict)
    _state: dict[str, Any] = field(default_factory=dict, init=False, repr=False, compare=False)

    def get_or_compute(self, key: str, factory: Callable[[], T]) -> T:
        """Return a per-run cached value for *key*, computing it once via *factory*."""
        if key not in self._state:
            self._state[key] = factory()
        return self._state[key]

    def has_state(self, key: str) -> bool:
        """Return True if *key* has already been computed in this run's shared cache."""
        return key in self._state

    @property
    def base_ini(self) -> dict[str, str]:
        """Merged base map (translated with English fallback), cached per run."""
        return self.get_or_compute(
            "core:base_ini",
            lambda: {key: self.translated.get(key) or value for key, value in self.original.items()},
        )

    def require_dataforge(self, feature: Feature) -> Path:
        """Return ``dataforge_dir`` or raise :class:`ValueError` if unavailable."""
        if self.dataforge_dir is None:
            raise ValueError(f"DataForge is required for feature {feature.id}")
        return self.dataforge_dir

    def read_input(self, relative_path: str) -> bytes:
        """Return bytes for a repo-relative POSIX input path, preferring pre-read ``input_bytes``."""
        if relative_path in self.input_bytes:
            return self.input_bytes[relative_path]
        return (self.repo_root / relative_path).read_bytes()

    def read_input_text(self, relative_path: str, *, encoding: str = "utf-8-sig") -> str:
        """Decode a repo-relative POSIX input file via :meth:`read_input`."""
        return self.read_input(relative_path).decode(encoding)


@dataclass(frozen=True)
class FeatureSpec:
    """Declarative specification for one append-only feature suffix generator."""

    name: str
    generate: Callable[[Feature, GenerationContext], Mapping[str, str]]
    requires_dataforge: bool = False
    allowed_flags: frozenset[str] = frozenset()
    requires_flags: bool = False
    input_paths: tuple[str, ...] = ()
    validator: Callable[[Feature], None] | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError("FeatureSpec name must be a non-empty string")
        if self.requires_flags and not self.allowed_flags:
            raise ValueError(f"FeatureSpec {self.name!r} requires flags but allowed_flags is empty")

    def validate(self, feature: Feature) -> None:
        """Validate a catalog :class:`Feature` entry configured for this generator."""
        if not self.allowed_flags:
            if feature.flags:
                raise ValueError(f"Unexpected flags for {self.name}: {feature.id}")
        elif (self.requires_flags and not feature.flags) or any(
            flag not in self.allowed_flags for flag in feature.flags
        ):
            raise ValueError(f"Invalid {self.name} flags: {feature.id}")
        if self.validator is not None:
            self.validator(feature)
