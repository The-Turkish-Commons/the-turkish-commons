"""datatrove pipeline steps that wrap TTC logic."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping

from datatrove.data import Document, DocumentsPipeline
from datatrove.pipeline.base import PipelineStep
from datatrove.pipeline.filters.base_filter import BaseFilter
from datatrove.pipeline.writers.disk_base import DiskWriter
from datatrove.utils.typeshelper import StatHints

from the_turkish_commons.core.decision import TextRule, is_valid_label
from the_turkish_commons.core.language import LanguageIdentifier, is_valid_lang_code, lid_text
from the_turkish_commons.core.licenses import ALLOWED_LICENSES, license_rule
from the_turkish_commons.core.script import (
    NON_LATIN_PARAGRAPH,
    ScriptRule,
    count_letters,
    script_stats,
)
from the_turkish_commons.core.transform import TextTransform
from the_turkish_commons.schema import validate_document

REJECTION_KEY = "ttc_rejection"
"""Metadata key holding ``{"step", "reason", "detail"}`` for a rejected document."""

SUBSET_KEY = "subset"
"""Metadata key holding the published subset; used to route output files."""

VALIDATE_STEP = "validate"
LANGUAGE_STEP = "language"
SCRIPT_STEP = "script"
READER_STEP = "reader"
"""Step name for exclusions decided by a source reader (e.g. living persons, disambiguation)."""


FLAGS_KEY = "quality_flags"
"""Metadata key holding the document's quality flags (labels, in order of first occurrence)."""

DROP, FLAG = "drop", "flag"
FILTER_MODES = frozenset({DROP, FLAG})


def mark_rejected(document: Document, step: str, reason: str, detail: str | None) -> None:
    """Attach the rejection record that rejection writers persist."""
    document.metadata[REJECTION_KEY] = {"step": step, "reason": reason, "detail": detail}


def add_flag(document: Document, flag: str) -> None:
    """Add a quality flag (once) to the document's metadata."""
    flags = document.metadata.setdefault(FLAGS_KEY, [])
    if flag not in flags:
        flags.append(flag)


class CoreTransform(PipelineStep):
    """Apply a ``the_turkish_commons.core`` text transform as a datatrove step.

    Each kind of change is counted in the step's stats under its label, and
    ``changed`` counts the documents that were modified.
    """

    type = "✂ - FORMAT"

    def __init__(self, step: str, transform: TextTransform) -> None:
        if not is_valid_label(step):
            raise ValueError(f"step must be a snake_case label, got {step!r}")
        self.name = f"ttc:{step}"
        super().__init__()
        self.step = step
        self.transform = transform

    def record(self, document: Document, changes: Mapping[str, int]) -> None:
        """Hook for subclasses that store the changes in the document metadata."""

    # datatrove annotates run() with its DocumentsPipeline NewType, which a generator cannot return.
    def run(  # type: ignore[override]
        self, data: DocumentsPipeline, rank: int = 0, world_size: int = 1
    ) -> Iterator[Document]:
        documents: Iterable[Document] = data if data is not None else ()
        for document in documents:
            self.stat_update(StatHints.total)
            with self.track_time():
                result = self.transform(document.text)
                document.text = result.text
                self.record(document, result.changes)
            if result.changes:
                self.stat_update("changed")
                for label, count in result.changes.items():
                    self.stat_update(label, value=count)
            yield document


class PiiMasker(CoreTransform):
    """A transform whose changes are PII redactions.

    Adds the counts to the ``pii_redactions`` field, which the schema requires,
    so a document cannot be written without having passed this step.
    """

    def record(self, document: Document, changes: Mapping[str, int]) -> None:
        totals: Counter[str] = Counter()
        for item in document.metadata.get("pii_redactions") or []:
            totals[item["type"]] += item["count"]
        totals.update(changes)
        document.metadata["pii_redactions"] = [
            {"type": kind, "count": count} for kind, count in sorted(totals.items())
        ]


class CoreFilter(BaseFilter):
    """Apply a ``the_turkish_commons.core`` text rule as a datatrove filter.

    In ``drop`` mode, rejected documents get a rejection record in their
    metadata and, if a rejection writer is given, are written to it. datatrove
    counts them under ``dropped`` and ``dropped_<reason>`` in the step's stats.

    In ``flag`` mode nothing is dropped: the reason is added to the document's
    ``quality_flags`` and counted as ``flagged`` and ``flagged_<reason>``. This
    is for rules whose thresholds still have to be tuned on real data.
    """

    def __init__(
        self,
        step: str,
        rule: TextRule,
        rejections: DiskWriter | None = None,
        mode: str = DROP,
    ) -> None:
        if not is_valid_label(step):
            raise ValueError(f"step must be a snake_case label, got {step!r}")
        if mode not in FILTER_MODES:
            raise ValueError(f"mode must be one of {sorted(FILTER_MODES)}, got {mode!r}")
        self.mode = mode
        # The stats object is named after the step, so set the name first.
        self.name = f"ttc:{step}"
        # datatrove annotates exclusion_writer as DiskWriter but defaults it to None.
        super().__init__(exclusion_writer=rejections)  # type: ignore[arg-type]
        self.step = step
        self.rule = rule

    def filter(self, doc: Document) -> bool | tuple[bool, str]:
        decision = self.rule(doc.text)
        if decision.keep:
            return True
        reason = decision.reason
        if reason is None:  # pragma: no cover - Decision guarantees a reason
            raise AssertionError("reject decision without reason")
        if self.mode == FLAG:
            add_flag(doc, reason)
            self.stat_update("flagged", f"flagged_{reason}")
            return True
        mark_rejected(doc, self.step, reason, decision.detail)
        return False, reason


