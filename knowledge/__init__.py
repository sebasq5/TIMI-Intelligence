"""Knowledge closure engine (A0) for FINEX Research 08.3.1."""
from .horn_closure import ClosureResult, compute_horn_closure, support_state_for

__all__ = ["ClosureResult", "compute_horn_closure", "support_state_for"]
