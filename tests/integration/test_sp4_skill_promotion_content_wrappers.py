"""SP4-4 Skill Promotion: clean content, linear scaling, wrapper & filename gates (scoped ``runtime``)."""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Any, Literal

import pytest

from superbrain.core.errors import BrainError, ErrorCode
from superbrain.core.kernel import Principal, RepoPolicy
from tests.support import sp4_promotion_fixtures as _sp4_fixtures
from tests.support.sp4_promotion_fixtures import (
    DEFAULT_MIN_READ_ACKS,
    DefaultThresholdConfig,
    SkillPinRecord,
    SkillRef,
    SkillResource,
    SkillScope,
    SkillStatus,
    SkillVersionRecord,
    _has_abs_posix_path,
    assert_promotion_state_unchanged,
    build_repo_xy_batch_dataset,
    check_project_content,
    compute_skill_version_digest,
)
from tests.support.sp4_promotion_helpers import (
    _record_delivery_usage,
    _run_clean_content_through_gate,
    _setup_default_group_with_evidence,
    _setup_deploy_merge_fixture,
    _signed_batch,
    _signed_default_switch,
    _signed_merge,
)


def test_project_content_gate_allows_clean_relative_paths() -> None:
    """Round-4/5 F3-F4 positive twin: clean relative/Unicode/ratio prose passes batch and merge."""
    rel_body = (
        b"See docs/runbook.md, notes/checklist.md, builds/cache/, my_dir_/file.md, **builds/cache/**, "
        b"docs/**/file.md, assets/*/logo.png, *italic/rel/path*, _italic/rel/path_, <rel/path>, "
        b"~~docs/runbook.md~~, <em>fast</em>, <code>rel/path</code>, "
        b"Check **/file.md and **the runbook** first, Check */file.md and *the runbook* first, "
        b"Check ~~/file.md and ~~the runbook~~ first, Check _/file.md and _the runbook_ first, "
        b"Check ***/file.md and ***the runbook*** first, Check ___/file.md and ___the runbook___ first.\n\n"
        b"Check **/file.md\n\nThen match docs/**\n\nCheck **/file.md\r\n\r\nThen **match** docs/**\n\n"
        b"# Heading **/file.md\nThen **the runbook** first\n\n"
        b"- item 1 **/file.md\n- item 2 **the runbook** first\n\n"
        b"1. first **/file.md\n2. second **the runbook** first\n\n"
        b"> quote **/file.md\n\n> **the runbook**\n\n"
        b"<div><em>fast</em></div>, <code>**rel/path**</code>, "
        b"<a><b><c><d><e><f>docs/runbook.md</f></e></d></c></b></a>, "
        + ("**a " * 300).encode("ascii")
        + b"docs/runbook.md"
        + (" b**" * 300).encode("ascii")
        + b", "
        + ("Check */rel/path _rel/path ~rel/path " * 200).encode("ascii")
        + b"notes/donn\xc3\xa9es/, "
        b"notes/donn\xc3\xa9es/r\xc3\xa9sum\xc3\xa9.md, v2.1, ratio 1/2.5.\n"
    )
    for gate in ("batch", "merge", "default_switch"):
        _run_clean_content_through_gate(gate, rel_body, "rel")
    for clean_block in (
        b"Check **/file.md\n\nThen match docs/**\n",
        b"Check **/file.md\r\n\r\nThen **match** docs/**\n",
        b"# Heading **/file.md\nThen **the runbook** first\n",
        b"- item 1 **/file.md\n- item 2 **the runbook** first\n",
        b"1. first **/file.md\n2. second **the runbook** first\n",
        b"> quote **/file.md\n\n> **the runbook**\n",
        b"<a><b><c><d><e><f>docs/runbook.md</f></e></d></c></b></a>\n",
        (("**a " * 300) + "docs/runbook.md" + (" b**" * 300) + "\n").encode("ascii"),
        ("Check */rel/path _rel/path ~rel/path " * 400).encode("ascii"),
    ):
        assert check_project_content((SkillResource("SKILL.md", clean_block),)) == ()
    assert _sp4_fixtures._iter_inline_blocks("<script>\na\n</\u017fcript>\n\nb\n</script>\n") == [
        "<script>\na\n</\u017fcript>\n\nb\n</script>"
    ]
    assert _has_abs_posix_path("See </span\r> here.") is False
    assert _has_abs_posix_path("See </span\x0c> here.") is False


