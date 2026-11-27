"""Pipeline: research -> team discovery -> scoring -> drafting. Each step writes typed rows to the DB."""

from .runner import STEPS, run_company

__all__ = ["STEPS", "run_company"]
