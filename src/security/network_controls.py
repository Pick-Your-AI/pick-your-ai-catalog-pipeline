"""Offline destination checks for outbound source requests (CP-13.02 draft).

These checks decide whether a URL, a redirect target or a set of resolved
addresses may be used. They open no socket, do no DNS lookup and make no
request. They do NOT grant a source right: a caller must still get a rights
permit for each request (CP-03.01) and must use its own allowlist of
destinations (for example a CP-04.01 connector manifest scope).

The caller (a transport) is expected to:

1. call ``check_url`` (or ``check_redirect`` for a ``Location`` value);
2. resolve the host itself;
3. call ``check_resolved_addresses`` with *every* address it got;
4. connect only to an address that this check returned, with the checked host
   as the TLS server name, so a second DNS answer cannot change the target
   (DNS rebinding).

Errors carry a fixed ``code`` and fixed text. They never contain the URL,
the host or an address, because these come from untrusted source content.
"""
from __future__ import annotations

from dataclasses import dataclass
import ipaddress
import re
from urllib.parse import urlsplit

MAX_URL_LENGTH = 2048
MAX_ADDRESSES = 32

_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
# Any label that inet_aton-style parsers can read as a number (127, 0x7f, 0177).
_NUMERIC_LABEL = re.compile(r"(?:0x[0-9a-f]*|[0-9]+)")
_PATH = re.compile(r"/(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/]|%[0-9A-Fa-f]{2})*")
_QUERY = re.compile(r"(?:[A-Za-z0-9\-._~!$&'()*+,;=:@/?]|%[0-9A-Fa-f]{2})*")
# Encoded forms that change path meaning after one decode step.
_ENCODED_PATH_META = re.compile(r"%(?:2[eEfF]|5[cC]|00)")

# Explicit deny ranges. ``ipaddress.is_global`` alone is not enough: for
# example Python 3.12.3 reports the NAT64 prefix 64:ff9b::/96 as global,
# and that prefix can carry an IPv4 loopback or private address.
_DENIED_NETWORKS = tuple(ipaddress.ip_network(net) for net in (
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8",
    "169.254.0.0/16", "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24",
    "192.88.99.0/24", "192.168.0.0/16", "198.18.0.0/15", "198.51.100.0/24",
    "203.0.113.0/24", "224.0.0.0/4", "240.0.0.0/4", "255.255.255.255/32",
    # IPv4-compatible, IPv4-mapped, IPv4-translated, NAT64, 6to4 and Teredo
    # can carry any IPv4 address: deny all.
    "::/128", "::1/128", "::/96", "::ffff:0:0/96", "::ffff:0:0:0/96",
    "64:ff9b::/96", "64:ff9b:1::/48",
    "100::/64", "2001::/32", "2001:db8::/32", "2002::/16", "fc00::/7",
    "fe80::/10", "fec0::/10", "ff00::/8",
))

_IPV6_GLOBAL_UNICAST = ipaddress.IPv6Network("2000::/3")


class UnsafeDestinationError(ValueError):
    """A destination is refused. ``code`` is a fixed reason; no input is echoed."""

    def __init__(self, code: str):
        super().__init__("Destination refused: " + code)
        self.code = code


@dataclass(frozen=True)
class Destination:
    """One allowlisted destination: an exact host and a path prefix."""

    host: str
    path_prefix: str = "/"

    def __post_init__(self):
        if not _valid_host(self.host):
            raise ValueError("Destination host is not a canonical DNS name")
        if (type(self.path_prefix) is not str or _PATH.fullmatch(self.path_prefix) is None
                or not _clean_path(self.path_prefix)):
            raise ValueError("Destination path prefix is not a clean absolute path")


@dataclass(frozen=True)
class CheckedURL:
    url: str
    host: str
    path: str


def _valid_host(host) -> bool:
    if type(host) is not str or not 0 < len(host) <= 253:
        return False
    labels = host.split(".")
    if len(labels) < 2:
        return False
    if any(_HOST_LABEL.fullmatch(label) is None for label in labels):
        return False
    # Refuse every host that a lenient resolver could read as an IPv4 address,
    # and every all-numeric top-level label.
    if all(_NUMERIC_LABEL.fullmatch(label) for label in labels):
        return False
    return _NUMERIC_LABEL.fullmatch(labels[-1]) is None


def _clean_path(path: str) -> bool:
    if "//" in path or _ENCODED_PATH_META.search(path):
        return False
    segments = path.split("/")[1:]
    return not any(segment in (".", "..") for segment in segments)


def _within(path: str, prefix: str) -> bool:
    if prefix == "/":
        return True
    base = prefix.rstrip("/")
    return path == base or path.startswith(base + "/")