@pytest.mark.parametrize("gate", ("batch", "merge", "default_switch"))
@pytest.mark.parametrize(
    ("case_id", "snippet"),
    [
        pytest.param(
            "blockquote_depth_change",
            b"> quote 1 **/file.md\n> > quote 2 **the runbook**\n\n> quote 1 **/file.md\n> > quote 2 docs/**\n",
            id="blockquote_depth_change",
        ),
        pytest.param(
            "blockquote_nested_list",
            b"> - **/file.md\n> - docs/**\n\n> > quote 2 **/file.md\n> - docs/**\n",
            id="blockquote_nested_list",
        ),
        pytest.param(
            "fence_info_isolated",
            b"```text **/file.md\nline\n```\n\ndocs/**\n\n~~~text **/file.md\nline\n~~~\n\ndocs/**\n",
            id="fence_info_isolated",
        ),
        pytest.param(
            "indented_list_siblings",
            b"- a\n    - **/file.md\n    - docs/**\n\n    - **/file.md\n  - docs/**\n",
            id="indented_list_siblings",
        ),
        pytest.param(
            "setext_headings",
            b"H1\n===\n**/file.md\nSub\n===\ndocs/**\n\nH2\n---\n**/file.md\nSub2\n---\ndocs/**\n",
            id="setext_headings",
        ),
        pytest.param(
            "inline_html_zero_space",
            (
                b"<em>docs</em>/runbook.md, docs<em>/runbook.md</em>, **docs**/runbook.md, "
                b"<code>my</code>/rel/path, <em>**docs**</em>/runbook.md\n"
            ),
            id="inline_html_zero_space",
        ),
        pytest.param(
            "html_quoted_gt_and_void_tags",
            (
                b'<a title=">" href=docs/guide/>docs</a>\n\n'
                b'<a title="> <b>">docs</a><em><c><d><e><f><g>docs/runbook.md</g></f></e></d></c></em>\n\n'
                b"<area> <base> <br> <col> <embed> <hr> <img> <input> <link> <meta> "
                b"<param> <source> <track> <wbr> docs/runbook.md\n\n"
                + (b"<input type=text>" * 7)
                + b"\n"
            ),
            id="html_quoted_gt_and_void_tags",
        ),
        pytest.param(
            "linear_scale_3000_tags",
            ("<em>fast</em> " * 3000).encode("ascii") + b"docs/runbook.md\n",
            id="linear_scale_3000_tags",
        ),
        pytest.param(
            "comment_and_attr_clean_wrappers",
            (
                b"<!-- docs/runbook.md -->\n"
                b"<!-- <em>docs</em>/runbook.md -->\n"
                b"<!-- **builds/cache/** -->\n"
                b'<a title="builds/cache/">docs</a>\n'
                b'<a title="docs/**/file.md" alt="**the runbook**">docs</a>\n'
                b"<a href=docs/guide/>docs</a>\n"
            ),
            id="comment_and_attr_clean_wrappers",
        ),
        pytest.param(
            "angle_gt_and_quote_clean",
            (
                b"See docs/runbook.md> next, <rel/path>, <em>docs</em>/runbook.md, "
                b'<a title="use <b>" alt="x=" href=docs/guide/>docs</a>, '
                b'<a title="example <b attr=">docs</a>, '
                b"<a title='example <b attr='>docs</a>, "
                b'<a title="example <b attr=" alt="x=">docs</a>, '
                b'Click <a title="example <b attr=">see "docs"</a>, and '
                b'<a title="x <img title=">" src=docs/rel/></a>'
                b"<b><c><d><e><f><g>docs/runbook.md</g></f></e></d></c></b>\n"
            ),
            id="angle_gt_and_quote_clean",
        ),
        pytest.param(
            "nested_inline_html_and_list_fence_clean",
            (
                b"docs<em><strong>/runbook.md</strong></em>\n"
                b"docs<span><em><strong>/runbook.md</strong></em></span>\n"
                b"**docs<em><strong>/runbook.md</strong></em>**\n"
                b"docs<b></b>/runbook.md\n"
                b"docs/<br/>runbook.md\n"
                b"<em>docs</em><br/><em>sub/runbook.md</em>\n\n"
                b"- ```text docs/guide.md\n  Check **/file.md\n\n  Then match docs/**\n  ```\n\n"
                b"  - ~~~\n    rel/path\n    ~~~\n# Check **/file.md\nThen the runbook** first\n\n"
                b"```\nCheck **/file.md\n\nThen match docs/**\n```\n"
            ),
            id="nested_inline_html_and_list_fence_clean",
        ),
        pytest.param(
            "list_fence_dedent_continuation_and_nested_void_clean",
            (
                b"- item\n    ```\n    **/file.md\n    ```\n    docs/**\n\n"
                b"- item\n    ~~~\n    **/file.md\n    ~~~\n    docs/**\n\n"
                b"- ```\n  code\n# **/file.md\ndocs/**\n\n"
                b"- ~~~\n  code\n# **/file.md\ndocs/**\n\n"
                b"> - item\n>     ```\n>     **/file.md\n>     ```\n>     docs/**\n\n"
                b"> - ```\n>   code\n> # **/file.md\n> docs/**\n\n"
                b"docs<em><br/>rel/path</em>\n"
                b"docs<em><hr/>rel/path</em>\n"
                b"docs<em><div>rel/path</div></em>\n"
                b"docs<em><span/>rel/path</em>\n"
            ),
            id="list_fence_dedent_continuation_and_nested_void_clean",
        ),
        pytest.param(
            "container_exit_and_tab_stop_clean",
            (
                b"- > ```\n  > code\n> # **/file.md\n> docs/**\n\n"
                b"- item\n  > ```\n  > code\n> # **/file.md\n> docs/**\n\n"
                b"1. > ```\n   > code\n> # **/file.md\n> docs/**\n\n"
                b"> - > ```\n>   > code\n> > # **/file.md\n> > docs/**\n\n"
                b"> - ```\n>   code\n> - # **/file.md\n> docs/**\n\n"
                b"  - > ~~~\n  > code\n  > - # **/file.md\n  > docs/**\n\n"
                # Post-blank genuine indented code block (in_paragraph=False) followed by ATX dedent
                b"- item\n\n  \t\t```\n  # **/file.md\n  docs/**\n\n"
                # Active-paragraph continuation with >=4 visual cols (in_paragraph=True keeps item paragraph open)
                b"- item\n  \t\t```\n  # **/file.md\n  docs/**\n\n"
                b"- item\n \t\t```\n  # **/file.md\n  docs/**\n\n"
                b"1. item\n\t\t```\n   # **/file.md\n   docs/**\n\n"
                b"- item\n    \t```\n  # **/file.md\n  docs/**\n\n"
                b"\t```\n# **/file.md\ndocs/**\n\n"
                b" \t```\n# **/file.md\ndocs/**\n\n"
                b"  \t```\n# **/file.md\ndocs/**\n\n"
                b"   \t```\n# **/file.md\ndocs/**\n\n"
                b"> \t\t```\n> # **/file.md\n> docs/**\n\n"
                b"-\t\t```\n  # **/file.md\n  docs/**\n\n"
                b"1.\t\t```\n   # **/file.md\n   docs/**\n\n"
                b"> \t```\n> **/file.md\n> ```\n# **/file.md\ndocs/**\n\n"
                b"- item\n\t```\n\t**/file.md\n\t```\n\tdocs/**\n\n"
                b"1. item\n \t```\n   **/file.md\n   ```\n   docs/**\n\n"
                b"- See **/file.md\n  \t---\n  docs/**\n\n"
                b"> See **/file.md\n> \t---\n> docs/**\n"
            ),
            id="container_exit_and_tab_stop_clean",
        ),
        pytest.param(
            "lazy_hr_matched_setext_and_empty_list_clean",
            (
                b"> See **/file.md\n---\ndocs/**\n\n"
                b"- See **/file.md\n***\ndocs/**\n\n"
                b"> > See **/file.md\n> ___\n> docs/**\n\n"
                b"> See **/file.md\n> ===\n> docs/**\n\n"
                b"- See **/file.md\n  ===\n  docs/**\n\n"
                b"> See **/file.md\nlazy line\n> ===\n> docs/**\n\n"
                b"-\n    ```\n    **/file.md\n    ```\n    docs/**\n\n"
                b"1.\n     ```\n     **/file.md\n     ```\n     docs/**\n\n"
                b"- item\n\n    ```\n    **/file.md\n    ```\n    docs/**\n\n"
                b"- -\n\n    ```\n    **/file.md\n    ```\n    docs/**\n\n"
                b"-\n  # h1\n\n    ```\n    **/file.md\n    ```\n    docs/**\n"
            ),
            id="lazy_hr_matched_setext_and_empty_list_clean",
        ),
        pytest.param(
            "ordered_and_empty_list_sibling_exit_clean",
            (
                b"1. See **/file.md\n2. docs/**\n\n"
                b"1) See **/file.md\n2) docs/**\n\n"
                b"2. See **/file.md\n3. docs/**\n\n"
                b"1. See **/file.md\n2) docs/**\n\n"
                b"1. See **/file.md\n2.\n3. docs/**\n\n"
                b"> 1. See **/file.md\n> 2. docs/**\n\n"
                b"1. > See **/file.md\n2. docs/**\n\n"
                b"1. See **/file.md\n-\ndocs/**\n\n"
                b"- See **/file.md\n2. docs/**\n\n"
                b"- See **/file.md\n*\ndocs/**\n\n"
                b"> 1. See **/file.md\n2. docs/**\n\n"
                b"1. outer\n   - See **/file.md\n2. docs/**\n\n"
                b"> See **/file.md\n2. docs/**\n\n"
                b"> See **/file.md\n*\ndocs/**\n\n"
                b"1. item\n   > See **/file.md\n   2. docs/**\n\n"
                b"- 1. See **/file.md\n   2. docs/**\n\n"
                b"> - See **/file.md\n> 2. docs/**\n\n"
                b"1. See **/file.md\n*\ndocs/**\n\n"
                b"1. See **/file.md\n+\ndocs/**\n\n"
                b"1. See **/file.md\n2.   \n3. docs/**\n\n"
                b"1. See **/file.md\n1.\ndocs/**\n"
            ),
            id="ordered_and_empty_list_sibling_exit_clean",
        ),
        pytest.param(
            "html_block_type1_type6_relative_clean",
            (
                b"See docs<menu>rel/path</menu> here.\n"
                b"See docs<summary>rel/path</summary> here.\n"
                b"See docs<caption>rel/path</caption> here.\n"
                b"See docs<script>rel/path</script> here.\n"
                b"See docs<style>rel/path</style> here.\n"
                b"See docs<textarea>rel/path</textarea> here.\n"
                b"See docs<iframe>rel/path</iframe> here.\n"
                b"See docs<title>rel/path</title> here.\n"
                b"See docs<option>rel/path</option> here.\n"
                b"See docs<search>rel/path</search> here.\n"
                b"See docs<basefont>rel/path</basefont> here.\n"
                b"See docs<frame>rel/path</frame> here.\n"
            ),
            id="html_block_type1_type6_relative_clean",
        ),
        pytest.param(
            "html_block_interrupts_paragraph_clean",
            (
                b"See **/file.md\n<menu>\ndocs/**\n</menu>\n\n"
                b"See **/file.md\n<script>\n> x\n```\n</script>\ndocs/**\n\n"
                b"See **/file.md\n<script>a</script>\ndocs/**\n\n"
                b"See **/file.md\n<pre>x</pre>\ndocs/**\n\n"
                b"See **/file.md\n<div>\ndocs/**\n</div>\n\n"
                b"See **/file.md\n   <div>\ndocs/**\n\n**a**\n\n"
                b"See **/file.md\n</div>\ndocs/**\n\n"
                b"> See **/file.md\n> <div>\n> docs/**\n> </div>\n\n"
                b"> See **/file.md\n<div>\ndocs/**\n\n"
                b"- See **/file.md\n  <div>\n  docs/**\n\n"
                b"- See **/file.md\n<div>\ndocs/**\n\n"
                b"- a\n  \t<div>\n  docs/**\n\n"
                b"See **/file.md\n<!-- **Read -->\n**next**\n\n"
                b"See **/file.md\n<!--\ndocs/**\n-->\n\n"
                b"See **/file.md\n<?php\ndocs/**\n?>\n\n"
                b"See **/file.md\n<!DOCTYPE html>\ndocs/**\n\n"
                b"See **/file.md\n<![CDATA[\ndocs/**\n]]>\n\n"
                b"See **/file.md\n<STYLE>\na {}\n</STYLE>\ndocs/**\n\n"
                b"See **/file.md\n<textarea>x</textarea>\ndocs/**\n\n"
                b"<div>\n**/file.md\n\ndocs/**\n\n"
                b"<span>\n**/file.md\n\n</span>\ndocs/**\n\n"
                b"See </span > here.\n\n"
                b"See </span\t> here.\n\n"
                b"See </span\n> here.\n\n"
                b"See </span\x0c> here.\n\n"
                b"See **/file.md\r\rdocs/**\r\r"
                b"See **/file.md\r\n\r\ndocs/**\r\n\r\n"
                + "<div>\n\u2028\nSee **/file.md\n\ndocs/**\n</div>\n".encode("utf-8")
            ),
            id="html_block_interrupts_paragraph_clean",
        ),
    ],
)
def test_project_content_gate_allows_markdown_and_html_clean_blocks(
    gate: Literal["batch", "merge", "default_switch"],
    case_id: str,
    snippet: bytes,
) -> None:
    """Round-12/13 positive twins: each block/HTML structural case passes every promotion gate independently."""
    _run_clean_content_through_gate(gate, snippet, case_id, use_batch_ack_seed=True)
    assert check_project_content((SkillResource("SKILL.md", snippet),)) == ()


