"""F16: a password or token handed to a command by name is redacted, however short and however it is quoted.

The value has no secret shape and too little entropy for the other rules, so only the option or variable name shows
that it is a credential. Each secret below is a short plain word for that reason.
"""

from __future__ import annotations

import json
import random
import time
from collections.abc import Callable

import pytest

from superbrain.application import privacy as privacy_mod
from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.application._privacy_commands import redact_named_secrets
from superbrain.application._privacy_rules import MAX_TEXT_BYTES, REDACTED
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import FilterPolicy

SECRET = "hunter"


def _clean(value: JsonValue, policy: FilterPolicy | None = None) -> JsonValue:
    return PrivacyFilter().apply(value, policy or FilterPolicy()).value


def _without_the_command_rule(value: JsonValue, monkeypatch: pytest.MonkeyPatch) -> tuple[JsonValue, int]:
    with monkeypatch.context() as patch:
        patch.setattr(privacy_mod, "redact_named_secrets", lambda text: (text, 0))
        patch.setattr(privacy_mod, "redact_argument", lambda argument, _after: (argument, 0))
        result = PrivacyFilter().apply(value, FilterPolicy())
    return result.value, result.redacted_count


OPTION_NAMES = (
    "--password",
    "--passwd",
    "--pwd",
    "--pass",
    "--passphrase",
    "--token",
    "--secret",
    "--api-key",
    "--api_key",
    "--apikey",
    "--access-key",
    "--secret-key",
    "--private-key",
    "--auth-key",
    "--account-key",
    "--encryption-key",
    "--client-secret",
    "--access-token",
    "--auth-token",
    "--secret-access-key",
    "--db-password",
    "--mysql_root_password",
    "--PASSWORD",
    "-password",
    "-Password",
    "-AdminPassword",
    "-ClientSecret",
    "-AccessToken",
    "-ApiKey",
)


@pytest.mark.parametrize(
    "separator", (" ", "\t", "   ", "=", ":", " = ", ": ", " =", " \\\n  ", " \\\r\n  ", " `\r\n  ", " ^\n")
)
@pytest.mark.parametrize("name", OPTION_NAMES)
def test_the_value_of_a_secret_option_is_redacted(name: str, separator: str) -> None:
    result = PrivacyFilter().apply(f"tool {name}{separator}{SECRET} --verbose", FilterPolicy())
    # The entropy rule may take a long ``--name=value`` whole; the command rule adds nothing then.
    assert result.value in (f"tool {name}{separator}[redacted] --verbose", "tool [redacted] --verbose")
    assert result.redacted_count == 1


@pytest.mark.parametrize(
    "value",
    (
        '"hunter two"',
        "'hunter two'",
        '" hunter"',
        '"hunter\ntwo"',
        '"hunter \\" two"',
        "'hunter'\\''two hunter'",
        "hunter\\ two",
        "hunter\\\r\ntwo",
        'x"hunter two"y',
        '"x"hunter',
        "'x'hunter\\ two",
        "hunter,two",
        "hunter;two|three&four",
        'hunter"two',
        "$'hunter two'",
        "$HUNTER",
        "${HUNTER}",
        "@hunter",
        "{hunter}",
        "x[redacted]",
        '\\"hunter two\\"',
        '\\"hunter two\\"x',
        '"' + "hunter two " * 80 + '"',
    ),
)
@pytest.mark.parametrize("head", ("tool --token ", "tool --token=", "DB_PASS="))
def test_the_whole_word_is_redacted_and_counted(head: str, value: str) -> None:
    result = PrivacyFilter().apply(f"{head}{value} next", FilterPolicy())
    assert str(result.value).endswith("[redacted] next") and "hunter" not in str(result.value).lower()
    assert result.redacted_count >= 1


@pytest.mark.parametrize("value", ('"hunter two', "'hunter two"))
def test_an_unterminated_quote_is_redacted_to_the_end_of_the_line(value: str) -> None:
    assert _clean(f"tool --password {value}\nnext line") == "tool --password [redacted]\nnext line"


