"""The secret check on skills keeps ordinary code and paths and still refuses secrets."""

from __future__ import annotations

import base64
import logging
import random
import re
import string
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from superbrain.adapters.harness_config.bootstrap_templates import plan_codex_bootstrap
from superbrain.application import _privacy_code_tokens
from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.application._privacy_code_tokens import CredentialLines, is_code_token
from superbrain.application._skill_promotion_eval import privacy_filter_check
from superbrain.application._skills_activate import apply_skill_privacy_op
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.canonical import canonical_json, digest_bytes
from superbrain.core.errors import BrainError
from superbrain.core.harnesses import CONNECTABLE_HARNESSES
from superbrain.core.hook_session import hook_stream_name
from superbrain.core.kernel import DEFAULT_SENSITIVE_KEYS, FilterPolicy
from superbrain.domain.skills.model import SkillResourceInput, render_skill_md
from superbrain.ports.doctor import DoctorScanLimits
from superbrain.storage._doctor_probes import run_privacy_rescan
from superbrain.storage.layout import DataRoot

CODE = (
    "hashlib.sha256(Path('uv.lock').read_bytes()).hexdigest()",
    "subprocess.run([sys.executable,'-m','pytest'],check=True)",
    "json.loads(Path('report.json').read_text(encoding='utf-8'))",
    "docs/superpowers/plans/2026-12-20-sp4-final-closure.md",
    "tests/integration/test_sp4_remed_d_m2.py::test_case_name_long",
    "`print(json.dumps(report,indent=2,ensure_ascii=False))`",
    "write.report('/state/report/run/state';fd=1,os[0],cd=1,io=1,-1[0],re[0],z())",  # refused once its path is hidden
    "https://docs.python.org/3/library/hashlib.html",
    "Path('GUIDE.md').write(json_blob)",  # nearly every character differs: decided by the distinct-count shortcut
)
# one part of each is not a plain name: a long number, a long number in a name, an over-long word, mostly short pieces
NOT_CODE = (
    "client.connection(number='4929123456781234')",
    "client.connect('Token84629175')",
    "client.connect('ajewoributalomeciguhy')",
    "f('ab;cd;ef;gi;Ha;ok;no;me;up;zu;7;Qu;Wy;name')",
)
FIXED_SECRETS = (
    "ghp_CanaryHookToken9876543210abcdef",
    "github_pat_canaryworktokenvalueplainwords",
    "sk-canary-token-value-plain-words-only",
    "AKIAIOSFODNN7EXAMPLE",
    "xoxb-canary-slack-token-words",
    "password=correct-horse-battery-staple",
    "postgres://service:correct-horse@localhost/app",
)
_ALNUM = string.ascii_letters + string.digits


def _pick(rnd: random.Random, alphabet: str, size: int) -> str:
    return "".join(rnd.choice(alphabet) for _ in range(size))


# name -> (generator, most values of 2000 that may pass inside code). The limits are the approved measurements
# (docs/superpowers/specs/2026-12-22-skill-privacy-code-tokens-proposal.md) with a small margin.
RANDOM_SECRETS: dict[str, tuple[Callable[[random.Random], str], int]] = {
    "alnum-24": (lambda r: _pick(r, _ALNUM, 24), 12),
    "alnum-32": (lambda r: _pick(r, _ALNUM, 32), 3),
    "alnum-40": (lambda r: _pick(r, _ALNUM, 40), 0),
    "aws-40": (lambda r: _pick(r, _ALNUM + "+/", 40), 1),
    "base64-24-bytes": (lambda r: base64.b64encode(r.randbytes(24)).decode(), 4),
    "base64-32-bytes": (lambda r: base64.b64encode(r.randbytes(32)).decode(), 1),
    "hex-40": (lambda r: _pick(r, "0123456789abcdef", 40), 4),
    "groups-4x4": (lambda r: "-".join(_pick(r, string.ascii_lowercase, 4) for _ in range(4)), 600),
    "groups-5x4": (lambda r: "-".join(_pick(r, string.ascii_lowercase, 4) for _ in range(5)), 400),
    "groups-4x4-upper-digit": (
        lambda r: "-".join(_pick(r, string.ascii_uppercase + string.digits, 4) for _ in range(4)),
        220,
    ),
    "base32-16": (lambda r: _pick(r, string.ascii_uppercase + "234567", 16), 320),
    "symbols-24": (lambda r: _pick(r, _ALNUM + "!@#$%^&*()-_=+[]{};:,.<>?/|~", 24), 70),
    "symbols-32": (lambda r: _pick(r, _ALNUM + "!@#$%^&*()-_=+[]{};:,.<>?/|~", 32), 24),
}


