"""Local explainable Russian neuro-slop checker."""

from .engine import Report, analyze_text, load_rules

__all__ = ["Report", "analyze_text", "load_rules"]
__version__ = "0.1.0"
