"""Thin adapters that expose ``ttc.core`` logic as datatrove pipeline steps.

This is the only package allowed to import ``datatrove``. Adapters should
contain no processing rules of their own: they translate between
datatrove ``Document`` objects and ``ttc.core`` functions, update stats
and route rejected documents.
"""
