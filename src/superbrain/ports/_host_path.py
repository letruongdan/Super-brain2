"""Single-pass O(N) URL stripping and OS host-path detection for portable SP5 catalog fields."""

from __future__ import annotations

import ipaddress

_USERINFO_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._~!$&*+,;=:%-")
_HOST_LABEL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
_URL_TAIL_CHARS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._~:/?#@!$&*+,;=%-")
_AUTH_STOP_CHARS = frozenset("/?# \t\r\n<>\"'`{}|^\\()")
_TOK_NONE = 0
_TOK_WORD = 1
_TOK_URL = 2
_TOK_PUNCT = 3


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


def _strip_http_urls_to_stream(value: str) -> list[str]:
    """Strip well-formed HTTP/HTTPS URLs into empty-string URL markers in strictly linear O(N) time."""
    n = len(value)
    stream: list[str] = []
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
                    stream.append("")
                    if open_parens:
                        # Unclosed '(' mid-URL: preserve from first unclosed '(' onward without rewinding i.
                        stream.extend(value[open_parens[0] : j])
                    i = j
                    continue
        stream.append(ch)
        i += 1
    return stream


def contains_host_path(value: str) -> bool:
    """Return True when ``value`` contains a local OS path, UNC share, or ``file://`` URI."""
    stream = _strip_http_urls_to_stream(value)
    if not stream:
        return False
    lit_joined = "".join(tok if tok else "\n" for tok in stream)
    if "file://" in lit_joined.casefold() or "//" in lit_joined:
        return True
    m = len(stream)
    next_kind = [_TOK_NONE] * m
    cur_next = _TOK_NONE
    for k in range(m - 1, -1, -1):
        next_kind[k] = cur_next
        tok = stream[k]
        if not tok:
            cur_next = _TOK_URL
        elif not tok.isspace():
            cur_next = _TOK_WORD if (tok.isalnum() or tok == "+") else _TOK_PUNCT
    prev_kind = _TOK_NONE
    for k, tok in enumerate(stream):
        if tok == "\\":
            return True
        if tok == ":" and k >= 1 and len(stream[k - 1]) == 1 and stream[k - 1].isascii() and stream[k - 1].isalpha():
            prev_not_alnum = k == 1 or len(stream[k - 2]) != 1 or not stream[k - 2].isalnum()
            if prev_not_alnum and k + 1 < m and stream[k + 1] in ("/", "\\"):
                return True
        if tok == "/":
            if not (k > 0 and len(stream[k - 1]) == 1 and (stream[k - 1].isalnum() or stream[k - 1] in "_.+%-")):
                prev_ws = k > 0 and len(stream[k - 1]) == 1 and stream[k - 1].isspace()
                next_ws = k + 1 < m and len(stream[k + 1]) == 1 and stream[k + 1].isspace()
                valid_pair = (
                    (prev_kind == _TOK_WORD and next_kind[k] == _TOK_WORD)
                    or (prev_kind == _TOK_URL and next_kind[k] == _TOK_URL)
                )
                if not (prev_ws and next_ws and valid_pair):
                    return True
        if not tok:
            prev_kind = _TOK_URL
        elif not tok.isspace():
            prev_kind = _TOK_WORD if (tok.isalnum() or tok == "+") else _TOK_PUNCT
    return False


__all__ = ["contains_host_path"]
