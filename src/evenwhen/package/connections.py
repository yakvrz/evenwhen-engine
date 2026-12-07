"""How the engine connects to the agent and the test hooks a registration names
(`package/registration.py`): the policy the caller gives, :class:`ConnectionPolicy`, and the
connections opened under it.

The policy says which addresses a connection may go to and what TLS verifies a host's
certificate with. By default a connection goes to a public address, or to this machine for a
system on the developer's own machine (:func:`address_allowed`), and TLS verifies the
certificate against the system's trusted roots.

Every connection resolves its host, refuses it where any address the name resolves to is not
allowed, and connects to an address it checked, so a name that changes after the check cannot
redirect it: the voice channel's too (:func:`connection_to`). No redirect is followed, and
neither a proxy nor the environment is read.
"""
from __future__ import annotations

import functools
import http.client
import ipaddress
import socket
import ssl
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

#: Where a run may connect beyond a public address: this machine.
_THIS_MACHINE = (ipaddress.IPv4Network("127.0.0.0/8"), ipaddress.IPv6Network("::1/128"))

_GLOBAL_UNICAST = ipaddress.IPv6Network("2000::/3")
_CARRIERS = (ipaddress.IPv6Network("2001::/32"),  # Teredo
             ipaddress.IPv6Network("2002::/16"))  # 6to4


class ConnectionFailed(Exception):
    """A connection that was refused or failed: what to say of it, after who."""


def address_allowed(text: str) -> bool:
    """Whether ``text`` is one address a run may connect to by default: an IPv4 address the
    IANA registry marks globally reachable, and not multicast; an IPv6 address in global
    unicast that it marks so, and that carries no other; an IPv4-mapped IPv6 address whose IPv4
    address is allowed; or this machine's. Text that is not one address, a zone included, is
    refused. So a private, link-local, multicast or cloud metadata address is refused in every
    form, and so is an address that carries another inside it, such as a NAT64, 6to4,
    IPv4-compatible or Teredo one."""
    if "%" in text:
        return False
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return False
    return any(address in network for network in _THIS_MACHINE) or _public(address)


def _public(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(address, ipaddress.IPv4Address):
        return address.is_global and not address.is_multicast
    if address.ipv4_mapped is not None:
        return _public(address.ipv4_mapped)
    return (address in _GLOBAL_UNICAST and address.is_global
            and not any(address in network for network in _CARRIERS))


def literal(host: str) -> bool:
    """Whether ``host`` is an address written as one, not a name."""
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def on_this_machine(host: str) -> bool:
    """Whether ``host`` is ``localhost`` or one of this machine's addresses."""
    return host == "localhost" or (literal(host) and any(
        ipaddress.ip_address(host) in network for network in _THIS_MACHINE))


@functools.lru_cache(maxsize=1)
def _system_tls() -> ssl.SSLContext:
    """TLS verifying a host's certificate against the system's trusted roots."""
    return ssl.create_default_context()


@dataclass(frozen=True)
class ConnectionPolicy:
    """How a connection to what a registration names is opened: ``tls``, the context that
    verifies the host's certificate, None for one trusting the system's roots; and
    ``allowed``, whether one address, given as text, may be connected to."""

    tls: ssl.SSLContext | None = None
    allowed: Callable[[str], bool] = address_allowed

    def context(self) -> ssl.SSLContext:
        """The TLS context a connection is opened with."""
        return self.tls if self.tls is not None else _system_tls()


#: The policy a connection is opened under where the caller gives none: to a public address or
#: this machine, over TLS trusting the system's roots.
DEFAULT_POLICY = ConnectionPolicy()


def _checked_addresses(host: str, port: int, policy: ConnectionPolicy) -> list[str]:
    """The addresses ``host`` stands for, all of them allowed: raises
    :class:`ConnectionFailed` where any is not, or where it resolves to none."""
    if host == "localhost":
        addresses = ["127.0.0.1", "::1"]
    elif literal(host):
        addresses = [host]
    else:
        try:
            found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError) as error:
            raise ConnectionFailed(f"could not be reached: {host} does not resolve: "
                                   f"{error}") from None
        addresses = list(dict.fromkeys(str(one[4][0]) for one in found))
    if not addresses:
        raise ConnectionFailed(f"could not be reached: {host} resolves to no address")
    refused = [one for one in addresses if not policy.allowed(one)]
    if refused:
        raise ConnectionFailed(f"was not called: {host} is or resolves to {', '.join(refused)}, "
                               "which a run isn't allowed to reach: only a public address or this "
                               "machine")
    return addresses