def _destinations(destinations):
    result = tuple(destinations)
    if not result or any(type(dest) is not Destination for dest in result):
        raise ValueError("destinations must be a non-empty sequence of Destination")
    return result


def check_url(url, destinations) -> CheckedURL:
    """Return the checked URL, or raise ``UnsafeDestinationError``.

    Only canonical ``https`` URLs pass: ASCII only, lowercase DNS host (an
    internationalized name must already be an A-label), no IP literal or
    numeric host, no user info, no port, no fragment, no dot segments, no
    encoded ``.``, ``/``, ``\\`` or NUL in the path, and an exact allowlisted
    host with the path inside its prefix.
    """
    destinations = _destinations(destinations)
    if type(url) is not str:
        raise UnsafeDestinationError("url_not_text")
    if not 0 < len(url) <= MAX_URL_LENGTH:
        raise UnsafeDestinationError("url_length")
    if not url.isascii() or any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in url):
        raise UnsafeDestinationError("url_characters")
    if "\\" in url:
        raise UnsafeDestinationError("url_characters")
    if not url.startswith("https://"):
        raise UnsafeDestinationError("scheme_not_https")
    parts = urlsplit(url)
    netloc = parts.netloc
    if "@" in netloc:
        raise UnsafeDestinationError("userinfo_present")
    if ":" in netloc or "[" in netloc:
        raise UnsafeDestinationError("port_or_ip_literal")
    if parts.fragment or "#" in url:
        raise UnsafeDestinationError("fragment_present")
    if not _valid_host(netloc):
        raise UnsafeDestinationError("host_not_canonical")
    path = parts.path
    if _PATH.fullmatch(path) is None or not _clean_path(path):
        raise UnsafeDestinationError("path_not_canonical")
    if _QUERY.fullmatch(parts.query) is None or ("?" in url and not parts.query):
        raise UnsafeDestinationError("query_not_canonical")
    if parts.geturl() != url:
        raise UnsafeDestinationError("url_not_canonical")
    for dest in destinations:
        if dest.host == netloc and _within(path, dest.path_prefix):
            return CheckedURL(url=url, host=netloc, path=path)
    raise UnsafeDestinationError("destination_not_allowlisted")


def check_redirect(current, location, destinations) -> CheckedURL:
    """Check a ``Location`` value from a response to the checked URL ``current``.

    An absolute ``https`` URL or an absolute path (``/x``) is accepted, and the
    result goes through every ``check_url`` rule. A scheme-relative value
    (``//host``), a relative path, a query-only or empty value is refused, so a
    redirect cannot quietly change host or leave the allowlisted prefix.
    """
    if type(current) is not CheckedURL:
        raise ValueError("current must be a CheckedURL")
    if type(location) is not str or not location:
        raise UnsafeDestinationError("redirect_location_invalid")
    if location.startswith("/") and not location.startswith("//"):
        target = "https://" + current.host + location
    elif location.startswith("https://"):
        target = location
    else:
        raise UnsafeDestinationError("redirect_location_invalid")
    return check_url(target, destinations)


def _denied(address) -> bool:
    if any(address in network for network in _DENIED_NETWORKS
           if network.version == address.version):
        return True
    if address.version == 6 and address not in _IPV6_GLOBAL_UNICAST:
        return True
    return not address.is_global or address.is_reserved


def check_resolved_addresses(host, addresses):
    """Return the resolved addresses as a tuple if every one is public.

    One non-public address refuses the whole host: a resolver can rotate its
    answers, so a mixed answer is treated as hostile. Zone ids, text that is
    not a strict address and more than ``MAX_ADDRESSES`` entries are refused.
    The caller must connect only to an address in the returned tuple.
    """
    if not _valid_host(host):
        raise UnsafeDestinationError("host_not_canonical")
    if isinstance(addresses, (str, bytes)):
        raise UnsafeDestinationError("addresses_invalid")
    try:
        items = tuple(addresses)
    except TypeError:
        items = None
    if items is None or not 0 < len(items) <= MAX_ADDRESSES:
        raise UnsafeDestinationError("addresses_invalid")
    checked = []
    for item in items:
        if type(item) in (ipaddress.IPv4Address, ipaddress.IPv6Address):
            address = item
        elif type(item) is str and item.isascii() and "%" not in item and len(item) <= 45:
            try:
                address = ipaddress.ip_address(item)
            except ValueError:
                address = None
            if address is None:
                raise UnsafeDestinationError("addresses_invalid")
        else:
            raise UnsafeDestinationError("addresses_invalid")
        if getattr(address, "scope_id", None):
            raise UnsafeDestinationError("addresses_invalid")
        if _denied(address):
            raise UnsafeDestinationError("address_not_public")
        checked.append(address)
    return tuple(checked)
