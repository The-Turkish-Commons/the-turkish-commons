"""The example run configurations in configs/ stay valid as the code changes."""

from __future__ import annotations

from pathlib import Path

import pytest

from the_turkish_commons.config import load_config
from the_turkish_commons.sources.registry import get_source

NOT_RUN_CONFIGS = {"commoncrawl_domains.toml"}
"""Files in configs/ that are not run configurations (tested in test_domain_reviews.py)."""
CONFIGS = sorted(
    path
    for path in (Path(__file__).resolve().parents[1] / "configs").glob("*.toml")
    if path.name not in NOT_RUN_CONFIGS
)


def test_there_are_example_configs() -> None:
    assert len(CONFIGS) >= 6


@pytest.mark.parametrize("path", CONFIGS, ids=lambda path: path.name)
def test_example_config_parses(path: Path) -> None:
    config = load_config(path)
    page = get_source(config.source).license_page
    assert (config.license_snapshot is None) == (page is None)