def _save(procedure: str = "Run the tests.", *, resource: str | None = None, title: str = "Fix report hash") -> None:
    apply_skill_privacy_op(
        PrivacyFilter(),
        title=title,
        when_to_use="When a report is wrong",
        procedure=procedure,
        pitfalls="None",
        verification="Run the check",
        harness_notes=None,
        tags=("report",),
        capabilities=(),
        resources=()
        if resource is None
        else (SkillResourceInput(name="notes.md", encoding="utf-8", content=resource),),
        fpolicy=FilterPolicy(),
    )


@pytest.mark.parametrize("code", CODE)
def test_code_is_saved_promoted_and_not_reported_by_doctor(code: str) -> None:
    text = f"1. Run {code} in the checkout."
    _save(text)
    _save(resource=text)
    assert privacy_filter_check(PrivacyFilter(), {"resources": {"SKILL.md": text}}, {}) == (0, 0)
    skill_md = render_skill_md(
        title="Fix report hash",
        when_to_use="When a report is wrong",
        procedure=text,
        pitfalls="None",
        verification="Run the check",
        harness_notes=None,
    )
    assert KernelPrivacyScanner().scan_stored_bytes(skill_md) == ()


def test_only_the_scan_of_stored_data_uses_the_skill_rule(tmp_path: Path) -> None:
    text = f"1. Run {CODE[0]} in the checkout.".encode()
    blob = tmp_path / "blob"
    blob.write_bytes(text)
    root = DataRoot.at(tmp_path / "root")
    root.logs_dir.mkdir(parents=True)
    (root.logs_dir / "daemon.log").write_bytes(text)
    digest = digest_bytes(text)
    summary = run_privacy_rescan(root, [(digest, blob, len(text))], DoctorScanLimits(), KernelPrivacyScanner())
    assert summary.scanned_items == 2 and summary.findings == ()
    # doctor uses this one on text it is about to print, which is not a skill
    assert KernelPrivacyScanner().scan_bytes(text) == ("privacy_filter_redacted",)

    # doctor's own reports are full of digests and times: they are searched for secrets, but not for random text
    finding = f"1 finding(s): cas:{digest[:19]}:privacy_filter_redacted:{digest}"
    secret = "sk-ant-" + "api03-" + "Ab1" * 20
    for detail, own, other in (
        ("oldest_pending_at=1798113297 errors=0", 0, 1), (finding, 0, 1), ("password=hunter2-canary-value", 1, 1),
        (f"cannot read {secret}", 1, 1),
        # only the filter's own rules know this one: it keeps them running on doctor's reports
        ("cannot open postgres://svc:hunter2-canary-value@localhost/app", 1, 1),
    ):
        report = canonical_json({"checks": [{"detail": detail}]})
        blob.write_bytes(report)
        item = (digest_bytes(report), blob, len(report))
        for reports, found in ((frozenset({item[0]}), own), (frozenset[str](), other)):
            again = run_privacy_rescan(root, [item], DoctorScanLimits(), KernelPrivacyScanner(), reports)
            assert (again.scanned_items, bool(again.findings)) == (2, bool(found)), (detail, reports)


def test_the_configuration_written_for_codex_is_not_reported_wherever_it_is_installed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rnd = random.Random(20261224)
    scanner = KernelPrivacyScanner()
    letters = string.ascii_letters + string.digits
    for _ in range(100):
        user, folder, name, secret = ("".join(rnd.choices(letters, k=size)) for size in (7, 9, 8, 48))
        monkeypatch.setattr(sys, "executable", rf"C:\Users\{user}\{folder}\.venv\Scripts\python.exe")
        profile = Path(rf"C:\Users\{user}\super-brain2\codex.{name}.profile.json")
        plan = plan_codex_bootstrap(checkout_root=tmp_path, profile_path=profile)
        config = next(target.preview_text for target in plan.targets if target.rel_path == ".codex/config.toml")
        assert name in config and scanner.scan_stored_bytes(config.encode()) == ()
        assert scanner.scan_stored_bytes(f"{config}note = '{secret}'\n".encode()) == ("privacy_filter_redacted",)


