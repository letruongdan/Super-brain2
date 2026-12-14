"""SP4-4 Skill Promotion: project content gate identifier/path matrix (scoped ``runtime``)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest

from superbrain.core.errors import BrainError, ErrorCode
from tests.support.sp4_promotion_fixtures import (
    DatasetRefs,
    PromotionStateSnapshot,
    RuntimePromotionStore,
    SkillRef,
    SkillResource,
    SkillVersionRecord,
    assert_promotion_state_unchanged,
    build_repo_xy_batch_dataset,
    compute_skill_version_digest,
)
from tests.support.sp4_promotion_helpers import (
    _setup_deploy_merge_fixture,
    _signed_batch,
)


@pytest.fixture(scope="module")
def _deploy_merge_negative_fixture() -> Iterator[
    tuple[
        RuntimePromotionStore,
        DatasetRefs,
        SkillVersionRecord,
        SkillVersionRecord,
        PromotionStateSnapshot,
    ]
]:
    m_store, m_refs, var_a, var_b = _setup_deploy_merge_fixture()
    try:
        m_store.retain_across_tests()
        rp_m = {m_refs.repo_x: m_refs.principal_x, m_refs.repo_y: m_refs.principal_y}
        before_m = m_store.capture_state(repo_principals=rp_m)
        yield m_store, m_refs, var_a, var_b, before_m
    finally:
        m_store.close()


@pytest.mark.parametrize(
    ("snippet", "expected_marker"),
    [
        (b"Do not run on mac-x.\n", "forbidden_identifier:mac-x"),
        (b"Principal p-x-claude created this.\n", "forbidden_identifier:p-x-claude"),
        (b"Store __LIVE_STORE_ID__ holds state.\n", "forbidden_identifier:__LIVE_STORE_ID__"),
        (b"Checkout chk-x-1 path.\n", "forbidden_identifier:chk-x-1"),
        (b"Cache dir /build-cache first.\n", "absolute_path"),
        (b"Cache `/build-cache` dir.\n", "absolute_path"),
        (b"Archive /2026 logs.\n", "absolute_path"),
        (b"Archive `/2026` logs.\n", "absolute_path"),
        (b"Release /2026.1 tag.\n", "absolute_path"),
        (b"Release `/2026.1` tag.\n", "absolute_path"),
        (b"Sync /donn\xc3\xa9es cache.\n", "absolute_path"),
        (b"Sync `/donn\xc3\xa9es` cache.\n", "absolute_path"),
        (b"Read /team/donn\xc3\xa9es/file.md.\n", "absolute_path"),
        (b"Sync /team/donn\xc3\xa9es/ dir.\n", "absolute_path"),
        (b"Sync `/team/donn\xc3\xa9es/` dir.\n", "absolute_path"),
        (b"Cache /builds/cache/ tmp.\n", "absolute_path"),
        (b"Cache `/builds/cache/` tmp.\n", "absolute_path"),
        (b"Open /d\xe1\xbb\xb1-\xc3\xa1n/notes.\n", "absolute_path"),
        (b"Key at /root/.ssh/id_ed25519.\n", "absolute_path"),
        (b"Dump /data/cache/items.json.\n", "absolute_path"),
        (b"Repo at /workspace/repo/main.py.\n", "absolute_path"),
        (b"Config /app/settings.yaml.\n", "absolute_path"),
        (b"Danger **/build-cache** here.\n", "absolute_path"),
        (b"Danger **/builds/cache/** here.\n", "absolute_path"),
        (b"Danger */2026.1* here.\n", "absolute_path"),
        (b"Danger */builds/cache/* here.\n", "absolute_path"),
        (b"Danger ~~/donn\xc3\xa9es~~ here.\n", "absolute_path"),
        (b"Danger ~~/builds/cache/~~ here.\n", "absolute_path"),
        (b"Danger </build-cache> here.\n", "absolute_path"),
        (b"Danger </builds/cache/> here.\n", "absolute_path"),
        (b"Cache /~~cache/file.md here.\n", "absolute_path"),
        (b"Strike ~~/~~cache/file.md~~ here.\n", "absolute_path"),
        (b"Tag <em>/builds/cache/</em> here.\n", "absolute_path"),
        (b"Strong **label: /build-cache** here.\n", "absolute_path"),
        (b"Danger ***/builds/cache/*** here.\n", "absolute_path"),
        (b"Danger ___/builds/cache/___ here.\n", "absolute_path"),
        (b"Danger _**/builds/cache/**_ here.\n", "absolute_path"),
        (b"Danger **_/builds/cache/_** here.\n", "absolute_path"),
        (b"Danger __/builds/cache/__ here.\n", "absolute_path"),
        (b"Nested **/builds/cache/ (see **the runbook**) first** here.\n", "absolute_path"),
        (b"Nested */builds/cache/ (see *the runbook*) first* here.\n", "absolute_path"),
        (b"Nested _**/builds/cache/ (see **the runbook**) first**_ here.\n", "absolute_path"),
        (b"# **/builds/cache/**\n", "absolute_path"),
        (b"- **/builds/cache/**\n", "absolute_path"),
        (b"- item\n  **/builds/cache/**\n", "absolute_path"),
        (b"**see\n/builds/cache/**\n", "absolute_path"),
        (b"<div><em>/builds/cache/</em></div>\n", "absolute_path"),
        (b"<div><span><em>**/builds/cache/**</em></span></div>\n", "absolute_path"),
        (b"<div><span><em><b>/builds/cache/</b></em></span></div>\n", "absolute_path"),
        (b"> **Read\n> /builds/cache/**\n", "absolute_path"),
        (b"> > **Read\n> > /builds/cache/**\n", "absolute_path"),
        (b"> **Read\n/builds/cache/**\n", "absolute_path"),
        (b"> > **Read\n> /builds/cache/**\n", "absolute_path"),
        (b"> > **Read\n/builds/cache/**\n", "absolute_path"),
        (b"```text /builds/cache/\nx\n```\n", "absolute_path"),
        (b"~~~bash /builds/cache/\nx\n~~~\n", "absolute_path"),
        (b"```text **/builds/cache/**\nx\n```\n", "absolute_path"),
        (b"See **/builds/cache/**\n===\nnext\n", "absolute_path"),
        (b"See **/builds/cache/**\n---\nnext\n", "absolute_path"),
        (b"- a\n    - **/builds/cache/**\n", "absolute_path"),
        (b"<a href=/builds/cache/>docs</a>\n", "absolute_path"),
        (b'<a href="/builds/cache/">docs</a>\n', "absolute_path"),
        (b"<a href='/build-cache'>docs</a>\n", "absolute_path"),
        (b'<a title=">" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b"<a title='>' href='/build-cache'>docs</a>\n", "absolute_path"),
        (b'<a title="<" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b"Check **a**<b>/builds/cache/</b>\n", "absolute_path"),
        (b"<em>a</em><b>/builds/cache/</b>\n", "absolute_path"),
        (b"**/builds/cache/**<em>next</em>\n", "absolute_path"),
        (b"<em>**/builds/cache/**</em>next\n", "absolute_path"),
        (b"<em>docs</em>**/builds/cache/**\n", "absolute_path"),
        (b"<em>/builds/cache/</em>(note)\n", "absolute_path"),
        (b"<!--/builds/cache/-->\n", "absolute_path"),
        (b"<!-- /builds/cache/ -->\n", "absolute_path"),
        (b"<a><b><c><d><e><f><g>text</g></f></e></d></c></b></a>\n", "absolute_path"),
        (
            (("**a " * 300) + "/builds/cache/" + (" b**" * 300) + "\n").encode("ascii"),
            "absolute_path",
        ),
        (b"<!--**/builds/cache/**-->\n", "absolute_path"),
        (b"<!--<em>/builds/cache/</em>-->\n", "absolute_path"),
        (b"<!--</builds/cache/>-->\n", "absolute_path"),
        (b"<!--_/builds/cache/_-->\n", "absolute_path"),
        (b"<!--~~/builds/cache/~~-->\n", "absolute_path"),
        (b"<!--<em>**/builds/cache/**</em>-->\n", "absolute_path"),
        (b"<!--**/etc/**-->\n", "absolute_path"),
        (b"<!--\n> **Read\n/builds/cache/**\n-->\n", "absolute_path"),
        (b'<a title="</builds/cache/>">docs</a>\n', "absolute_path"),
        (b'<a title="</etc>">docs</a>\n', "absolute_path"),
        (b'<a title="**/builds/cache/**">docs</a>\n', "absolute_path"),
        (b'<a title="<em>**/builds/cache/**</em>">docs</a>\n', "absolute_path"),
        (b'<a title="x <b title=">" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b'<a title="x> <b title=">" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b"<a title='x <b title='>' href=/builds/cache/>docs</a>\n", "absolute_path"),
        (b'<a title="x <b title = ">" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b'<a title="x <b alt="clean" title=">" href=/builds/cache/>docs</a>\n', "absolute_path"),
        (b'<a title="x <b title=">" href=/etc>docs</a>\n', "absolute_path"),
        (b"<input value=/etc/>docs\n", "absolute_path"),
        (b"See href=/builds/cache/>docs\n", "absolute_path"),
        (b"See href=/etc>docs\n", "absolute_path"),
        (b"See =/etc> here.\n", "absolute_path"),
        (b"```\n**Read\n/builds/cache/**\n```\n", "absolute_path"),
        (b"~~~\n**Read\n/builds/cache/**\n~~~\n", "absolute_path"),
        (b"```\n**Read\n# h1\n---\n- item\n/builds/cache/**\n```\n", "absolute_path"),
        (b"- ```text /builds/cache/\n  rel\n  ```\n", "absolute_path"),
        (b"1. ~~~bash /builds/cache/\n   rel\n   ~~~\n", "absolute_path"),
        (b"- ```\n  **Read\n  - bullet\n  /builds/cache/**\n  ```\n", "absolute_path"),
        (b"1. ~~~\n   **Read\n   ---\n   /builds/cache/**\n   ~~~\n", "absolute_path"),
        (b"> - ```\n>   **Read\n>   # heading\n>   /builds/cache/**\n>   ```\n", "absolute_path"),
        (b"  - > ~~~\n    > **Read\n    > - item\n    > /builds/cache/**\n    > ~~~\n", "absolute_path"),
        (b'<a title="x <b title=">" href="**/builds/cache/**">docs</a>\n', "absolute_path"),
        (b'<a title="x <b title=">" href="</builds/cache/>">docs</a>\n', "absolute_path"),
        (b'<a title="x <b title=">" href="<!--**/builds/cache/**-->">docs</a>\n', "absolute_path"),
        (b"Check **a**<em><b>/builds/cache/</b></em>\n", "absolute_path"),
        (b"<em>a</em><em><b>/builds/cache/</b></em>\n", "absolute_path"),
        (b"docs<br><b>/builds/cache/</b>\n", "absolute_path"),
        (b"docs<div><b>/builds/cache/</b></div>\n", "absolute_path"),
        (b"docs<em><br>/builds/cache/</em>\n", "absolute_path"),
        (b"docs<em> <b>/builds/cache/</b></em>\n", "absolute_path"),
        (b"docs<span/><b>/builds/cache/</b>\n", "absolute_path"),
        (b"```\n**Read\n> ```\n/builds/cache/**\n```\n", "absolute_path"),
        (b"~~~\n**Read\n> ~~~\n/builds/cache/**\n~~~\n", "absolute_path"),
        (b"> ```\n> **Read\n> > ```\n> /builds/cache/**\n> ```\n", "absolute_path"),
        (b"docs<em><br/>/2026</em>(note)\n", "absolute_path"),
        (b"docs<em><br/>/builds/cache/</em>(note)\n", "absolute_path"),
        (b"docs<em><hr>/builds/cache/</em>(note)\n", "absolute_path"),
        (b"docs<em><div/>/2026</em>(note)\n", "absolute_path"),
        (b"docs<em><div>/2026</em>(note)\n", "absolute_path"),
        (b"docs<em><span/>/2026</em>(note)\n", "absolute_path"),
        (b"docs<em><div>clean</div>/2026</em>(note)\n", "absolute_path"),
        (b"docs<em><!--note-->/2026</em>(note)\n", "absolute_path"),
        (b"\n**Read\n\t---\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n\t===\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n \t---\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n  \t---\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n   \t***\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n \t# clean\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n  \t# clean\n/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n\t```\n/builds/cache/**\n", "absolute_path"),
        (b"\n\t**Read\n\t/builds/cache/**\n", "absolute_path"),
        (b"> **Read\n> \t\t---\n> /builds/cache/**\n", "absolute_path"),
        (b"- **Read\n  \t\t---\n  /builds/cache/**\n", "absolute_path"),
        (b"- > **Read\n  > \t\t---\n  > /builds/cache/**\n", "absolute_path"),
        (b"- item\n  \t**Read\n  \t/builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n2. /builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n*   \n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n===\n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n=\n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n--\n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n   ===\n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n --\n/builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n--   \n/builds/cache/**\n", "absolute_path"),
        (b"- **Read\n===\n/builds/cache/**\n", "absolute_path"),
        (b"- **Read\n--\n/builds/cache/**\n", "absolute_path"),
        (b"\n> - **Read\n> ===\n> /builds/cache/**\n", "absolute_path"),
        (b"\n> > **Read\n> --\n> /builds/cache/**\n", "absolute_path"),
        (b"\n-\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n", "absolute_path"),
        (b"\n-\n\n    **Read\n    ===\n    /builds/cache/**\n", "absolute_path"),
        (b"\n-\n\n    **Read\n    # clean\n    /builds/cache/**\n", "absolute_path"),
        (b"\n1.\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n", "absolute_path"),
        (b"\n> -\n> \n>     ```\n>     **Read\n>     ```\n>     /builds/cache/**\n", "absolute_path"),
        (b"\n-\n    \n    ```\n    **Read\n    ```\n    /builds/cache/**\n", "absolute_path"),
        (b"\n- -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n", "absolute_path"),
        (b"\n- item\n\n  -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n", "absolute_path"),
        (b"\n- \n  -\n\n      ```\n      **Read\n      ```\n      /builds/cache/**\n", "absolute_path"),
        (b"\n> **Read\n> 2. /builds/cache/**\n", "absolute_path"),
        (b"\n- **Read\n  2. /builds/cache/**\n", "absolute_path"),
        (b"\n1. **Read\n   2. /builds/cache/**\n", "absolute_path"),
        (b"\n**Read\n*\n/builds/cache/**\n", "absolute_path"),
        (b"\n- **Read\n  *\n  /builds/cache/**\n", "absolute_path"),
        (b"See docs<menu>/2026</menu> here.\n", "absolute_path"),
        (b"See docs<menu>/builds/cache/</menu> here.\n", "absolute_path"),
        (b"See docs<em><menu>/2026</menu></em> here.\n", "absolute_path"),
        (b"See docs<em><menu>clean</menu>/2026</em> here.\n", "absolute_path"),
        (b"See docs<summary>/2026</summary> here.\n", "absolute_path"),
        (b"See docs<caption>/2026</caption> here.\n", "absolute_path"),
        (b"See docs<script>/2026</script> here.\n", "absolute_path"),
        (b"See docs<style>/2026</style> here.\n", "absolute_path"),
        (b"See docs<textarea>/2026</textarea> here.\n", "absolute_path"),
        (b"See docs<iframe>/2026</iframe> here.\n", "absolute_path"),
        (b"See docs<title>/2026</title> here.\n", "absolute_path"),
        (b"See docs<option>/2026</option> here.\n", "absolute_path"),
        (b"See docs<optgroup>/2026</optgroup> here.\n", "absolute_path"),
        (b"See docs<legend>/2026</legend> here.\n", "absolute_path"),
        (b"See docs<head>/2026</head> here.\n", "absolute_path"),
        (b"See docs<body>/2026</body> here.\n", "absolute_path"),
        (b"See docs<html>/2026</html> here.\n", "absolute_path"),
        (b"See docs<colgroup>/2026</colgroup> here.\n", "absolute_path"),
        (b"See docs<search>/2026</search> here.\n", "absolute_path"),
        (b"See docs<dir>/2026</dir> here.\n", "absolute_path"),
        (b"See docs<center>/2026</center> here.\n", "absolute_path"),
        (b"See docs<frameset>/2026</frameset> here.\n", "absolute_path"),
        (b"See docs<noframes>/2026</noframes> here.\n", "absolute_path"),
        (b"See docs<menuitem>/2026</menuitem> here.\n", "absolute_path"),
        (b"See docs<basefont>/2026</basefont> here.\n", "absolute_path"),
        (b"See docs<frame>/2026</frame> here.\n", "absolute_path"),
        (b"See docs<menu/>/2026 here.\n", "absolute_path"),
        (b"See docs<em><summary>clean</summary>/2026</em> here.\n", "absolute_path"),
        ("- **Read\n\u0662. /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("- **Read\n\u0662) /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("- **Read\n\uff12. /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("- **Read\n1\u0662. /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("> **Read\n\u0662. /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("\n**Read\n\u0662. /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("\n\u0662. item\n\n    ```\n    **Read\n    ```\n    /builds/cache/**\n".encode("utf-8"), "absolute_path"),
        (b"\nSee **Read\n<span>\n/builds/cache/**\n</span>\n", "absolute_path"),
        (b"\nSee **Read\n</script>\n/builds/cache/**\n", "absolute_path"),
        (b"\nSee **Read\n<br>\n/builds/cache/**\n", "absolute_path"),
        (b"\nSee **Read\n<hgroup>\n/builds/cache/**\n</hgroup>\n", "absolute_path"),
        (b"\nSee **Read\n<!doctype html>\n/builds/cache/**\n", "absolute_path"),
        (b"\nSee **Read\n\t<div>\n/builds/cache/**\n", "absolute_path"),
        (b"\nSee **/file.md\n<script>\n> **Read\n/builds/cache/**\n</script>\n", "absolute_path"),
        (b"\nSee **/file.md\n<div>\n**/builds/cache/**\n</div>\n", "absolute_path"),
        (b"\n> <!--\n> > **Read\n> /builds/cache/**\n> -->\n", "absolute_path"),
        (b"\n<script>\n**Read\n\n/2026**\n</script>\n", "absolute_path"),
        (b"See </span/> here.\n", "absolute_path"),
        (b"See </DIV/> here.\n", "absolute_path"),
        (b"See </script /> here.\n", "absolute_path"),
        (b"See </span x=1> here.\n", "absolute_path"),
        ("See </span\u00a0> here.\n".encode("utf-8"), "absolute_path"),
        (b"See <span>a</span/> here.\n", "absolute_path"),
        (b"See <span>a</span x=1> here.\n", "absolute_path"),
        (b"See </span>/builds/cache/ here.\n", "absolute_path"),
        (b"See </span >/2026 here.\n", "absolute_path"),
        ("\nSee **Read\n\u2028\n/builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("\nSee **Read\n\u2029\n/builds/cache/**\n".encode("utf-8"), "absolute_path"),
        (b"\nSee **Read\n\x0b\n/builds/cache/**\n", "absolute_path"),
        (b"\nSee **Read\n\x0c\n/builds/cache/**\n", "absolute_path"),
        ("\nSee **Read\n\x85\n/builds/cache/**\n".encode(), "absolute_path"),
        ("\n<div>\n\u2028\nSee **Read\n\u2028\n/builds/cache/**\n</div>\n".encode("utf-8"), "absolute_path"),
        ("\nSee **Read\n<\u017fcript>\n/builds/cache/**\n".encode("utf-8"), "absolute_path"),
        ("\nSee **Read\n<\u017fection>\n/builds/cache/**\n".encode("utf-8"), "absolute_path"),
    ],
)
def test_project_content_gate_covers_all_identifiers_paths_and_accompanying_resources(
    snippet: bytes,
    expected_marker: str,
    _deploy_merge_negative_fixture: tuple[
        RuntimePromotionStore,
        DatasetRefs,
        SkillVersionRecord,
        SkillVersionRecord,
        PromotionStateSnapshot,
    ],
) -> None:
    """§8.7 (F4-F6/F8): forbidden IDs, numeric/backtick POSIX paths fail in batch and merge."""
    store, refs = build_repo_xy_batch_dataset()
    b_snip = snippet.replace(b"__LIVE_STORE_ID__", refs.store_id.encode("utf-8"))
    b_mark = expected_marker.replace("__LIVE_STORE_ID__", refs.store_id)
    bad_res = (
        refs.beta_v1.resources[0],
        SkillResource("checklist.md", refs.beta_v1.resources[1].content + b_snip),
        refs.beta_v1.resources[2],
    )
    bad_beta = replace(
        refs.beta_v1,
        ref=SkillRef("skill-beta", 1, 1, compute_skill_version_digest("skill-beta", bad_res)),
        resources=bad_res,
    )
    del store.skills[refs.beta_v1.ref]
    store.add_skill(bad_beta, set_project_head=True)
    manifest, sig, msg = _signed_batch(store, refs, (refs.alpha_v2, bad_beta))
    rp_b = {refs.repo_x: refs.principal_x, refs.repo_y: refs.principal_y}
    before_b = store.capture_state(repo_principals=rp_b)
    with pytest.raises(BrainError) as batch_err:
        store.commit_batch_promotion(refs.operator_cli, manifest, msg, refs.signer.signer_id, sig, now=store.now)
    assert batch_err.value.code is ErrorCode.INVALID_INPUT
    assert f"project_content_rejected:checklist.md:{b_mark}" in batch_err.value.message
    assert_promotion_state_unchanged(before_b, store.capture_state(repo_principals=rp_b))

    # Variant merge proposal also rejects the exact same forbidden snippet inside accompanying examples.md
    m_store, m_refs, var_a, var_b, before_m = _deploy_merge_negative_fixture
    m_snip = snippet.replace(b"__LIVE_STORE_ID__", m_refs.store_id.encode("utf-8"))
    m_mark = expected_marker.replace("__LIVE_STORE_ID__", m_refs.store_id)
    rp_m = {m_refs.repo_x: m_refs.principal_x, m_refs.repo_y: m_refs.principal_y}
    with pytest.raises(BrainError) as merge_err:
        m_store.propose_variant_merge(
            m_refs.operator_cli,
            proposal_id="merge-pc-1",
            owner_id=m_refs.owner_id,
            group_id="grp-deploy",
            variant_a_ref=var_a.ref,
            variant_b_ref=var_b.ref,
            new_skill_id="skill-deploy-pc",
            new_variant_id="var-pc",
            merged_resources=(
                SkillResource("SKILL.md", b"# Deploy\nClean heading.\n"),
                SkillResource("examples.md", m_snip),
            ),
        )
    assert merge_err.value.code is ErrorCode.INVALID_INPUT
    assert f"project_content_rejected:examples.md:{m_mark}" in merge_err.value.message
    assert_promotion_state_unchanged(before_m, m_store.capture_state(repo_principals=rp_m))
