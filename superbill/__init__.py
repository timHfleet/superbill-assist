"""Superbill Assist: catches the documentation gaps that get medical claims denied."""
import json
from importlib.resources import files

from .engine import Analysis, Alert, Code, analyze, apply_answer, superbill_text

__all__ = ["Analysis", "Alert", "Code", "analyze", "apply_answer", "superbill_text", "load_sample_visits"]


def load_sample_visits() -> dict:
    """Invented demo visits (no real patient data): {"notes": {...}, "visits": {...}}."""
    return json.loads(files(__package__).joinpath("data/sample_visits.json").read_text(encoding="utf-8"))
