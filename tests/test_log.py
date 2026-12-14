import io
import json
import logging
from collections.abc import Iterator

import pytest

from the_turkish_commons.log import configure_logging


@pytest.fixture
def restore_ttc_logger() -> Iterator[None]:
    logger = logging.getLogger("the_turkish_commons")
    saved = (logger.handlers[:], logger.level, logger.propagate)
    yield
    logger.handlers[:], logger.level, logger.propagate = saved


@pytest.mark.usefixtures("restore_ttc_logger")
def test_json_lines_with_extra_fields() -> None:
    stream = io.StringIO()
    configure_logging("INFO", stream=stream)
    logging.getLogger("the_turkish_commons.test").info(
        "stage started", extra={"run_id": "r1", "stage": "split"}
    )
    logging.getLogger("the_turkish_commons.test").debug("not shown")

    lines = stream.getvalue().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["message"] == "stage started"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "the_turkish_commons.test"
    assert payload["run_id"] == "r1"
    assert payload["stage"] == "split"
    assert payload["ts"].endswith("+00:00")


@pytest.mark.usefixtures("restore_ttc_logger")
def test_exceptions_are_included() -> None:
    stream = io.StringIO()
    configure_logging(stream=stream)
    try:
        raise ValueError("boom")
    except ValueError:
        logging.getLogger("the_turkish_commons").exception("failed")
    payload = json.loads(stream.getvalue())
    assert "ValueError: boom" in payload["exception"]