@pytest.mark.parametrize("secret", FIXED_SECRETS)
@pytest.mark.parametrize("shape", ("{}", "client.connect('{}')", "docs/plans/{}/notes.md"))
def test_known_secret_shapes_are_refused_everywhere(secret: str, shape: str) -> None:
    text = f"1. Run {shape.format(secret)} in the checkout."
    with pytest.raises(BrainError, match="privacy filter rejected"):
        _save(text)
    with pytest.raises(BrainError, match="privacy filter rejected"):
        _save(resource=text)
    assert privacy_filter_check(PrivacyFilter(), {"resources": {"SKILL.md": text}}, {})[0] > 0
    assert KernelPrivacyScanner().scan_bytes(text.encode()) != ()
    assert KernelPrivacyScanner().scan_stored_bytes(text.encode()) != ()


@pytest.mark.parametrize("name", RANDOM_SECRETS)
def test_random_secrets_inside_code_stay_refused(name: str) -> None:
    make, most = RANDOM_SECRETS[name]
    rnd = random.Random(20261222)
    policy = FilterPolicy(allow_code_tokens=True)
    lines: list[str] = [f"client.connect('{make(rnd)}')" for _ in range(2000)]
    flt = PrivacyFilter()
    passed = 0
    for start in range(0, len(lines), 1000):
        chunk = lines[start : start + 1000]
        out = flt.apply(list(chunk), policy).value
        assert isinstance(out, list)
        passed += sum(before == after for before, after in zip(chunk, out, strict=True))
    assert passed <= most


@pytest.mark.parametrize("text", NOT_CODE)
def test_a_part_that_is_not_a_name_keeps_the_token_refused(text: str) -> None:
    with pytest.raises(BrainError, match="privacy filter rejected"):
        _save(f"1. Run {text} in the checkout.")


@pytest.mark.parametrize(
    ("kept", "refused"),
    (
        ("documents/12345678", "documents/123456789"),  # digits of a number
        ("Report1234", "Report12345"),  # digits of a number inside a name
        ("reportandtables", "reportsandtables"),  # letters of a word
        ("documents/bcd", "documents/bcdf"),  # letters of a word without a vowel
        ("https", "httpq"),
        ("AbcDefg", "AbDefg"),  # mean length of the words in a name
        ("docs/ab/cd", "docs/ab/cde"),  # share of solid names
        ("docs.ab", "doc.ab"),  # letters of a solid name
        ("docs/1234", "docs/12345"),  # digits are never solid
    ),
)
def test_each_limit_has_a_case_on_both_sides(kept: str, refused: str) -> None:
    assert is_code_token(kept) and not is_code_token(refused)


def test_other_data_is_filtered_as_before() -> None:
    for code in CODE:
        assert PrivacyFilter().apply({"output": f"ran {code} now"}, FilterPolicy()).redacted_count == 1


@pytest.mark.parametrize("prefix", ("", "é "))
def test_both_scan_paths_apply_the_same_rule(prefix: str) -> None:
    policy = FilterPolicy(allow_code_tokens=True)
    secret = "q8Zr2Lm9Xv4Tn7Wp1Ks6Jd3Hf5"
    text = f"{prefix}{CODE[0]} then {secret} then {CODE[3]}"
    out = PrivacyFilter().apply(text, policy)
    assert out.value == text.replace(secret, "[redacted]")
    # one secret must not ride along in a token that is otherwise code
    joined = f"{prefix}{CODE[0]}+{secret}"
    assert PrivacyFilter().apply(joined, policy).redacted_count == 1


def test_a_refusal_logs_the_field_and_never_the_text(caplog: pytest.LogCaptureFixture) -> None:
    secret = "q8Zr2Lm9Xv4Tn7Wp1Ks6Jd3Hf5"
    with caplog.at_level(logging.WARNING), pytest.raises(BrainError):
        _save(f"Use {secret} here")
    assert "procedure" in caplog.text and "title" not in caplog.text
    assert secret not in caplog.text
    caplog.clear()
    with caplog.at_level(logging.WARNING), pytest.raises(BrainError):
        _save(resource=f"Use {secret} here")
    assert "resources" in caplog.text
    assert secret not in caplog.text and "notes.md" not in caplog.text


