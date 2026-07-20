"""Find a Tally server on the local network.

The app machine ("base system") and the machine running Tally may differ — e.g.
Tally on a Windows PC, this app on another device on the same Wi-Fi. This scans
the local /24 subnet for a host answering Tally's HTTP-XML gateway (default port
9000) and reports each one with the companies it has open, so the user can pick
the Tally machine's IP instead of typing it.

Pure-stdlib TCP pre-check (fast, threaded) then a real Tally probe on the few
open ports — a deliberate, user-initiated LAN scan of the user's own network.
"""

from __future__ import annotations

import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Optional

from core.tally.connector import DEFAULT_PORT, ping


def local_ip() -> str:
    """This machine's LAN IP (the 'base system'). Uses a UDP socket to a public
    address to learn the outbound interface; no packets are actually sent."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:  # noqa: BLE001
        return "127.0.0.1"
    finally:
        s.close()


def subnet_hosts(ip: str, prefix: int = 24) -> list[str]:
    """Every host address in ip's /prefix network (excluding network/broadcast)."""
    net = ipaddress.ip_network(f"{ip}/{prefix}", strict=False)
    return [str(h) for h in net.hosts()]


def _port_open(host: str, port: int, timeout: float) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex((host, port)) == 0


@dataclass
class TallyHost:
    ip: str
    port: int
    companies: list[str] = field(default_factory=list)


@dataclass
class ScanResult:
    base_ip: str
    scanned: int
    hosts: list[TallyHost] = field(default_factory=list)


def scan(port: int = DEFAULT_PORT, prefix: int = 24, base_ip: Optional[str] = None,
         connect_timeout: float = 0.3, probe_timeout: float = 2.0,
         max_workers: int = 128) -> ScanResult:
    """Scan the local /prefix subnet for Tally servers on ``port``.

    Two passes: a fast threaded TCP connect to find open ports, then a real Tally
    ``ping`` on those few to confirm it's Tally and read its open companies."""
    base = base_ip or local_ip()
    hosts = subnet_hosts(base, prefix)

    # pass 1: which hosts have the port open at all
    open_hosts: list[str] = []
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        for host, is_open in zip(hosts, ex.map(lambda h: _port_open(h, port, connect_timeout), hosts)):
            if is_open:
                open_hosts.append(host)

    # pass 2: confirm Tally + read companies (only the handful with the port open)
    found: list[TallyHost] = []
    for host in open_hosts:
        pr = ping(host, port, timeout=probe_timeout)
        if pr.reachable:
            found.append(TallyHost(ip=host, port=port, companies=pr.companies))
    return ScanResult(base_ip=base, scanned=len(hosts), hosts=found)
