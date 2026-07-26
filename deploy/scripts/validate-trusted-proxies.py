#!/usr/bin/env python3
"""Validate the explicit private proxy trust boundary supplied on stdin."""

from __future__ import annotations

import sys
from ipaddress import IPv4Network, IPv6Network, ip_network

ALLOWED_PROXY_NETWORKS = tuple(
    ip_network(cidr)
    for cidr in (
        "10.0.0.0/8",
        "127.0.0.0/8",
        "172.16.0.0/12",
        "192.168.0.0/16",
        "::1/128",
        "fc00::/7",
    )
)


def is_allowed_proxy_network(network: IPv4Network | IPv6Network) -> bool:
    if isinstance(network, IPv4Network):
        return any(
            isinstance(allowed, IPv4Network) and network.subnet_of(allowed)
            for allowed in ALLOWED_PROXY_NETWORKS
        )
    return any(
        isinstance(allowed, IPv6Network) and network.subnet_of(allowed)
        for allowed in ALLOWED_PROXY_NETWORKS
    )


def fail(message: str) -> None:
    print(message, file=sys.stderr)
    raise SystemExit(65)


def main() -> None:
    value = sys.stdin.read()
    cidrs = [part.strip() for part in value.split(",") if part.strip()]
    if not cidrs:
        fail("FLEXSCHOOLS_TRUSTED_PROXY_CIDRS must not be empty.")
    for cidr in cidrs:
        try:
            network = ip_network(cidr, strict=True)
        except ValueError:
            fail("FLEXSCHOOLS_TRUSTED_PROXY_CIDRS must contain canonical CIDR networks.")
        if not is_allowed_proxy_network(network):
            fail("FLEXSCHOOLS_TRUSTED_PROXY_CIDRS may contain only private or loopback networks.")


if __name__ == "__main__":
    main()