@pytest.mark.parametrize(
    ("text", "expected"),
    (
        (f"bash -c 'tool --password {SECRET}' 'other'", "bash -c 'tool --password [redacted]' 'other'"),
        (f'{{"command": "tool --password {SECRET}"}}', '{"command": "tool --password [redacted]"}'),
        (f'{{"a":"--token {SECRET}","b":"c"}}', '{"a":"--token [redacted]","b":"c"}'),
        (f"tool '--password' {SECRET}", "tool '--password' [redacted]"),
        (f"tool '--token'={SECRET}", "tool '--token'=[redacted]"),
        (f'tool "--token={SECRET}" x', 'tool "--token=[redacted]" x'),
        (f"--password --token={SECRET}", "--password --token=[redacted]"),
        (f"--password --token {SECRET}", "--password --token [redacted]"),
        (f"--token {SECRET} --password {SECRET}", "--token [redacted] --password [redacted]"),
        (f"é tool --password {SECRET}", "é tool --password [redacted]"),
        (f"tool --pa\u017f\u017fword {SECRET}", "tool --pa\u017f\u017fword [redacted]"),
        ("--token=-abc x", "--token=[redacted] x"),
        # An older rule already took the value and its closing quote, so what follows is not known to be the secret.
        ('{"a":"tool --password=abc","b":"keep me"}', '{"a":"tool --password=[redacted],"b":"keep me"}'),
        ('{"a":"tool --secret = abc","b":1}', '{"a":"tool --secret = [redacted],"b":1}'),
        ("--token [redacted],next", "--token [redacted],next"),
        ("--password should be supplied", "--password [redacted] be supplied"),
    ),
)
def test_the_text_around_the_value_stays(text: str, expected: str) -> None:
    assert _clean(text) == expected


@pytest.mark.parametrize(
    "head",
    (
        "PGPASSWORD=",
        "export DB_PASSWORD=",
        "GITHUB_TOKEN=",
        "MAX_API_TOKEN=",
        "MYSQL_PWD=",
        "SSHPASS=",
        "DB_PASS=",
        "STRIPE_API_KEY=",
        "MASTERKEY=",
        "AWS_SECRET_ACCESS_KEY=",
        "docker run -e POSTGRES_PASSWORD=",
        "$env:GITHUB_TOKEN = ",
        "$env:GitHub_Token=",
        "$env:db_pass = ",
    ),
)
def test_the_value_of_a_secret_environment_variable_is_redacted(head: str) -> None:
    cleaned = str(_clean(f"{head}{SECRET} tool"))
    assert cleaned.endswith("[redacted] tool") and SECRET not in cleaned


@pytest.mark.parametrize(
    "text",
    (
        "tool --password-file secret.txt --token-limit 500 --max-tokens 500",
        "tool --password-stdin registry.test",
        "tool --password --verbose",
        "tool --password -v",
        "tool --password",
        "tool --password \n next",
        "pass --password, or --token.",
        'the option "--password" is unsafe'.replace('" is', '", is'),
        'run(["--token", "-v"])',
        # Items of a serialized list or object are told apart only once it is parsed: the next one may be a key.
        '{"cmd":"--token","other":"keep me"}',
        '{"cmd":"tool --password","other":"keep me","a":"b"}',
        '["--token","abc","keep"]',
        '["--token", "abc", "keep"]',
        "tool --opwd cache --bypass cache --compass north --monkey banana --key name",
        "GITHUB_TOKEN= tool",
        "if GITHUB_TOKEN == other",
        "GITHUB_TOKEN = compile()",
        "OLDPWD=/home COMPASS=north TOKENS=5 MONKEY=banana",
        "the token abc and the password abc",
        "my--password abc",
        "mkdir -p build && docker run -u 1000:1000 -p 80:80 image",
        '"tool --password" "--token="',
        "tool --token [redacted], then DB_PASSWORD=[redacted].",
        '{"a":"--token [redacted]","b":"c"}',
    ),
)
def test_text_that_names_no_secret_value_is_unchanged(text: str) -> None:
    result = PrivacyFilter().apply(text, FilterPolicy())
    assert (result.value, result.redacted_count) == (text, 0)