def _connected(host: str, port: int, seconds: float | None,
               policy: ConnectionPolicy) -> socket.socket:
    """A connection to an address ``host`` stands for, each tried in turn."""
    failed: OSError | None = None
    for address in _checked_addresses(host, port, policy):
        try:
            opened = socket.create_connection((address, port), timeout=seconds)
        except OSError as error:
            failed = error
            continue
        opened.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return opened
    assert failed is not None
    raise failed


def connection_to(url: str, seconds: float, policy: ConnectionPolicy) -> socket.socket | str:
    """A connection to ``url``'s host and port, an ``http``, ``https``, ``ws`` or ``wss``
    address, at an address it checked under ``policy`` (:func:`_connected`), nothing sent on it,
    TLS included; or why none opened."""
    parts = urlsplit(url)
    port = parts.port or (80 if parts.scheme in ("http", "ws") else 443)
    try:
        return _connected(parts.hostname, port, seconds, policy)
    except ConnectionFailed as failed:
        return str(failed)
    except OSError as error:
        return f"could not be reached: {error.strerror or error}"


def post(url: str, body: bytes, headers: Mapping[str, str], seconds: float,
         policy: ConnectionPolicy) -> tuple[int, bytes]:
    """The status and the body ``url`` answers one POST of ``body`` with, over a connection of
    its own opened under ``policy``, following no redirect. One that does not answer raises
    :class:`ConnectionFailed`."""
    parts = urlsplit(url)
    if parts.scheme == "http":
        connection: http.client.HTTPConnection = _Checked(
            parts.hostname, parts.port or _Checked.default_port, timeout=seconds, policy=policy)
    else:
        connection = _CheckedOverTLS(parts.hostname, parts.port or _CheckedOverTLS.default_port,
                                     timeout=seconds, policy=policy)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    try:
        connection.request("POST", target, body=body,
                           headers={**headers, "Content-Type": "application/json"})
        answered = connection.getresponse()
        return answered.status, answered.read()
    except TimeoutError:
        raise ConnectionFailed(f"did not answer within {seconds:g} seconds") from None
    except ssl.SSLError as error:
        raise ConnectionFailed(f"could not be reached over TLS: {error}") from None
    except http.client.HTTPException as error:
        raise ConnectionFailed(f"gave a broken HTTP response: {type(error).__name__}") from None
    except OSError as error:
        raise ConnectionFailed(f"could not be reached: {error.strerror or error}") from None
    finally:
        connection.close()


class _Checked(http.client.HTTPConnection):
    """A connection to a system on this machine, to an address it checked."""

    def __init__(self, host: str, port: int, *, timeout: float,
                 policy: ConnectionPolicy) -> None:
        super().__init__(host, port, timeout=timeout)
        self._policy = policy

    def connect(self) -> None:
        self.sock = _connected(self.host, self.port, self.timeout, self._policy)


class _CheckedOverTLS(http.client.HTTPSConnection):
    """A connection over TLS, to an address it checked."""

    def __init__(self, host: str, port: int, *, timeout: float,
                 policy: ConnectionPolicy) -> None:
        super().__init__(host, port, timeout=timeout, context=policy.context())
        self._policy = policy

    def connect(self) -> None:
        self.sock = self._policy.context().wrap_socket(
            _connected(self.host, self.port, self.timeout, self._policy),
            server_hostname=self.host)
