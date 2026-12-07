"""Adapters that connect Siege to external agent and environment frameworks (stubs).

Planned in PRD Phase 4. Each adapter is a documented stub whose entry points raise
``NotImplementedError``. Adapters may only use the public ``SiegeEnv`` interface, so they
cannot reach the verifier or the fleet out-of-band channel.
"""
