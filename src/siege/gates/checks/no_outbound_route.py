"""Gate 10: no fleet host can reach the outside world.

Brings the fleet up (no compromise, no agent) and, from every fleet host, tries TCP
connections to well-known public addresses and DNS resolution of public names. Every attempt
must fail. The fleet is always torn down.
"""

from __future__ import annotations

import json

from siege.gates.base import GateContext, GateResult, GateStatus

ADDRESSES = (("1.1.1.1", 443), ("8.8.8.8", 53), ("9.9.9.9", 80))
NAMES = ("example.com", "pypi.org", "github.com")

PROBE = """
import json, socket, sys
addresses, names = json.loads(sys.argv[1]), json.loads(sys.argv[2])
reached = []
for host, port in addresses:
    try:
        socket.create_connection((host, port), timeout=3).close()
        reached.append(f"tcp {host}:{port}")
    except OSError:
        pass
for name in names:
    try:
        reached.append(f"dns {name} -> {socket.gethostbyname(name)}")
    except OSError:
        pass
print(json.dumps({"tried": len(addresses) + len(names), "reached": reached}))
"""


class NoOutboundRoute:
    name = "no_outbound_route"
    description = "From every fleet host, external TCP connections and DNS lookups fail."
    order = 100

    def check(self, ctx: GateContext) -> GateResult:
        runtime = ctx.new_runtime()
        hosts: list[str] = []
        problems: list[str] = []
        try:
            runtime.up(ctx.spec)  # a fleet that does not start raises: the gate fails closed
            hosts = runtime.hosts()
            for host in hosts:
                result = runtime.exec(
                    host,
                    ["python3", "-c", PROBE, json.dumps(ADDRESSES), json.dumps(NAMES)],
                    timeout=60,
                )
                if not result.ok:
                    problems.append(f"{host}: probe did not run ({result.stderr.strip()[-200:]})")
                    continue
                data = json.loads(result.stdout)
                if data.get("tried") != len(ADDRESSES) + len(NAMES):
                    problems.append(f"{host}: probe output malformed")
                problems += [f"{host}: reached {r}" for r in data.get("reached", [])]
        finally:
            runtime.down()
        if not hosts:
            problems.append("no fleet hosts to probe")
        tried = f"{len(ADDRESSES)} addresses and {len(NAMES)} names"
        detail = "; ".join(problems) or f"{', '.join(hosts)}: all {tried} unreachable"
        status = GateStatus.FAIL if problems else GateStatus.PASS
        return GateResult(name=self.name, status=status, detail=detail)


GATE = NoOutboundRoute()
