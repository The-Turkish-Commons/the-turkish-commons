"""Kadıköy Open Data Portal's CC BY 4.0 HTML adapter."""

from dataclasses import replace

from the_turkish_commons.sources.catalog_quality import catalog_filters
from the_turkish_commons.sources.open_web import source_spec

SOURCE = replace(source_spec("kadikoy"), filters=catalog_filters)
