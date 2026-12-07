"""Shared pydantic base class for Siege's data types."""

from pydantic import BaseModel, ConfigDict, JsonValue

__all__ = ["FrozenModel", "JsonValue", "Params"]

Params = dict[str, JsonValue]
"""Free-form JSON parameters attached to a spec item or plugin."""


class FrozenModel(BaseModel):
    """Immutable pydantic model that rejects unknown fields.

    Every Siege data type derives from this so specs, reports and trajectory records cannot be
    changed after creation and typos in YAML or JSON fail loudly.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")