# What the rule must never do is weaken an older one, so it may only take more of what they left.
_OLDER_RULES_WIN = (
    "--password password= hunter",
    "--token password: hunter",
    "--token=abc!password= hunter",
    "--ghp_1234567890123456-password=hunter",
    "xY93abZ87qPe!TOKEN=hunter",
    "/home/alice/TOKEN=abc.pem",
    "/home/alice/--token=abc/.env",
    "dir/DB_PASSWORD=abc/id_rsa",
    "https://bob:abc!TOKEN=x@h",
    "--token Authorization: Basic abcdefgh",
)


def _is_reduction(before: str, after: str) -> bool:
    """``after`` is ``before`` with some stretches replaced by the sentinel."""
    position = 0
    pieces = after.split(REDACTED)
    for index, piece in enumerate(pieces):
        found = before.find(piece, position)
        if found < 0 or (index == 0 and found != 0):
            return False
        position = found + len(piece)
    return position == len(before) or pieces[-1] == "" or before.endswith(pieces[-1])


@pytest.mark.parametrize("text", _OLDER_RULES_WIN)
def test_the_rule_only_takes_more_than_the_older_rules(text: str, monkeypatch: pytest.MonkeyPatch) -> None:
    payloads: tuple[JsonValue, ...] = (text, [text], ["--token", text])
    for payload in payloads:
        older, older_count = _without_the_command_rule(payload, monkeypatch)
        result = PrivacyFilter().apply(payload, FilterPolicy())
        before, after = (v if isinstance(v, str) else str(v[-1]) for v in (older, result.value))  # type: ignore[index]
        assert _is_reduction(before, after), (before, after)
        assert result.redacted_count >= older_count
        assert "ghp_" not in after and "alice" not in after


def test_random_texts_only_lose_more_and_filter_to_themselves(monkeypatch: pytest.MonkeyPatch) -> None:
    pieces = ["--token", "--password", "-ApiKey", "DB_PASS", "TOKEN", "$env:X_TOKEN", "=", " = ", " ", ": ", "\n",
              "\\\n", '"', "'", "\\", '\\"', ",", ";", "abc", "hunter two", "xY93abZ87qPe", "a.pem",
              "https://b:c@h", REDACTED, "-v"]
    rng = random.Random(16)
    for _ in range(3_000):
        text = "".join(rng.choices(pieces, k=rng.randint(2, 9)))
        older = str(_without_the_command_rule(text, monkeypatch)[0])
        named, _count = redact_named_secrets(older)
        assert _clean(text) == named
        assert _is_reduction(older, named), (text, older, named)
        assert redact_named_secrets(named) == (named, 0), (text, named)


@pytest.mark.parametrize("value", ("</private>", ["<private>bad"], 2**100, float("nan")))
def test_a_payload_the_filter_refuses_is_still_refused(value: JsonValue) -> None:
    payloads: tuple[JsonValue, ...] = ({"--pass hunter": value}, {"a": ["--password", value]})
    for payload in payloads:
        with pytest.raises(BrainError, match="privacy filter rejected"):
            _clean(payload)


@pytest.mark.parametrize(
    ("items", "expected", "count"),
    (
        (["--token", "abc two"], ["--token", REDACTED], 1),
        (["--token", '"abc" two'], ["--token", REDACTED], 1),
        (["--token", "a\nb"], ["--token", REDACTED], 1),
        (["--token", "[redacted] hunter"], ["--token", REDACTED], 1),
        (["--token=abc two"], ["--token=[redacted]"], 1),
        (["-Token:abc two"], ["-Token:[redacted]"], 1),
        (["--token=abc\nhunter"], ["--token=[redacted]"], 1),
        (["--token", "--token=abc two"], ["--token", "--token=[redacted]"], 1),
        (["-e", "DB_PASSWORD=abc two"], ["-e", "DB_PASSWORD=[redacted]"], 1),
        (["--token", REDACTED, "--token=[redacted]"], ["--token", REDACTED, "--token=[redacted]"], 0),
        (["--token", "", "--token=", "--token", "-v", "x"], ["--token", "", "--token=", "--token", "-v", "x"], 0),
        (["--name", SECRET, "--token", 5, SECRET], ["--name", SECRET, "--token", 5, SECRET], 0),
    ),
)
def test_an_argument_in_a_list_is_one_value(items: list[JsonValue], expected: list[JsonValue], count: int) -> None:
    result = PrivacyFilter().apply({"args": items}, FilterPolicy())
    assert result.value == {"args": expected}
    assert (result.redacted_count > 0) == (count > 0)
    assert PrivacyFilter().apply(result.value, FilterPolicy()).redacted_count == 0


