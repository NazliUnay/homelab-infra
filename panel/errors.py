"""Answers other than success that an action can give."""


class NeedsConfirmation(Exception):
    """The action is allowed, but the person has to agree to its effect first."""


class Refused(Exception):
    """The action cannot run now."""
