# Tests that depended on the umask an earlier test left behind

CI run 52087642899 (PR 52), attempt 2: `test_r9_p1_v3_boundary_upgrade...` failed on Ubuntu 3.11 and 3.14 in part 0/2,
always with `insecure_permissions`. The test and the code it covers did not change in the PR.

**Cause.** Preparing a data root for a store sets the process umask to 077 (`storage/layout.py`), on purpose and for good. The test makes
an outbox folder with a plain `mkdir` and passed only when an earlier test in the same process had prepared one.
The new test files of the PR changed how files are spread over the shards, so nothing did that before it.
Run alone it fails every time (24 of 24). The product code is right to refuse that folder.

**Invariant.** A test's result does not depend on which tests ran before it in the same process.

**Sibling sweep.** Whole Linux suite with the umask set back to 022 before each test: 8 tests relied on the leak
(outbox r8 1, r9 1, r10 3, mirror history 1, i4 r7 1, native receipt 1). All 8 now ask for `private_umask`.
`tests/conftest.py` starts every test at 022, so the next one of this kind fails at once, wherever it runs.
Windows is not affected (permissions come from the DACL; the fixture does nothing there).
Other state that leaks between tests was not swept.

**Lenses.** 10 fixed here (the oracle passed by luck). 4 holds (every test goes through the autouse fixture).
1, 2, 3, 5, 6, 7, 8, 9: not applicable, no product code changed. 11 holds (no document describes the umask of tests).

Round: `test isolation / evidence and oracles`: round 1 (area total: 1).

Codex review of 23d18bdd: approved, no findings; one sentence above was too broad and is corrected.