@pytest.mark.parametrize(
    ("label", "payload", "expected"),
    [
        pytest.param(
            "hr_nonmatching", ("***" + (" " * 12000) + "x\n").encode("ascii"), (), id="hr_nonmatching"
        ),
        pytest.param(
            "dash_nonmatching", ("---" + (" " * 12000) + "x\n").encode("ascii"), (), id="dash_nonmatching"
        ),
        pytest.param(
            "html_unclosed_nonmatching",
            ("<a " + (" " * 12000) + "x\n").encode("ascii"),
            (),
            id="html_unclosed_nonmatching",
        ),
        pytest.param(
            "html_unclosed_with_later_tag",
            ("<a " + (" " * 12000) + "x <b>y</b>\n").encode("ascii"),
            (),
            id="html_unclosed_with_later_tag",
        ),
        pytest.param(
            "angle_repeated_unclosed", ("</x " * 4000 + "\n").encode("ascii"), (), id="angle_repeated_unclosed"
        ),
        pytest.param("hr_matching", ("***" + (" " * 12000) + "\n").encode("ascii"), (), id="hr_matching"),
        pytest.param("html_matching", ("<a" + (" " * 12000) + ">docs</a>\n").encode("ascii"), (), id="html_matching"),
        pytest.param(
            "inline_3000_tags", (("<em>fast</em> " * 3000) + "\n").encode("ascii"), (), id="inline_3000_tags"
        ),
        pytest.param(
            "comment_unclosed_with_gt",
            (("<!--" * 15000) + ">\n").encode("ascii"),
            (),
            id="comment_unclosed_with_gt",
        ),
        pytest.param(
            "comment_early_close_then_unclosed",
            ("<!--ok-->" + ("<!--" * 14997) + ">\n").encode("ascii"),
            (),
            id="comment_early_close_then_unclosed",
        ),
        pytest.param(
            "comment_closed_at_end",
            (("<!--" * 15000) + "-->\n").encode("ascii"),
            (),
            id="comment_closed_at_end",
        ),
        pytest.param(
            "angle_numeric_unclosed_with_gt",
            (("<1" * 28000) + ">\n").encode("ascii"),
            (),
            id="angle_numeric_unclosed_with_gt",
        ),
        pytest.param(
            "html_attr_unclosed_with_gt",
            (("<a " * 20000) + ">\n").encode("ascii"),
            (),
            id="html_attr_unclosed_with_gt",
        ),
        pytest.param(
            "html_unclosed_quote_cross_tag",
            ('<a title="' + ("<b " * 19000) + '=">\n').encode("ascii"),
            (),
            id="html_unclosed_quote_cross_tag",
        ),
        pytest.param(
            "html_2000_quoted_attrs",
            (('<a title="rel/path">ok</a> ' * 2000) + "\n").encode("ascii"),
            (),
            id="html_2000_quoted_attrs",
        ),
        pytest.param(
            "list_quote_prefix_stress",
            ((("- > " * 4000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="list_quote_prefix_stress",
        ),
        pytest.param(
            "repeated_empty_inline_tags_stress",
            (("<b></b>" * 4000) + "docs/runbook.md\n").encode("ascii"),
            (),
            id="repeated_empty_inline_tags_stress",
        ),
        pytest.param(
            "nested_list_depth2000_continuation_stress",
            ((("- " * 2000) + "x\n" + ("  " * 2000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="nested_list_depth2000_continuation_stress",
        ),
        pytest.param(
            "nested_list_depth2000_blank_lines_stress",
            ((("- " * 2000) + "x\n" + ("\n" * 2000) + ("  " * 2000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="nested_list_depth2000_blank_lines_stress",
        ),
        pytest.param(
            "nested_list_depth2000_fence_stress",
            (
                ("- " * 2000)
                + "```\n"
                + ("\n" * 2000)
                + ("  " * 2000)
                + "docs/runbook.md\n"
                + ("  " * 2000)
                + "```\n"
            ).encode("ascii"),
            (),
            id="nested_list_depth2000_fence_stress",
        ),
        pytest.param(
            "nested_list_depth1000_tab_quote_stress",
            ((("- > " * 1000) + "x\n" + ("\t> " * 1000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="nested_list_depth1000_tab_quote_stress",
        ),
        pytest.param(
            "html_block_type1_unclosed_stress",
            (("See **ok\n<script>\n" + ("x " * 10000) + "\n").encode("ascii")),
            (),
            id="html_block_type1_unclosed_stress",
        ),
        pytest.param(
            "html_block_type2_repeated_stress",
            ((("<!--ok-->\n" * 4000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="html_block_type2_repeated_stress",
        ),
        pytest.param(
            "html_block_depth2000_nested_list_stress",
            ((("- " * 2000) + "x\n" + ("  " * 2000) + "<div>\n" + ("  " * 2000) + "docs/runbook.md\n").encode("ascii")),
            (),
            id="html_block_depth2000_nested_list_stress",
        ),
    ],
)
def test_project_content_gate_linear_scaling_on_matching_and_nonmatching_inputs(
    label: str,
    payload: bytes,
    expected: tuple[str, ...],
) -> None:
    """Round-13 Imp #4: matching and nonmatching Setext/HR and HTML inputs run in strict O(N) time."""
    started = time.perf_counter()
    got = check_project_content((SkillResource("SKILL.md", payload),))
    elapsed = time.perf_counter() - started
    assert got == expected, f"{label}: unexpected hits {got!r}"
    assert elapsed < 0.25, f"{label}: non-linear scan took {elapsed:.3f}s"


@pytest.mark.parametrize(
    ("label", "n_small", "n_large", "factory", "expected"),
    [
        pytest.param(
            "comment_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("<!--" + ("x" * 180)) * n + ">",
            False,
            id="comment_unclosed_with_gt",
        ),
        pytest.param(
            "comment_early_close_then_unclosed",
            2000,
            20000,
            lambda n: "<!--ok-->" + ("<!--" + ("x" * 180)) * n + ">",
            False,
            id="comment_early_close_then_unclosed",
        ),
        pytest.param(
            "angle_numeric_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("<1" + ("x" * 180)) * n + ">",
            False,
            id="angle_numeric_unclosed_with_gt",
        ),
        pytest.param(
            "html_attr_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("<a " + ("x" * 180)) * n + ">",
            False,
            id="html_attr_unclosed_with_gt",
        ),
        pytest.param(
            "nested_list_depth_continuation_scaling",
            300,
            5000,
            lambda n: ("- " * n) + "x\n" + (("  " * n) + "docs/runbook.md\n") * 5,
            False,
            id="nested_list_depth_continuation_scaling",
        ),
        pytest.param(
            "close_tag_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("</a " + ("x" * 180)) * n + ">",
            True,
            id="close_tag_unclosed_with_gt",
        ),
        pytest.param(
            "close_tag_nbsp_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("</span\u00a0" + ("x" * 180)) * n + ">",
            True,
            id="close_tag_nbsp_unclosed_with_gt",
        ),
        pytest.param(
            "close_tag_whitespace_unclosed_with_gt",
            2000,
            20000,
            lambda n: ("</span " + (" " * 180)) * n + ">",
            False,
            id="close_tag_whitespace_unclosed_with_gt",
        ),
    ],
)
def test_project_content_gate_linear_scaling_ratio_on_large_html_inputs(
    label: str,
    n_small: int,
    n_large: int,
    factory: Any,
    expected: bool,
) -> None:
    """Round-14/22 Imp #3/#1: unclosed HTML comment, open/close tag, and angle scans scale strictly O(N)."""
    small_payload = factory(n_small)
    large_payload = factory(n_large)
    t_small_start = time.perf_counter()
    assert _has_abs_posix_path(small_payload) is expected
    dt_small = time.perf_counter() - t_small_start

    t_large_start = time.perf_counter()
    assert _has_abs_posix_path(large_payload) is expected
    dt_large = time.perf_counter() - t_large_start

    scale = n_large / n_small
    assert dt_large < 0.70, f"{label}: O(N) large payload took {dt_large:.3f}s"
    assert dt_large <= max(dt_small, 0.03) * (scale * 1.8), (
        f"{label}: superlinear scaling small={dt_small:.4f}s large={dt_large:.4f}s scale={scale:.1f}x"
    )


@pytest.mark.parametrize("gate", ("approve_merge", "apply_default_switch"))
@pytest.mark.parametrize(
    ("case_id", "ex_body"),
    [
        ("backtick_root", b"Cache `/build-cache` logs.\n"),
        ("backtick_dotted_numeric", b"Release `/2026.1` tag.\n"),
        ("bold_multi_trailing", b"Danger **/builds/cache/** here.\n"),
        ("italic_dotted_numeric", b"Danger */2026.1* here.\n"),
        ("strike_tilde", b"Strike ~~/~~cache/file.md~~ here.\n"),
        ("angle_multi_trailing", b"Danger </builds/cache/> here.\n"),
        ("tilde_seg_path", b"Cache /~~cache/file.md here.\n"),
        ("backtick_unicode", b"Sync `/donn\xc3\xa9es` cache.\n"),
        ("wrap_triple_star", b"Danger ***/builds/cache/*** here.\n"),
        ("wrap_triple_under", b"Danger ___/builds/cache/___ here.\n"),
        ("wrap_under_star", b"Danger _**/builds/cache/**_ here.\n"),
        ("wrap_nested_bold", b"Nested **/builds/cache/ (see **the runbook**) first** here.\n"),
        ("wrap_div_em", b"<div><em>/builds/cache/</em></div>\n"),
        ("wrap_heading", b"# **/builds/cache/**\n"),
        ("wrap_blockquote_same_depth", b"> **Read\n> /builds/cache/**\n"),
        ("wrap_blockquote_lazy", b"> **Read\n/builds/cache/**\n"),
        ("wrap_fence_info", b"```text /builds/cache/\nx\n```\n"),
        ("wrap_href_unquoted", b"<a href=/builds/cache/>docs</a>\n"),
        ("wrap_attr_quoted_gt", b'<a title=">" href=/builds/cache/>docs</a>\n'),
        ("wrap_bold_before_em", b"**/builds/cache/**<em>next</em>\n"),
        ("wrap_deep_bold", (("**a " * 200) + "/builds/cache/" + (" b**" * 200) + "\n").encode("ascii")),
        ("wrap_comment_md", b"<!--**/builds/cache/**-->\n"),
        ("wrap_attr_angle", b'<a title="</builds/cache/>">docs</a>\n'),
        ("wrap_unclosed_quote_tag", b'<a title="x <b title=">" href=/builds/cache/>docs</a>\n'),
        ("wrap_unquoted_gt", b"See href=/builds/cache/>docs\n"),
        ("wrap_fence_multiline", b"```\n**Read\n/builds/cache/**\n```\n"),
        ("wrap_list_fence_info", b"- ```text /builds/cache/\n  rel\n  ```\n"),
        ("wrap_list_fence_multiline", b"- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ```\n"),
        ("wrap_mixed_nested_inline", b"Check **a**<em><b>/builds/cache/</b></em>\n"),
        ("wrap_fence_literal_gt", b"```\n**Read\n> ```\n/builds/cache/**\n```\n"),
        ("wrap_nested_void_root", b"docs<em><br/>/2026</em>(note)\n"),
        ("wrap_nested_void_trailing", b"docs<em><br/>/builds/cache/</em>(note)\n"),
        ("wrap_close_block_root", b"docs<em><div>clean</div>/2026</em>(note)\n"),
        ("wrap_tab_setext_paragraph", b"**Read\n\t---\n/builds/cache/**\n"),
        ("wrap_tab_atx_paragraph", b"**Read\n \t# clean\n/builds/cache/**\n"),
        ("wrap_list_quote_4sp_fence", b"  - > ~~~\n    > **Read\n    > - item\n    > /builds/cache/**\n    > ~~~\n"),
        ("wrap_lazy_quote_setext", b"> **Read\n===\n/builds/cache/**\n"),
        ("wrap_lazy_list_setext", b"- **Read\n--\n/builds/cache/**\n"),
        ("wrap_empty_list_blank_fence", b"-\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n"),
        ("wrap_nested_empty_list_blank_fence", b"- -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n"),
        ("wrap_same_list_ord_interrupt", b"\n1. **Read\n   2. /builds/cache/**\n"),
        ("wrap_same_quote_empty_star_interrupt", b"\n> **Read\n> *\n> /builds/cache/**\n"),
        ("wrap_block_menu_tag", b"See docs<menu>/2026</menu> here.\n"),
        ("wrap_block_summary_nested_em", b"See docs<em><summary>/2026</summary></em> here.\n"),
        ("wrap_block_script_tag", b"See docs<script>/2026</script> here.\n"),
        ("wrap_unicode_ord_dot_list", "- **Read\n\u0662. /builds/cache/**\n".encode("utf-8")),
        ("wrap_unicode_ord_paren_quote", "> **Read\n\uff12) /builds/cache/**\n".encode("utf-8")),
        (
            "wrap_unicode_ord_indented_fence",
            "\u0662. item\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n".encode("utf-8"),
        ),
        ("wrap_type7_span_in_paragraph", b"See **Read\n<span>\n/builds/cache/**\n</span>\n"),
        ("wrap_malformed_close_slash", b"See </span/> here.\n"),
        ("wrap_malformed_close_attr", b"See </span x=1> here.\n"),
        ("wrap_unicode_line_sep_para", "See **Read\n\u2028\n/builds/cache/**\n".encode("utf-8")),
        ("wrap_unicode_long_s_script", "See **Read\n<\u017fcript>\n/builds/cache/**\n".encode("utf-8")),
    ],
)
def test_approve_merge_and_default_switch_block_numeric_and_backtick_paths(
    gate: Literal["approve_merge", "apply_default_switch"],
    case_id: str,
    ex_body: bytes,
) -> None:
    """Round-4/13 F4: approve_variant_merge & apply_default_switch isolate and reject every wrapper class."""
    if gate == "approve_merge":
        m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
        prop = m_store.propose_variant_merge(
            m_refs.operator_cli,
            proposal_id=f"merge-path-{case_id}",
            owner_id=m_refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=var_a.ref,
            variant_b_ref=var_b.ref,
            new_skill_id=f"skill-deploy-{case_id}",
            new_variant_id=f"var-{case_id}",
            merged_resources=(SkillResource("SKILL.md", b"# Deploy\nClean draft.\n"),),
        )
        bad_merged = (
            SkillResource("SKILL.md", b"# Deploy\nClean draft.\n"),
            SkillResource("examples.md", ex_body),
        )
        tampered_prop = replace(
            prop,
            merged_resources=bad_merged,
            closure_resource_digests=tuple(r.to_resource_digest() for r in sorted(bad_merged, key=lambda x: x.name)),
            merged_ref_digest=compute_skill_version_digest(prop.new_skill_id, bad_merged),
        )
        m_store.merge_proposals[prop.proposal_id] = tampered_prop
        m_sig, m_msg = _signed_merge(m_store, m_refs, tampered_prop)
        rp_m = {m_refs.repo_x: m_refs.principal_x, m_refs.repo_y: m_refs.principal_y}
        before_m = m_store.capture_state(repo_principals=rp_m)
        with pytest.raises(BrainError) as m_err:
            m_store.approve_variant_merge(
                m_refs.operator_cli, tampered_prop.proposal_id, m_msg, m_refs.signer.signer_id, m_sig, now=m_store.now
            )
        assert m_err.value.code is ErrorCode.INVALID_INPUT
        assert "project_content_rejected:examples.md:absolute_path" in m_err.value.message
        assert_promotion_state_unchanged(before_m, m_store.capture_state(repo_principals=rp_m))
        return

    d_store, d_refs, _da, _db = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    cand_res = (
        SkillResource("SKILL.md", b"# Candidate Path\nClean.\n"),
        SkillResource("examples.md", ex_body),
    )
    cand_sid = f"skill-def-{case_id}"
    cand_rec = SkillVersionRecord(
        ref=SkillRef(cand_sid, 1, 1, compute_skill_version_digest(cand_sid, cand_res)),
        owner_id=d_refs.owner_id,
        source_repo_id=d_refs.repo_y,
        group_id="grp-def",
        variant_id=f"var-{case_id}",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=cand_res,
        lineage=frozenset(),
    )
    d_store.add_skill(cand_rec, set_project_head=False, set_owner_head=True)
    p_cand1 = d_store.registered_principals["p-cand-1"]
    p_cand2 = d_store.registered_principals["p-cand-2"]
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-1", "grp-def", cand_rec.ref))
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-2", "grp-def", cand_rec.ref))
    d_store.seed_admitted_delivery_acks_batch(
        [
            (
                p_cand1 if idx % 2 == 0 else p_cand2,
                "repo-cand-1" if idx % 2 == 0 else "repo-cand-2",
                cand_rec,
                f"u-path-{case_id}-{idx}",
                f"task-path-{case_id}-{idx}",
                d_store.now,
                f"ack-path-{case_id}-{idx}",
            )
            for idx in range(DEFAULT_MIN_READ_ACKS)
        ]
    )
    ev = d_store.evaluate_default_switch(
        d_refs.owner_id, "grp-def", f"var-{case_id}", config=DefaultThresholdConfig()
    )
    assert ev.eligible is True and ev.proposal is not None
    d_sig, d_msg = _signed_default_switch(d_store, d_refs, ev.proposal)
    rp_d = {d_refs.repo_x: d_refs.principal_x, d_refs.repo_y: d_refs.principal_y}
    before_d = d_store.capture_state(repo_principals=rp_d)
    with pytest.raises(BrainError) as d_err:
        d_store.apply_default_switch(
            d_refs.operator_cli, ev.proposal, d_msg, d_refs.signer.signer_id, d_sig, now=d_store.now
        )
    assert d_err.value.code is ErrorCode.INVALID_INPUT
    assert "project_content_rejected:examples.md:absolute_path" in d_err.value.message
    assert_promotion_state_unchanged(before_d, d_store.capture_state(repo_principals=rp_d))


def test_project_content_gate_rejects_forbidden_resource_filenames() -> None:
    """Round-3 F5: project/machine identifiers in resource filenames are rejected across batch, merge, & default."""
    store, refs = build_repo_xy_batch_dataset()
    bad_name_res = (
        refs.beta_v1.resources[0],
        SkillResource("repo-x.md", b"# Clean body text\nNothing sensitive here.\n"),
    )
    bad_beta = replace(
        refs.beta_v1,
        ref=SkillRef("skill-beta", 1, 1, compute_skill_version_digest("skill-beta", bad_name_res)),
        resources=bad_name_res,
    )
    del store.skills[refs.beta_v1.ref]
    store.add_skill(bad_beta, set_project_head=True)
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, bad_beta))
    rp_b = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before_b = store.capture_state(repo_principals=rp_b)
    with pytest.raises(BrainError) as b_err:
        store.commit_batch_promotion(refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now)
    assert b_err.value.code is ErrorCode.INVALID_INPUT
    assert "project_content_rejected:repo-x.md:forbidden_identifier:repo-x" in b_err.value.message
    assert_promotion_state_unchanged(before_b, store.capture_state(repo_principals=rp_b))

    m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
    rp_m = {m_refs.repo_x: m_refs.principal_x, m_refs.repo_y: m_refs.principal_y}
    before_m = m_store.capture_state(repo_principals=rp_m)
    with pytest.raises(BrainError) as m_err:
        m_store.propose_variant_merge(
            m_refs.operator_cli,
            proposal_id="merge-fn-1",
            owner_id=m_refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=var_a.ref,
            variant_b_ref=var_b.ref,
            new_skill_id="skill-deploy-fn",
            new_variant_id="var-fn",
            merged_resources=(
                SkillResource("SKILL.md", b"# Deploy\nClean text.\n"),
                SkillResource("mac-x.md", b"# Clean filename test body\n"),
            ),
        )
    assert m_err.value.code is ErrorCode.INVALID_INPUT
    assert "project_content_rejected:mac-x.md:forbidden_identifier:mac-x" in m_err.value.message
    assert_promotion_state_unchanged(before_m, m_store.capture_state(repo_principals=rp_m))

    # Default switch also rejects forbidden identifier in resource filename at commit time
    d_store, d_refs, _da, _db = _setup_default_group_with_evidence(DEFAULT_MIN_READ_ACKS, DEFAULT_MIN_READ_ACKS)
    cand_fn_res = (
        SkillResource("SKILL.md", b"# Cand FN\nClean text.\n"),
        SkillResource("chk-late-fn.md", b"# Clean note body\n"),
    )
    cand_fn = SkillVersionRecord(
        ref=SkillRef("skill-fn-b", 1, 1, compute_skill_version_digest("skill-fn-b", cand_fn_res)),
        owner_id=d_refs.owner_id,
        source_repo_id=d_refs.repo_y,
        group_id="grp-def",
        variant_id="var-fn",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=cand_fn_res,
        lineage=frozenset(),
    )
    d_store.add_skill(cand_fn, set_project_head=False, set_owner_head=True)
    p_cand1 = d_store.registered_principals["p-cand-1"]
    p_cand2 = d_store.registered_principals["p-cand-2"]
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-1", "grp-def", cand_fn.ref))
    d_store.set_pin(SkillPinRecord(d_refs.owner_id, "repo-cand-2", "grp-def", cand_fn.ref))
    for k in range(DEFAULT_MIN_READ_ACKS):
        _record_delivery_usage(
            d_store,
            p_cand1 if k % 2 == 0 else p_cand2,
            "repo-cand-1" if k % 2 == 0 else "repo-cand-2",
            cand_fn,
            event_id=f"u-fn-{k}",
            task_id=f"task-fn-{k}",
            observed_at=d_store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-fn-{k}",
            read_ack_id=f"ack-fn-{k}",
        )
    ev_fn = d_store.evaluate_default_switch(d_refs.owner_id, "grp-def", "var-fn", config=DefaultThresholdConfig())
    assert ev_fn.eligible is True and ev_fn.proposal is not None
    d_sig, d_msg = _signed_default_switch(d_store, d_refs, ev_fn.proposal)
    d_store.register_repo(RepoPolicy("repo-late-fn", d_refs.owner_id), checkout_ids=("chk-late-fn",))
    rp_d = {d_refs.repo_x: d_refs.principal_x, d_refs.repo_y: d_refs.principal_y}
    before_d = d_store.capture_state(repo_principals=rp_d)
    with pytest.raises(BrainError) as d_err:
        d_store.apply_default_switch(
            d_refs.operator_cli, ev_fn.proposal, d_msg, d_refs.signer.signer_id, d_sig, now=d_store.now
        )
    assert d_err.value.code is ErrorCode.INVALID_INPUT
    assert "project_content_rejected:chk-late-fn.md:forbidden_identifier:chk-late-fn" in d_err.value.message
    assert_promotion_state_unchanged(before_d, d_store.capture_state(repo_principals=rp_d))


def test_default_switch_rejects_accompanying_resource_forbidden_identifier() -> None:
    """§8.7 (F6): apply_default_switch also blocks newly forbidden identifiers in accompanying resources."""
    store, refs = build_repo_xy_batch_dataset()
    res_a = (SkillResource("SKILL.md", b"# Default A\nClean workflow.\n"),)
    res_b = (
        SkillResource("SKILL.md", b"# Candidate B\nClean workflow.\n"),
        SkillResource("examples.md", b"Verified on host mac-late-1.\n"),
    )
    var_a = SkillVersionRecord(
        ref=SkillRef("skill-pcdef-a", 1, 1, compute_skill_version_digest("skill-pcdef-a", res_a)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_x,
        group_id="grp-pcdef",
        variant_id="var-a",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_a,
        lineage=frozenset(),
    )
    var_b = SkillVersionRecord(
        ref=SkillRef("skill-pcdef-b", 1, 1, compute_skill_version_digest("skill-pcdef-b", res_b)),
        owner_id=refs.owner_id,
        source_repo_id=refs.repo_y,
        group_id="grp-pcdef",
        variant_id="var-b",
        scope=SkillScope.OWNER,
        status=SkillStatus.ACTIVE,
        resources=res_b,
        lineage=frozenset(),
    )
    store.add_skill(var_a, set_project_head=False, set_owner_head=True)
    store.add_skill(var_b, set_project_head=False, set_owner_head=True)
    store.set_owner_default(refs.owner_id, "grp-pcdef", "var-a")
    p_pc1 = Principal("p-pc-1", refs.owner_id, "codex", "mac-pc-1")
    p_pc2 = Principal("p-pc-2", refs.owner_id, "codex", "mac-pc-2")
    store.register_repo(RepoPolicy("repo-pc-1", refs.owner_id), principals=(p_pc1,))
    store.register_repo(RepoPolicy("repo-pc-2", refs.owner_id), principals=(p_pc2,))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-pc-1", "grp-pcdef", var_b.ref))
    store.set_pin(SkillPinRecord(refs.owner_id, "repo-pc-2", "grp-pcdef", var_b.ref))
    for idx in range(DEFAULT_MIN_READ_ACKS):
        _record_delivery_usage(
            store,
            p_pc1 if idx % 2 == 0 else p_pc2,
            "repo-pc-1" if idx % 2 == 0 else "repo-pc-2",
            var_b,
            event_id=f"u-pcdef-{idx}",
            task_id=f"task-pcdef-{idx}",
            observed_at=store.now,
            has_read_ack=True,
            task_succeeded=True,
            served_receipt_id=f"sr-pcdef-{idx}",
            read_ack_id=f"ack-pcdef-{idx}",
        )
    ev = store.evaluate_default_switch(refs.owner_id, "grp-pcdef", "var-b", config=DefaultThresholdConfig())
    assert ev.eligible is True and ev.proposal is not None
    sig, msg = _signed_default_switch(store, refs, ev.proposal)
    # New owner machine registers after proposal -> apply_default_switch rejects accompanying resource live
    store.register_repo(
        RepoPolicy("repo-late", refs.owner_id),
        principals=(Principal("p-late", refs.owner_id, "codex", "mac-late-1"),),
    )
    rp = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before = store.capture_state(repo_principals=rp)
    with pytest.raises(BrainError) as def_err:
        store.apply_default_switch(refs.operator_cli, ev.proposal, msg, refs.signer.signer_id, sig, now=store.now)
    assert def_err.value.code is ErrorCode.INVALID_INPUT
    assert "project_content_rejected:examples.md:forbidden_identifier:mac-late-1" in def_err.value.message
    assert_promotion_state_unchanged(before, store.capture_state(repo_principals=rp))