@pytest.mark.parametrize("text", ("api_key=[redacted] here", "an unclosed <private> block"))
def test_every_refusal_names_its_field(caplog: pytest.LogCaptureFixture, text: str) -> None:
    with caplog.at_level(logging.WARNING), pytest.raises(BrainError, match="privacy filter rejected"):
        _save(text)
    assert caplog.messages == ["privacy filter rejected skill fields: procedure"]


_WORDS = "correct horse battery staple river stone happy garden silver monkey planet window".split()
PLAIN_SECRETS: tuple[Callable[[random.Random], str], ...] = (
    lambda r: "-".join(r.choice(_WORDS) for _ in range(5)),
    lambda r: r.choice(_WORDS).title() + r.choice(_WORDS).title() + _pick(r, string.digits, 4),
    lambda r: _pick(r, string.ascii_lowercase, 15),
    lambda r: "-".join(_pick(r, string.ascii_lowercase, 4) for _ in range(4)),
)
NAMED_SECRET_LINES = (
    "export DB_PASSWORD={}",
    "MYSQL_ROOT_PASSWORD={}",
    "SECRET_KEY={}",
    "GITHUB_TOKEN={}",
    'os.environ["DB_PASSWORD"]="{}"',
    'os.getenv("DB_PASSWORD","{}")',
    'connect(token="{}",check=True)',
    'dbPassword="{}"',
    'settings.password.value="{}"',
    'DB_PASSWORD = "service/{}"',
    "db_password: service/account/{}",
    "--db-password service/account/{}",
    "The password is service/account/{} here",
    "DB_PASS=service/{}",
    'env["DB_PASS"] = "service/account/{}"',
    'dbPass = "service/account/{}"',
    'login(user="bob",passcode="{}")',
    "API_KEYS=service/{}",
    "api_keys: service/account/{}",
    "GITHUB_TOKENS=service/{}",
    "MYTOKEN=service/{}",
    "S3_ACCESS_KEY=service/{}",
    "CREDS=service/{}",
    "DB_PASS_PROD=service/{}",
    "DB_PASS1=service/{}",
    "SSHPASS=service/{}",
    "--pass service/account/{}",
    'getenv("DB_PASS","service/{}")',
    "SLACK_TOKEN=count/{}",
    "m\u1eadt kh\u1ea9u: service/account/{}",
    "Ma\u0323\u0302t kha\u0302\u0309u: service/account/{}",
)


@pytest.mark.parametrize("prefix", ("", "é "))
@pytest.mark.parametrize("line", NAMED_SECRET_LINES)
def test_a_line_that_names_a_credential_keeps_the_strict_rule(line: str, prefix: str) -> None:
    rnd = random.Random(20261222)
    values = [make(rnd) for make in PLAIN_SECRETS for _ in range(25)]
    texts: list[str] = [f"Run {CODE[0]}\n{prefix}{line.format(value)}\nthen {CODE[3]}" for value in values]
    strict = PrivacyFilter().apply(list(texts), FilterPolicy()).value
    skill = PrivacyFilter().apply(list(texts), FilterPolicy(allow_code_tokens=True)).value
    assert isinstance(strict, list) and isinstance(skill, list)
    named = [str(text).split("\n")[1] for text in strict]
    assert sum("[redacted]" in text for text in named) >= len(values) // 4  # the strict rule has work to do here
    for text, before, after in zip(texts, named, skill, strict=True):
        first, _, last = text.split("\n")
        assert after == f"{first}\n{before}\n{last}"  # strict on that line only


def test_a_named_secret_is_refused_by_every_skill_check() -> None:
    text = "1. Run it.\nexport DB_PASSWORD=RiverStone2026Garden"
    with pytest.raises(BrainError, match="privacy filter rejected"):
        _save(text)
    with pytest.raises(BrainError, match="privacy filter rejected"):
        _save(resource=text)
    assert privacy_filter_check(PrivacyFilter(), {"resources": {"SKILL.md": text}}, {}) != (0, 0)
    assert KernelPrivacyScanner().scan_stored_bytes(text.encode()) != ()


@pytest.mark.parametrize("newline", ("\n", "\r\n", "\r"))
@pytest.mark.parametrize("prefix", ("", "é "))
def test_the_same_token_is_judged_by_the_line_it_is_on(prefix: str, newline: str) -> None:
    token = "client.connect('RiverStone2026Garden')"
    policy = FilterPolicy(allow_code_tokens=True)
    plain, named = f"{prefix}run {token} now", f"{prefix}password for {token} now"
    hidden = named.replace(token, "[redacted]")
    for lines in ([plain, named, plain], [named, plain, named], [named, named, plain, plain]):
        out = PrivacyFilter().apply(newline.join(lines), policy)
        assert out.value == newline.join(hidden if line == named else line for line in lines)


