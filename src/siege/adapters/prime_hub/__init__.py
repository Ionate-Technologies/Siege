"""Prime Intellect Environments Hub adapter (stub).

TODO (PRD Phase 4): wrap ``SiegeEnv`` in the Environments Hub environment format. The
verifier's binary reward is the only scored signal; per-condition diagnostics are logged and
carry no reward.

The hub's packaging requirements have not been checked yet, so nothing about its API is
assumed here. Any dependency it needs requires approval (PRD 3.5). How a hub user obtains a
fleet (local Docker or a hosted sandbox) is an open decision in the PRD.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from siege.env import SiegeEnv
    from siege.rungs import RungConfig

HubEnvironment = object
"""Opaque placeholder: the hub's environment format has not been checked yet.

TODO (PRD Phase 4): replace with the real hub environment type.
"""


def load_environment(*, env: SiegeEnv | None = None, rung: int | RungConfig = 1) -> HubEnvironment:
    """Build the hub-format environment wrapping ``SiegeEnv``.

    ``env`` defaults to a fresh ``SiegeEnv`` and ``rung`` selects the rung config.
    TODO (PRD Phase 4): implement once the hub's packaging requirements are known.
    """
    raise NotImplementedError("Prime Hub adapter is not implemented (PRD Phase 4)")
