import asyncio
import ipaddress
import socket
from urllib.parse import urlparse

import httpx

ALLOWED_SCHEMES = {"http", "https"}
BLOCKED_HOSTNAMES = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "ip6-localhost"}


def _check_ip_safe(ip_str: str, hostname: str) -> None:
    """Raise ValueError if the IP is in a private/reserved/internal range."""
    ip = ipaddress.ip_address(ip_str)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    ):
        raise ValueError(
            f"IP {ip_str} (resolved from {hostname}) is in a private/reserved range"
        )


def validate_external_url(url: str) -> str:
    """Reject URLs pointing to private/internal networks (SSRF pre-check)."""
    try:
        parsed = urlparse(url)
    except Exception as exc:
        raise ValueError("Invalid URL") from exc

    if parsed.scheme not in ALLOWED_SCHEMES:
        raise ValueError(f"Scheme '{parsed.scheme}' not allowed")

    hostname = parsed.hostname or ""
    if not hostname:
        raise ValueError("URL has no hostname")

    if hostname.lower() in BLOCKED_HOSTNAMES:
        raise ValueError(f"Private hostname not allowed: {hostname}")

    try:
        addr_infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise ValueError(f"Cannot resolve hostname: {hostname}") from exc

    if not addr_infos:
        raise ValueError(f"Cannot resolve hostname: {hostname}")

    for info in addr_infos:
        ip_str = info[4][0]
        _check_ip_safe(ip_str, hostname)

    return url


class _SafeAsyncTransport(httpx.AsyncHTTPTransport):
    """httpx transport that validates all resolved IPs asynchronously at connection time."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host = request.url.host

        # Skip validation for mock:// scheme used in tests
        if request.url.scheme == "mock":
            return await super().handle_async_request(request)

        # Strip brackets from IPv6 literals if present
        clean_host = host.strip("[]")
        is_ip_literal = False
        try:
            ipaddress.ip_address(clean_host)
            is_ip_literal = True
        except ValueError:
            is_ip_literal = False

        if is_ip_literal:
            try:
                _check_ip_safe(clean_host, clean_host)
            except ValueError as exc:
                raise httpx.ConnectError(str(exc), request=request) from exc
        else:
            if clean_host.lower() in BLOCKED_HOSTNAMES:
                raise httpx.ConnectError(
                    f"Private hostname not allowed: {clean_host}", request=request
                )
            loop = asyncio.get_running_loop()
            try:
                addr_infos = await loop.getaddrinfo(clean_host, None)
            except socket.gaierror as exc:
                raise httpx.ConnectError(
                    f"Cannot resolve hostname: {clean_host}", request=request
                ) from exc
            if not addr_infos:
                raise httpx.ConnectError(
                    f"Cannot resolve hostname: {clean_host}", request=request
                )
            for info in addr_infos:
                ip_str = info[4][0]
                try:
                    _check_ip_safe(ip_str, clean_host)
                except ValueError as exc:
                    raise httpx.ConnectError(str(exc), request=request) from exc

        return await super().handle_async_request(request)


def make_safe_async_client(**kwargs) -> httpx.AsyncClient:
    """Return an httpx.AsyncClient with SSRF-safe transport."""
    return httpx.AsyncClient(transport=_SafeAsyncTransport(), **kwargs)