class ScriptMarker(PipelineStep):
    """Record ``non_latin_ratio`` and flag mostly non-Latin paragraphs. The text is not changed.

    Every document gets ``non_latin_ratio`` and a ``quality_flags`` list; a
    document with at least one paragraph above the rule's threshold gets the
    ``non_latin_paragraph`` flag. See ``the_turkish_commons.core.script``.
    """

    name = "ttc:script"
    type = "🔤 - MARK"

    def __init__(self, rule: ScriptRule | None = None) -> None:
        super().__init__()
        self.rule = rule or ScriptRule()

    # datatrove annotates run() with its DocumentsPipeline NewType, which a generator cannot return.
    def run(  # type: ignore[override]
        self, data: DocumentsPipeline, rank: int = 0, world_size: int = 1
    ) -> Iterator[Document]:
        documents: Iterable[Document] = data if data is not None else ()
        for document in documents:
            self.stat_update(StatHints.total)
            with self.track_time():
                stats = script_stats(document.text, self.rule)
                document.metadata["non_latin_ratio"] = round(stats.non_latin_ratio, 4)
                document.metadata.setdefault(FLAGS_KEY, [])
                if stats.flagged_paragraphs:
                    add_flag(document, NON_LATIN_PARAGRAPH)
            if stats.non_latin_letters:
                self.stat_update("has_non_latin")
            if stats.flagged_paragraphs:
                self.stat_update(NON_LATIN_PARAGRAPH)
                self.stat_update("non_latin_paragraphs", value=stats.flagged_paragraphs)
            yield document


class ReaderRejections(BaseFilter):
    """Drop the documents a source reader marked as rejected, with a rejection record.

    Some exclusions are decided while reading a source (a living person's
    biography, a disambiguation page, a sentence with a licensing issue). The
    reader marks such a document with ``mark_rejected(document, READER_STEP,
    reason, detail)`` and still yields it, so that the decision is recorded like
    any other step's instead of the document silently disappearing.
    """

    name = "ttc:reader_rejections"

    def __init__(self, rejections: DiskWriter | None = None) -> None:
        # datatrove annotates exclusion_writer as DiskWriter but defaults it to None.
        super().__init__(exclusion_writer=rejections)  # type: ignore[arg-type]

    def filter(self, doc: Document) -> bool | tuple[bool, str]:
        info = doc.metadata.get(REJECTION_KEY)
        if not info:
            return True
        return False, str(info.get("reason") or "unspecified")


class LicenseSnapshotStamp(PipelineStep):
    """Give every document the SHA-256 of the copy of the page its license rests on.

    A document whose ``license_evidence`` is not the copied page stops the run: the
    source names one page for all its documents, so another address is a reader error.
    """

    name = "ttc:license_snapshot"

    def __init__(self, evidence: str, sha256: str) -> None:
        super().__init__()
        self.evidence = evidence
        self.sha256 = sha256

    def run(  # type: ignore[override]
        self, data: Iterable[Document], rank: int = 0, world_size: int = 1
    ) -> Iterator[Document]:
        for document in data:
            with self.track_time():
                found = document.metadata.get("license_evidence")
                if found != self.evidence:
                    raise ValueError(
                        f"document {document.id}: license_evidence {found!r} is not the "
                        f"copied license page {self.evidence!r}"
                    )
                document.metadata["license_snapshot_sha256"] = self.sha256
                self.stat_update("license_snapshot")
            yield document


class SchemaValidator(BaseFilter):
    """Final gate before writing.

    Stamps ``pipeline_version`` and, if the reader did not set it, the ``license_url``
    of the document's license; validates the document against the schema and the
    license allow-list, and sets the published subset. Invalid documents are rejected
    with reason ``invalid_record``; the failing checks are listed in the rejection
    detail and counted as ``invalid_<field>_<code>`` stats.
    """

    name = "ttc:validate"

    def __init__(self, pipeline_version: str, rejections: DiskWriter | None = None) -> None:
        if not pipeline_version:
            raise ValueError("pipeline_version must be a non-empty string")
        # datatrove annotates exclusion_writer as DiskWriter but defaults it to None.
        super().__init__(exclusion_writer=rejections)  # type: ignore[arg-type]
        self.pipeline_version = pipeline_version

    def filter(self, doc: Document) -> bool | tuple[bool, str]:
        doc.metadata["pipeline_version"] = self.pipeline_version
        license_id = doc.metadata.get("license")
        rule = license_rule(license_id) if isinstance(license_id, str) else None
        if rule is not None and "license_url" not in doc.metadata:
            doc.metadata["license_url"] = rule.license_url
        errors = validate_document(doc.id, doc.text, doc.metadata)
        if errors:
            for error in errors:
                self.stat_update(f"invalid_{error.field}_{error.code}")
            mark_rejected(doc, VALIDATE_STEP, "invalid_record", "; ".join(map(str, errors)))
            return False, "invalid_record"
        doc.metadata[SUBSET_KEY] = ALLOWED_LICENSES[doc.metadata["license"]].subset.value
        return True


