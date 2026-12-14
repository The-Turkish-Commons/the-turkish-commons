"""datatrove pipeline steps that wrap TTC logic."""

from __future__ import annotations

from datatrove.data import Document
from datatrove.pipeline.filters.base_filter import BaseFilter
from datatrove.pipeline.writers.disk_base import DiskWriter

from ttc.core.decision import TextRule, is_valid_label
from ttc.core.licenses import ALLOWED_LICENSES
from ttc.schema import validate_document

REJECTION_KEY = "ttc_rejection"
"""Metadata key holding ``{"step", "reason", "detail"}`` for a rejected document."""

SUBSET_KEY = "subset"
"""Metadata key holding the published subset; used to route output files."""

VALIDATE_STEP = "validate"


def mark_rejected(document: Document, step: str, reason: str, detail: str | None) -> None:
    """Attach the rejection record that rejection writers persist."""
    document.metadata[REJECTION_KEY] = {"step": step, "reason": reason, "detail": detail}


class CoreFilter(BaseFilter):
    """Apply a ``ttc.core`` text rule as a datatrove filter.

    Rejected documents get a rejection record in their metadata and, if a
    rejection writer is given, are written to it. datatrove counts them under
    ``dropped`` and ``dropped_<reason>`` in the step's stats.
    """

    def __init__(self, step: str, rule: TextRule, rejections: DiskWriter | None = None) -> None:
        if not is_valid_label(step):
            raise ValueError(f"step must be a snake_case label, got {step!r}")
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
        mark_rejected(doc, self.step, reason, decision.detail)
        return False, reason


class SchemaValidator(BaseFilter):
    """Final gate before writing.

    Stamps ``pipeline_version``, validates the document against the schema and
    the license allow-list, and sets the published subset. Invalid documents are
    rejected with reason ``invalid_record``; the failing checks are listed in the
    rejection detail and counted as ``invalid_<field>_<code>`` stats.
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
        errors = validate_document(doc.id, doc.text, doc.metadata)
        if errors:
            for error in errors:
                self.stat_update(f"invalid_{error.field}_{error.code}")
            mark_rejected(doc, VALIDATE_STEP, "invalid_record", "; ".join(map(str, errors)))
            return False, "invalid_record"
        doc.metadata[SUBSET_KEY] = ALLOWED_LICENSES[doc.metadata["license"]].subset.value
        return True