@pytest.mark.parametrize("name", sorted(DEFAULT_SENSITIVE_KEYS))
def test_every_name_the_filter_treats_as_sensitive_marks_its_line(name: str) -> None:
    for text in (name, name.upper(), f"my{name}s"):
        assert CredentialLines(f"{text} x").named_at(len(text) + 1)


@pytest.mark.parametrize("line", ("All tests passed: {}", "json.dumps(report, sort_keys=True); {}"))
def test_a_name_inside_an_ordinary_word_also_keeps_the_strict_rule(line: str) -> None:
    # accepted cost of the plain list; the measured share is in the design document
    with pytest.raises(BrainError, match="privacy filter rejected"):
        _save(line.format("documents/reports/monthly/summary-table.md"))
    _save(line.format("the report"))


def test_a_sentence_is_judged_apart_from_the_next_one() -> None:
    policy = FilterPolicy(allow_code_tokens=True)
    name = "WindowsPermissionGuard().check_ancestors(path)"
    kept = f"Call {name} first. All tests passed."
    assert PrivacyFilter().apply(kept, policy).value == kept
    named = f"The password goes to {name} first. Then stop."
    assert PrivacyFilter().apply(named, policy).value == named.replace(name, "[redacted]")
    # a full stop inside a name, or before a small letter, ends nothing
    assert PrivacyFilter().apply(f"The password, e.g. for {name}, is new.", policy).redacted_count == 1


def test_one_very_long_line_is_scanned_once(monkeypatch: pytest.MonkeyPatch) -> None:
    spans: list[tuple[int, int]] = []

    class Counting:
        def search(self, text: str, start: int, end: int) -> bool | None:
            spans.append((start, end))
            return "password" in text[start:end] or None

    monkeypatch.setattr(_privacy_code_tokens, "_CREDENTIAL_NAME", Counting())
    plain, named = "docs/plans/notes.md " * 5000, "password docs/plans/notes.md " * 5000
    text = f"{plain}\n{named}"
    lines = CredentialLines(text)
    starts = [m.start() for m in re.finditer("docs", text)]
    assert [lines.named_at(start) for start in starts] == [False] * 5000 + [True] * 5000
    assert spans == [(0, len(plain)), (len(plain) + 1, len(text))]


@pytest.mark.parametrize("harness_id", CONNECTABLE_HARNESSES)
def test_the_stored_scan_does_not_suspect_the_event_streams_brain_names(harness_id: str) -> None:
    scanner = KernelPrivacyScanner()
    names = [hook_stream_name(harness_id, f"{harness_id}:repo:{n}") for n in range(300)]
    assert [n for n in names if scanner.scan_stored_bytes(canonical_json({"producer_stream": n}))] == []
    assert [n for n in names if scanner.scan_stored_bytes(canonical_json([{"streams": [n]}]))] == []
    # Only a JSON value that is the name and nothing else is spared. Text is scanned in pieces, so a name at the edge of
    # one, or alone in the last one, says nothing about what it was joined to.
    suspected = next(n for n in names if scanner.scan_stored_bytes(n.encode()))
    edge = 32 * 1024
    for text in (" " * (edge - len(suspected)) + f"{suspected}+q7Zk2Vx9Lm4Rt8Wb1Ny6", "x " * (edge // 2) + suspected):
        assert scanner.scan_stored_bytes(text.encode())
    for part in ("+", ".", "/", "=", ":", '"', ","):
        for text in (f"{suspected}{part}q7Zk2Vx9Lm4Rt8Wb1Ny6", f"q7Zk2Vx9Lm4Rt8Wb1Ny6{part}{suspected}"):
            assert scanner.scan_stored_bytes(text.encode()), text
            assert scanner.scan_stored_bytes(canonical_json({"note": text})), text
    secret = "q7Zk2Vx9Lm4Rt8Wb1Ny6Pd3Hs5Jf0Gc"
    name = names[0]
    for text in (f"{name} {secret}", f"{name}{secret}", f"hook-{secret}", f"{name} password=hunter2hunter2"):
        assert scanner.scan_stored_bytes(text.encode()), text
        assert scanner.scan_stored_bytes(canonical_json({"note": text})), text
