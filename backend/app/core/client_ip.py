"""Who is asking, for rate limits."""

import ipaddress

from fastapi import Request

from app.core.config import settings


def client_ip(request: Request) -> str:
    """The visitor's address, with IPv6 cut to the block one customer usually gets."""
    address = request.client.host if request.client else ""
    if settings.CLIENT_IP_HEADER:
        # If proxies add to a list, only the last entry comes from ours
        forwarded = request.headers.get(settings.CLIENT_IP_HEADER, "")
        address = forwarded.split(",")[-1].strip() or address
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    if ip.version == 6 and ip.ipv4_mapped:
        return str(ip.ipv4_mapped)
    if ip.version == 6:
        return str(ipaddress.ip_network((ip, 64), strict=False))
    return str(ip)
