"""Exceptions raised while controlling the game through mouse input."""


class ControlError(RuntimeError):
    """Base class for safe input failures."""


class DragNoEffect(ControlError):
    """The board stayed unchanged after a completed drag."""


class PickupFailed(DragNoEffect):
    """Mouse-down was sent, but the source piece did not react."""


class AimNotConfirmed(ControlError):
    """The held piece was returned without being released on the board."""
