"""Framework-independent processing logic.

Everything in this package is plain Python: functions take text (and
explicit parameters) and return results. Nothing here may import
``datatrove`` or ``the_turkish_commons.dt``; ``tests/test_architecture.py`` enforces this.

Keeping the Turkish-specific rules (normalization, PII masking, mojibake
repair, ASCII-Turkish detection) free of the pipeline framework keeps
them easy to unit-test and insulates them from framework API changes.
"""
