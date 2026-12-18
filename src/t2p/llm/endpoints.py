"""Checking an endpoint URL a firm gives us before the server ever connects to it.

A firm's openai-compatible ``base_url`` makes this server send HTTP requests wherever the firm
says. Unchecked, that reaches internal services and cloud metadata (server-side request
forgery). So a firm's URL must be https and resolve only to public addresses, unless an
operator listed its host in ``LLM_FIRM_ALLOWED_BASE_URL_HOSTS``.

Known limit: the check runs when the settings are saved. A host whose DNS later changes to a
private address is not re-checked; operators who need that guarantee should allowlist hosts
and route egress through a proxy.
"""

import ipaddress
import socket
from collections.abc import Callable, Iterable
from urllib.parse import urlsplit

Resolve = Callable[[str, int], Iterable[str]]


class UnsafeEndpointError(ValueError):
    pass


def _resolve(host: str, port: int) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]


def check_base_url(url: str, allowed_hosts: frozenset[str], *, resolve: Resolve = _resolve) -> str:
    """``url`` unchanged if it is safe to call, else ``UnsafeEndpointError`` saying why."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise UnsafeEndpointError(f"base_url is not a valid URL: {error}") from error
    host = (parts.hostname or "").lower()
    if parts.scheme not in {"http", "https"} or not host:
        raise UnsafeEndpointError("base_url must be an absolute http(s) URL")
    if parts.username or parts.password:
        raise UnsafeEndpointError("base_url must not contain credentials; send api_key instead")
    if host in allowed_hosts:
        return url
    if parts.scheme != "https":
        raise UnsafeEndpointError("base_url must use https")

    try:
        addresses = list(resolve(host, port or 443))
    except OSError as error:
        raise UnsafeEndpointError(f"base_url host {host!r} does not resolve") from error
    if not addresses:
        raise UnsafeEndpointError(f"base_url host {host!r} does not resolve")
    for address in addresses:
        if not ipaddress.ip_address(address.split("%", 1)[0]).is_global:
            raise UnsafeEndpointError(
                f"base_url host {host!r} is not a public address; "
                "ask the operator to allow it if it is your own server"
            )
    return url
