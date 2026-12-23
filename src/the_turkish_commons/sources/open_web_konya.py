"""Konya Open Data Portal's CC BY 4.0 HTML adapter."""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

from datatrove.pipeline.filters.gopher_repetition_filter import GopherRepetitionFilter, get_n_grams
from datatrove.utils.text import split_into_words

from the_turkish_commons.core.decision import KEEP, Decision, TextRule, reject
from the_turkish_commons.sources.commoncrawl import (
    FINEWEB2_TUR,
    LANGUAGE,
    _datatrove_rule,
    _filters,
)
from the_turkish_commons.sources.open_web import source_spec


def _catalog_filters(options: Mapping[str, Any]) -> Sequence[tuple[str, TextRule]]:
    """Retain the standard repetition thresholds, but require actual top-gram recurrence."""
    config = FINEWEB2_TUR
    other_repetition = _datatrove_rule(
        GopherRepetitionFilter(
            language=LANGUAGE,
            dup_para_frac=0,
            dup_line_char_frac=0,
            dup_para_char_frac=0,
            dup_line_frac=config["dup_line_frac"],
            top_n_grams=(),  # type: ignore[arg-type]  # DataTrove allows empty sequences.
            dup_n_grams=config["dup_n_grams"],
        )
    )

    def repetition(text: str) -> Decision:
        decision = other_repetition(text)
        if not decision.keep:
            return decision
        words = split_into_words(text, LANGUAGE)
        for n, threshold in config["top_n_grams"]:
            counts = Counter(get_n_grams(words, n))
            if not counts:
                continue
            gram, count = counts.most_common(1)[0]
            if count > 1 and len(gram) * count / len(text) > threshold:
                return reject(f"top_{n}_gram")
        return KEEP

    return tuple(
        (name, repetition if name == "gopher_repetition" else rule)
        for name, rule in _filters(options)
    )


SOURCE = replace(source_spec("konya"), filters=_catalog_filters)
