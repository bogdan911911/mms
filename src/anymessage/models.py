from dataclasses import dataclass


@dataclass(frozen=True)
class Activation:
    """Represents an activation (email order) returned by the API."""

    id: str
    email: str
