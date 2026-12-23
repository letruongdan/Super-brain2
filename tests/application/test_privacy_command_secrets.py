"""F16: a password or token handed to a command by name is redacted, however short and however it is quoted.

The value has no secret shape and too little entropy for the other rules, so only the option or variable name shows
that it is a credential. Each secret below is a short plain word for that reason.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable

import pytest

from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.application._privacy_commands import redact_command_secrets
from superbrain.application._privacy_rules import MAX_TEXT_BYTES
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.errors import BrainError
from superbrain.core.jsonvalue import JsonValue
from superbrain.core.kernel import FilterPolicy

SECRET = "hunter"


def _clean(value: JsonValue) -> JsonValue:
    return PrivacyFilter().apply(value, FilterPolicy()).value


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


@pytest.mark.parametrize("separator", (" ", "\t", "   ", "=", " \\\n  ", " \\\r\n  ", " `\r\n  "))
@pytest.mark.parametrize("name", OPTION_NAMES)
def test_the_value_of_a_secret_option_is_redacted(name: str, separator: str) -> None:
    assert _clean(f"tool {name}{separator}{SECRET} --verbose") == f"tool {name}{separator}[redacted] --verbose"


@pytest.mark.parametrize(
    "value",
    (
        '"hunter two"',
        "'hunter two'",
        '"hunter\ntwo"',
        '"hunter \\" two"',
        "'hunter'\\''two hunter'",
        "hunter\\ two",
        'x"hunter two"y',
        "hunter,two",
        'hunter"two',
        "hunter`$two",
        "$'hunter two'",
        "-Hunter2",
        "$hunter",
        "@hunter",
        "{hunter}",
        '\\"hunter two\\"',
        '"' + "hunter two " * 80 + '"',
    ),
)
@pytest.mark.parametrize("head", ("tool --password ", "tool --password=", "DB_PASSWORD="))
def test_the_whole_shell_word_is_redacted(head: str, value: str) -> None:
    assert _clean(f"{head}{value} next") == f"{head}[redacted] next"


@pytest.mark.parametrize("value", ('"hunter two', "'hunter two"))
def test_an_unterminated_quote_is_redacted_to_the_end_of_the_line(value: str) -> None:
    assert _clean(f"tool --password {value}\nnext line") == "tool --password [redacted]\nnext line"


@pytest.mark.parametrize(
    ("text", "expected"),
    (
        (f"bash -c 'tool --password {SECRET}'", "bash -c 'tool --password [redacted]'"),
        (f'{{"command": "tool --password {SECRET}"}}', '{"command": "tool --password [redacted]"}'),
        (f"`tool --token {SECRET}` works", "`tool --token [redacted]` works"),
        (f"(tool --token {SECRET})", "(tool --token [redacted])"),
        (f"tool --token {SECRET}; ls", "tool --token [redacted]; ls"),
        (f"tool --token {SECRET}&& ls", "tool --token [redacted]&& ls"),
        (f"tool '--password' {SECRET}", "tool '--password' [redacted]"),
        (f'run(["tool", "--password", "{SECRET}"])', 'run(["tool", "--password", [redacted]])'),
        (f"--token {SECRET} --password {SECRET}", "--token [redacted] --password [redacted]"),
        (f"--password --token {SECRET}", "--password --token [redacted]"),
        (f"error: --password {SECRET} is wrong", "error: --password [redacted] is wrong"),
        (f"é tool --password {SECRET}", "é tool --password [redacted]"),
        (f"tool --pa\u017f\u017fword {SECRET}", "tool --pa\u017f\u017fword [redacted]"),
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
        "MYSQL_PWD=",
        "SSHPASS=",
        "DB_PASS=",
        "STRIPE_API_KEY=",
        "AWS_SECRET_ACCESS_KEY=",
        "docker run -e POSTGRES_PASSWORD=",
        "$env:GITHUB_TOKEN = ",
        "$env:GitHub_Token=",
    ),
)
def test_the_value_of_a_secret_environment_variable_is_redacted(head: str) -> None:
    assert _clean(f"{head}{SECRET} tool") == f"{head}[redacted] tool"


@pytest.mark.parametrize(
    ("text", "expected"),
    (
        ("curl -u bob:hunter https://x.test", "curl -u [redacted] https://x.test"),
        ("curl -ubob:hunter https://x.test", "curl -u[redacted] https://x.test"),
        ("curl -sSu bob:hunter https://x.test", "curl -sSu [redacted] https://x.test"),
        ("curl --user 'bob:hunter two' https://x.test", "curl --user [redacted] https://x.test"),
        ("curl --proxy-user=bob:hunter https://x.test", "curl --proxy-user=[redacted] https://x.test"),
        ("curl.exe -s \\\n  -u bob:hunter x", "curl.exe -s \\\n  -u [redacted] x"),
        (
            "/usr/bin/curl -H 'A: b; c' 'http://x/?a&b' -u bob:hunter",
            "/usr/bin/curl -H 'A: b; c' 'http://x/?a&b' -u [redacted]",
        ),
        ("curl -u bob:hunter x && curl -u bob:hunter y", "curl -u [redacted] x && curl -u [redacted] y"),
        ("sshpass -p hunter ssh h", "sshpass -p [redacted] ssh h"),
        ("sshpass -phunter ssh h", "sshpass -p[redacted] ssh h"),
        ("mysql -u root -phunter db", "mysql -u root -p[redacted] db"),
        ("mysqldump -u root -p'hunter two' db", "mysqldump -u root -p[redacted] db"),
        ("docker login -u bob -p hunter reg.test", "docker login -u bob -p [redacted] reg.test"),
        ("redis-cli -h h -a hunter ping", "redis-cli -h h -a [redacted] ping"),
        ("mongosh -u bob -p hunter", "mongosh -u bob -p [redacted]"),
    ),
)
def test_known_programs_that_take_a_secret_in_a_short_option(text: str, expected: str) -> None:
    assert _clean(text) == expected


@pytest.mark.parametrize(
    "text",
    (
        "tool --password-file secret.txt --token-limit 500 --max-tokens 500",
        "tool --password-stdin registry.test",
        "tool --password --verbose",
        "tool --password -v",
        "tool --password -Force",
        "tool --password",
        "pass --password, or --token.",
        "tool --password | cat",
        "tool --password < file",
        "tool --password <value>",
        "tool --no-password dbname",
        "tool --bypass cache --compass north --monkey banana --key name",
        "tool --token $GITHUB_TOKEN --password ${DB_PASSWORD}",
        'tool --token "$GITHUB_TOKEN" --password "${DB_PASSWORD}"',
        "tool -Token $env:GitHubToken",
        "tool --token $(cat file)",
        "GITHUB_TOKEN=$OTHER_TOKEN tool",
        "GITHUB_TOKEN= tool",
        "if GITHUB_TOKEN == other",
        "test GITHUB_TOKEN==other",
        "OLDPWD=/home COMPASS=north TOKENS=5 MONKEY=banana",
        "the token abc and the password abc",
        "my--password abc",
        "mkdir -p build && docker run -u 1000:1000 -p 80:80 image",
        "docker login -u bob --password-stdin && mkdir -p build",
        "curl -s https://x.test | grep -u bob:x",
        "mysql -P 3306 -p db",
        "mysql -u root -P3306 db",
        "curling -u bob:x",
        "my-curl -u bob:x",
        "curl -u bob https://x.test",
        "ssh -p 22 host",
    ),
)
def test_text_that_names_no_secret_value_is_unchanged(text: str) -> None:
    result = PrivacyFilter().apply(text, FilterPolicy())
    assert result.value == text
    assert result.redacted_count == 0


def test_the_cheap_check_on_lowercase_text_never_skips_a_rule() -> None:
    heads = [f"tool {name} " for name in OPTION_NAMES] + ["GITHUB_TOKEN=", "SSHPASS=", "DB_PASS=", "MYSQL_PWD="]
    heads += [f"{program} -p" for program in ("sshpass", "mongo", "mongodump", "Docker login", "helm registry login")]
    heads += [f"{program} -p" for program in ("mysql", "mysqldump", "MariaDB", "mariadb-dump")]
    heads += ["curl -u bob:", "CURL.EXE -U bob:", "redis-cli -a "]
    for head in heads:
        text = f"{head}{SECRET} x"
        cleaned, count = redact_command_secrets(text, text.lower())
        assert SECRET not in cleaned and count <= 1, text
        assert redact_command_secrets(text, None) == (cleaned, count)


def test_an_argument_list_is_read_like_a_command_line() -> None:
    args: JsonValue = ["--password", SECRET, SECRET, "--name", SECRET, "--token", "--verbose", "-ApiKey", SECRET, 5]
    clean = ["--password", "[redacted]", SECRET, "--name", SECRET, "--token", "--verbose", "-ApiKey", "[redacted]", 5]
    assert _clean({"args": args}) == {"args": clean}


def test_a_redacted_argument_still_counts_toward_the_size_limit() -> None:
    with pytest.raises(BrainError, match="privacy filter rejected"):
        _clean(["--password", "x" * (MAX_TEXT_BYTES + 1)])


def test_filtering_twice_changes_and_counts_nothing() -> None:
    first = PrivacyFilter().apply(
        [f"tool --password {SECRET} --token={SECRET} GITHUB_TOKEN={SECRET} curl -u a:{SECRET}", "--token", SECRET],
        FilterPolicy(),
    )
    assert first.redacted_count == 5
    again = PrivacyFilter().apply(first.value, FilterPolicy())
    assert again.value == first.value
    assert again.redacted_count == 0


@pytest.mark.parametrize(
    "text", ("--password=x", "--api-key x", "PASSWORD=x", "DB_PASSWORD=x", "ACCESS-TOKEN=x", "--db-password:x")
)
def test_a_value_seen_by_two_rules_counts_once(text: str) -> None:
    assert PrivacyFilter().apply(text, FilterPolicy()).redacted_count == 1


def test_a_skill_keeps_the_same_rule() -> None:
    policy = FilterPolicy(allow_code_tokens=True)
    assert PrivacyFilter().apply(f"tool --password {SECRET}", policy).value == "tool --password [redacted]"


@pytest.mark.parametrize(
    "text",
    (
        f"tool --password {SECRET}",
        f"GITHUB_TOKEN={SECRET} tool",
        f"curl -u bob:{SECRET} x",
        json.dumps({"command": f'tool --password "{SECRET} two"'}),
        json.dumps({"args": ["--password", SECRET]}),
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
    lambda n: "curl " * (n // 5),
    lambda n: "curl -" + "s" * n,
    lambda n: "curl -s \\\n" * (n // 10),
    lambda n: "docker " * (n // 7),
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
