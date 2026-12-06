"""Single-pass O(N) URL stripping and OS host-path detection for portable SP5 catalog fields."""

from __future__ import annotations

import ipaddress

_USERINFO_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._~!$&*+,;=:%-")
_HOST_LABEL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
_URL_TAIL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._~:/?#@!$&*+,;=%-")
_AUTH_STOP_CHARS = frozenset("/?# \t\r\n<>\"'`{}|^\\()")


def _is_valid_port(port_str: str) -> bool:
    return (
        1 <= len(port_str) <= 5
        and port_str[0] != "0"
        and port_str.isascii()
        and port_str.isdigit()
        and int(port_str) <= 65535
    )


def _is_valid_http_authority(auth: str) -> bool:
    if not auth:
        return False
    hostport = auth
    if "@" in auth:
        userinfo, hostport = auth.split("@", 1)
        if not userinfo or "@" in hostport or any(ch not in _USERINFO_CHARS for ch in userinfo):
            return False
    if not hostport:
        return False
    if hostport.startswith("["):
        end = hostport.find("]")
        if end < 2:
            return False
        ipv6_part, rest = hostport[1:end], hostport[end + 1 :]
        try:
            ipaddress.IPv6Address(ipv6_part)
        except ValueError:
            return False
        if rest:
            if not rest.startswith(":") or not _is_valid_port(rest[1:]):
                return False
        return True
    if "]" in hostport or "[" in hostport:
        return False
    host, sep, port_str = hostport.partition(":")
    if sep and not _is_valid_port(port_str):
        return False
    if not host:
        return False
    if host.endswith("."):
        host = host[:-1]
        if not host:
            return False
    for lbl in host.split("."):
        if not lbl or not (lbl[0].isascii() and lbl[0].isalnum()) or not (lbl[-1].isascii() and lbl[-1].isalnum()):
            return False
        if any(ch not in _HOST_LABEL_CHARS for ch in lbl):
            return False
    return True


def _strip_http_urls(value: str) -> str:
    """Replace well-formed HTTP/HTTPS URLs with inert placeholders in strictly linear O(N) time."""
    n = len(value)
    out: list[str] = []
    i = 0
    while i < n:
        ch = value[i]
        if ch in ("h", "H") and (i == 0 or not (value[i - 1].isalnum() or value[i - 1] == "_")):
            scheme_len = 0
            if value[i : i + 8].lower() == "https://":
                scheme_len = 8
            elif value[i : i + 7].lower() == "http://":
                scheme_len = 7
            if scheme_len:
                auth_start = i + scheme_len
                j = auth_start
                in_ipv6 = False
                while j < n:
                    ach = value[j]
                    if ach == "[":
                        if in_ipv6 or (j != auth_start and value[j - 1] != "@"):
                            break
                        in_ipv6 = True
                        j += 1
                    elif ach == "]":
                        if not in_ipv6:
                            break
                        in_ipv6 = False
                        j += 1
                    elif ach in _AUTH_STOP_CHARS:
                        break
                    else:
                        j += 1
                if _is_valid_http_authority(value[auth_start:j]):
                    open_parens: list[int] = []
                    if j < n and value[j] in "/?#":
                        while j < n:
                            tch = value[j]
                            if tch in _URL_TAIL_CHARS:
                                j += 1
                            elif tch == "(":
                                open_parens.append(j)
                                j += 1
                            elif tch == ")":
                                if open_parens:
                                    open_parens.pop()
                                    j += 1
                                else:
                                    break
                            else:
                                break
                    out.append("<url>")
                    if open_parens:
                        # Unclosed '(' mid-URL: preserve from first unclosed '(' onward without rewinding i.
                        out.append(value[open_parens[0] : j])
                    i = j
                    continue
        out.append(ch)
        i += 1
    return "".join(out)


def contains_host_path(value: str) -> bool:
    """Return True when ``value`` contains a local OS path, UNC share, or ``file://`` URI."""
    cleaned = _strip_http_urls(value)
    if not cleaned:
        return False
    if "file://" in cleaned.casefold() or "//" in cleaned:
        return True
    m = len(cleaned)
    last_non_ws = m - 1
    while last_non_ws >= 0 and cleaned[last_non_ws].isspace():
        last_non_ws -= 1
    seen_non_ws = False
    for i, ch in enumerate(cleaned):
        if ch == "\\":
            return True
        if ch == ":" and i >= 1 and cleaned[i - 1].isascii() and cleaned[i - 1].isalpha():
            if (i == 1 or not cleaned[i - 2].isalnum()) and i + 1 < m and cleaned[i + 1] in ("/", "\\"):
                return True
        if ch == "/":
            if not (i > 0 and (cleaned[i - 1].isalnum() or cleaned[i - 1] in "_.+%-")):
                prev_is_ws = i > 0 and cleaned[i - 1].isspace() and seen_non_ws
                next_is_ws = i + 1 < m and cleaned[i + 1].isspace() and i < last_non_ws
                if not (prev_is_ws and next_is_ws):
                    return True
        if not ch.isspace():
            seen_non_ws = True
    return False


__all__ = ["contains_host_path"]
