"""The secret check on skills keeps ordinary code and paths and still refuses secrets."""

from __future__ import annotations

import base64
import logging
import random
import string
from collections.abc import Callable
from pathlib import Path

import pytest

from superbrain.application._privacy_canary import KernelPrivacyScanner
from superbrain.application._privacy_code_tokens import is_code_token
from superbrain.application._skill_promotion_eval import privacy_filter_check
from superbrain.application._skills_activate import apply_skill_privacy_op
from superbrain.application.privacy import PrivacyFilter
from superbrain.core.canonical import digest_bytes
from superbrain.core.errors import BrainError
from superbrain.core.kernel import FilterPolicy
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
    "`print(json.dumps(report,indent=2,sort_keys=True))`",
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
