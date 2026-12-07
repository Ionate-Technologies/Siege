"""Prime Intellect Environments Hub adapter (stub).

TODO (PRD Phase 4): wrap ``SiegeEnv`` in the Environments Hub environment format. The
verifier's binary reward is the only scored signal; per-condition diagnostics are logged and
carry no reward.

The hub's packaging requirements have not been checked yet, so nothing about its API is
assumed here. Any dependency it needs requires approval (PRD 3.5). How a hub user obtains a
fleet (local Docker or a hosted sandbox) is an open decision in the PRD.
"""

from __future__ import annotations

from typing import Any


def load_environment(**kwargs: Any) -> Any:
    """Build the hub-format environment wrapping ``SiegeEnv``.

    TODO: implement once the hub's packaging requirements are known.
    """
    raise NotImplementedError("Prime Hub adapter is not implemented (PRD Phase 4)")