def test_an_option_whose_name_was_redacted_still_marks_the_next_item() -> None:
    assert _clean(["--ghp_1234567890123456-token", SECRET]) == ["--[redacted]-token", REDACTED]


def test_a_redacted_argument_still_counts_toward_the_size_limit() -> None:
    with pytest.raises(BrainError, match="privacy filter rejected"):
        _clean(["--password", "x" * (MAX_TEXT_BYTES + 1)])


def test_a_skill_keeps_the_same_rule() -> None:
    policy = FilterPolicy(allow_code_tokens=True)
    assert _clean(f"tool --password {SECRET}", policy) == "tool --password [redacted]"


@pytest.mark.parametrize("head", ("--token ", "--password ", "DB_PASSWORD=", "--token \\\n"))
@pytest.mark.parametrize("before", range(1, 14, 3))
def test_the_store_scan_sees_a_value_across_its_chunks(head: str, before: int) -> None:
    text = " " * (32 * 1024 - before) + head + SECRET
    assert "command_secret" in KernelPrivacyScanner().scan_stored_bytes(text.encode())
    assert KernelPrivacyScanner().scan_stored_bytes(str(_clean(text)).encode()) == ()


@pytest.mark.parametrize(
    "text",
    (
        f"tool --password {SECRET}",
        f"GITHUB_TOKEN={SECRET} tool",
        json.dumps({"command": f'tool --password "{SECRET} two"'}),
    ),
)
def test_the_store_scan_reports_what_the_filter_would_redact(text: str) -> None:
    scanner = KernelPrivacyScanner()
    assert scanner.scan_stored_bytes(text.encode())
    try:
        cleaned = json.dumps(_clean(json.loads(text)))
    except ValueError:
        cleaned = str(_clean(text))
    assert SECRET not in cleaned
    assert scanner.scan_stored_bytes(cleaned.encode()) == ()


_HOSTILE: tuple[Callable[[int], str], ...] = (
    lambda n: "--password " * (n // 11),
    lambda n: '--password "\\" ' * (n // 15),
    lambda n: "--password '" + 'a"' * (n // 2),
    lambda n: "-token" * (n // 6),
    lambda n: "--" + "a-" * (n // 2),
    lambda n: "--password" + " " * n,
    lambda n: "--password" + " \\\n" * (n // 3),
    lambda n: "--password " + "\\" * n,
    lambda n: "A_" * (n // 2) + "TOKEN",
    lambda n: "TOKEN_" * (n // 6),
    lambda n: "$(" * (n // 2) + "--token $(",
    lambda n: '"--token=' + "\\" * n,
    lambda n: "'--token=\\'" * (n // 11),
    lambda n: "--token `" + "`" * n,
    lambda n: "--token --token" * (n // 15),
    lambda n: "--token $A" + "," * n,
    lambda n: "--token\\\n--foo=\\\n" * (n // 17),
    lambda n: "--token [redacted]" + "." * n + "x",
    lambda n: "--token x" + "\"'" * (n // 2),
    lambda n: "$env:A_token" + " " * n,
    lambda n: ("--token \\\"" + "a" * 5) * (n // 15),
)


@pytest.mark.parametrize("make", _HOSTILE)
def test_the_scan_stays_linear(make: Callable[[int], str]) -> None:
    def cost(size: int) -> float:
        text = make(size)
        best = 9.0
        for _ in range(3):
            start = time.process_time()
            PrivacyFilter().apply(text, FilterPolicy())
            best = min(best, time.process_time() - start)
        return best

    small, large = cost(8_000), cost(64_000)
    assert large < 0.05 or large < small * 24, (small, large)