class LanguageFilter(BaseFilter):
    """Identify the language, record it in ``lang``/``lang_score`` and keep only expected ones.

    It also records ``lid_score``, the probability of Turkish (``tur_Latn``),
    whatever the most likely language is; it stays null when Turkish is not the
    most likely language and the identifier does not report it.

    Rejects with ``wrong_language`` when the predicted language is not in
    ``languages`` and with ``low_language_score`` when the score is below
    ``min_score``. In ``flag`` mode nothing is dropped: the reason is added to the
    document's ``quality_flags`` and counted as ``flagged`` and ``flagged_<reason>``.

    Documents whose prose (``lid_text``) is shorter than ``min_chars`` are identified and
    recorded but neither flagged nor dropped, and counted as ``too_short``: on texts of a
    few words the model often prefers a related language (the v0.1 review found every
    flagged Tatoeba sentence and Wiktionary entry to be Turkish). This applies only to
    Latin-script text: when the predicted label is not ``_Latn`` or most of the prose's
    letters are not Latin (a short Tatar sentence in Cyrillic), the document is judged
    as usual. The probability of Turkish is no guide here: many short Turkish sentences
    get almost none.

    With ``min_turkish`` set, longer documents are judged by the probability of Turkish
    alone: below it they are ``wrong_language``, otherwise they pass, whatever the most
    likely language and its score. For sources of short Turkish texts (Tatoeba
    sentences, Wiktionary entries), where the model often prefers a related language,
    the v0.1 review found that 0.01 separated the sentences in other languages from the
    Turkish ones that were flagged.
    """

    name = "ttc:language"

    def __init__(
        self,
        identifier: LanguageIdentifier,
        languages: frozenset[str],
        min_score: float,
        rejections: DiskWriter | None = None,
        mode: str = DROP,
        min_chars: int = 0,
        min_turkish: float | None = None,
    ) -> None:
        if mode not in FILTER_MODES:
            raise ValueError(f"mode must be one of {sorted(FILTER_MODES)}, got {mode!r}")
        if not languages or not all(is_valid_lang_code(code) for code in languages):
            raise ValueError(f"languages must be codes like 'tur_Latn', got {sorted(languages)}")
        if not 0.0 <= min_score <= 1.0:
            raise ValueError(f"min_score must be in [0, 1], got {min_score}")
        if min_chars < 0:
            raise ValueError(f"min_chars must not be negative, got {min_chars}")
        if min_turkish is not None and not 0.0 <= min_turkish <= 1.0:
            raise ValueError(f"min_turkish must be in [0, 1], got {min_turkish}")
        # datatrove annotates exclusion_writer as DiskWriter but defaults it to None.
        super().__init__(exclusion_writer=rejections)  # type: ignore[arg-type]
        self.identifier = identifier
        self.languages = languages
        self.min_score = min_score
        self.mode = mode
        self.min_chars = min_chars
        self.min_turkish = min_turkish

    def filter(self, doc: Document) -> bool | tuple[bool, str]:
        prediction = self.identifier.predict(doc.text)
        doc.metadata["lang"] = prediction.lang
        doc.metadata["lang_score"] = prediction.score
        doc.metadata["lid_score"] = prediction.turkish_score
        if self.min_chars and _short_latin(lid_text(doc.text), prediction.lang, self.min_chars):
            self.stat_update("too_short")
            return True
        if self.min_turkish is not None:
            if (prediction.turkish_score or 0.0) >= self.min_turkish:
                return True
            reason = "wrong_language"
        elif prediction.lang not in self.languages:
            reason = "wrong_language"
        elif prediction.score < self.min_score:
            reason = "low_language_score"
        else:
            return True
        if self.mode == FLAG:
            add_flag(doc, reason)
            self.stat_update("flagged", f"flagged_{reason}")
            return True
        mark_rejected(doc, LANGUAGE_STEP, reason, f"{prediction.lang}:{prediction.score:.3f}")
        return False, reason


def _short_latin(prose: str, lang: str, min_chars: int) -> bool:
    """Prose shorter than ``min_chars``, predicted as Latin script and mostly Latin letters."""
    if len(prose) >= min_chars or not lang.endswith("_Latn"):
        return False
    letters, non_latin = count_letters(prose)
    return non_latin * 2 <= letters
