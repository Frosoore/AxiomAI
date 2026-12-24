"""axiom/errors.py

Exceptions shared by the kernel and the engine (no dependency)."""

from __future__ import annotations


class StepCancelled(Exception):
    """The user stopped the step in progress. Never a mod fault: the kernel lets it
    reach the caller through hooks, slots and patches."""
