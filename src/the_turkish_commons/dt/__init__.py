"""Thin adapters that expose ``the_turkish_commons.core`` logic as datatrove pipeline steps.

This is the only package allowed to import ``datatrove``. Adapters should
contain no processing rules of their own: they translate between
datatrove ``Document`` objects and ``the_turkish_commons.core`` functions, update stats
and route rejected documents.
"""
