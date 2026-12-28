"""Sources that ``ttc run`` can process.

A source is described by a ``SourceSpec``: how to read its raw files, which
filters its documents go through (and which of them only flag), which options
its configuration may set, which inputs are side data rather than documents and
which web page its license rests on.
Built-in sources are listed in ``BUILTIN_SOURCES`` and imported on first use.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from datatrove.pipeline.base import PipelineStep

from the_turkish_commons.core.decision import TextRule
from the_turkish_commons.core.language import LanguageIdentifier

BUILTIN_SOURCES: dict[str, str] = {
    "commoncrawl": "the_turkish_commons.sources.commoncrawl",
    "fedora_docs": "the_turkish_commons.sources.fedora_docs",
    "jsonl": "the_turkish_commons.sources.jsonl",
    **{
        f"journal_{key}": "the_turkish_commons.sources.journal"
        for key in (
            "zemin",
            "dede_korkut",
            "nesir",
            "language_and_awareness",
            "turk_dunyasi_ve_turkce_ogretimi",
            "ijesos",
            "turkad",
            "sosyal_gelisim",
            "dil_ve_kultur_calismalari",
            "tdei",
            "burana",
            "tamga",
            "jomra",
            "ulakdil",
            "sublime_porte",
            "turkeri",
            "balkan_spectrum",
            "ulakbilge",
            "idil",
            "tead",
            "tarih_tetkikleri",
            "sportif_bakis",
            "nortis",
            "ated",
            "aharde",
            "atlantis",
            "turmr",
            "fsm",
            "ibn_haldun",
        )
    },
    "mevzuat": "the_turkish_commons.sources.mevzuat",
    "open_web_kadikoy": "the_turkish_commons.sources.open_web_kadikoy",
    "open_web_konya": "the_turkish_commons.sources.open_web_konya",
    "open_web_kilavuzlar": "the_turkish_commons.sources.open_web_kilavuzlar",
    "open_web_tuzla": "the_turkish_commons.sources.open_web_tuzla",
    "open_web_zemin": "the_turkish_commons.sources.open_web_zemin",
    "oss_docs": "the_turkish_commons.sources.oss_docs",
    "openstreetmap_wiki": "the_turkish_commons.sources.openstreetmap_wiki",
    "tatoeba": "the_turkish_commons.sources.tatoeba",
    "wikibooks": "the_turkish_commons.sources.wikibooks",
    "wikipedia": "the_turkish_commons.sources.wikipedia",
    "wikisource": "the_turkish_commons.sources.wikisource",
    "wikivoyage": "the_turkish_commons.sources.wikivoyage",
    "wiktionary": "the_turkish_commons.sources.wiktionary",
    "zenodo": "the_turkish_commons.sources.zenodo",
}
"""Source name -> module defining ``SOURCE``, or ``SOURCES`` (name -> spec) for a module that
defines several sources (the journals)."""


@dataclass(frozen=True)
class SourceInputs:
    """The raw files of one run, as given to a source's reader."""

    raw_dir: Path
    files: tuple[str, ...]
    """Document file names inside ``raw_dir``, in configuration order (no side inputs)."""
    paths_file: Path
    """A file listing ``files``, one per line, for datatrove readers' ``paths_file``."""
    snapshot: str = ""
    """The run's snapshot (the source's own date or version, from the configuration)."""
    identifier: LanguageIdentifier | None = None
    """The run's language model (its ``[language]`` section), checked against its SHA-256;
    for readers that keep only the Turkish parts of a document."""


@dataclass(frozen=True, slots=True)
class LicensePage:
    """The web page a source's ``license_evidence`` names (``docs/provenance.md``).

    Each run keeps a dated copy of it, made with ``ttc license-snapshot``.
    """

    evidence: str
    """The address every document of the source carries as ``license_evidence``."""
    copy_from: str | None = None
    """The address to copy, if not ``evidence``: e.g. the frame that holds a law's text."""

    @property
    def url(self) -> str:
        """The address that is copied."""
        return self.copy_from or self.evidence


def _no_filters(options: Mapping[str, Any]) -> Sequence[tuple[str, TextRule]]:
    return ()


def _no_side_inputs(options: Mapping[str, Any]) -> frozenset[str]:
    return frozenset()


@dataclass(frozen=True)
class SourceSpec:
    name: str
    description: str
    source_id: Callable[[Mapping[str, Any]], str]
    """The ``source_id`` every kept document of a run carries."""
    build_reader: Callable[[SourceInputs, Mapping[str, Any]], PipelineStep]
    filters: Callable[[Mapping[str, Any]], Sequence[tuple[str, TextRule]]] = _no_filters
    flag_steps: frozenset[str] = frozenset()
    """Filter steps that add their reason to ``quality_flags`` instead of dropping documents."""
    side_inputs: Callable[[Mapping[str, Any]], frozenset[str]] = _no_side_inputs
    """Input file names the reader uses as side data (e.g. a lookup table), not as documents.
    They are raw inputs like the others (downloaded or copied, checked, recorded in the
    manifest) but are left out of ``SourceInputs.files``."""
    required_options: frozenset[str] = frozenset()
    optional_options: frozenset[str] = frozenset()
    license_page: LicensePage | None = None
    """The page the source's license rests on, if it is a web page. A run of the source
    then needs a copy of it (``license_snapshot`` in the configuration)."""

    def check_options(self, options: Mapping[str, Any]) -> None:
        missing = sorted(self.required_options - options.keys())
        unknown = sorted(options.keys() - self.required_options - self.optional_options)
        problems = [f"missing {missing}"] * bool(missing) + [f"unknown {unknown}"] * bool(unknown)
        if problems:
            raise ValueError(f"source {self.name!r} options: " + "; ".join(problems))


def available_sources() -> list[str]:
    return sorted(BUILTIN_SOURCES)


def get_source(name: str) -> SourceSpec:
    module_name = BUILTIN_SOURCES.get(name)
    if module_name is None:
        raise ValueError(f"unknown source {name!r}; available: {available_sources()}")
    module = importlib.import_module(module_name)
    several = getattr(module, "SOURCES", None)
    spec = several.get(name) if isinstance(several, Mapping) else getattr(module, "SOURCE", None)
    if not isinstance(spec, SourceSpec) or spec.name != name:
        raise TypeError(f"{module_name} must define the SourceSpec named {name!r}")
    return spec
