# retry-safe-sqlite-migration-check

> Fixture kỹ thuật đã lọc dùng cho thí nghiệm nội dung **O11b** (tổng hợp sạch cho `repo-x` giả lập; không chứa dữ liệu thật, secret hay đường dẫn máy chủ).

## When to use

Use this skill when adding or reviewing an offline SQLite schema migration step and verifying idempotent re-runs, version fence checks, and rollback safety without mutating live production state before staging succeeds.

## Procedure

1. Confirm the target migration version is strictly greater than the previously released migration and leaves earlier migration steps byte-identical.
2. Execute the migration on an isolated staged copy of the database first rather than mutating the live database file in place.
3. Verify schema version metadata, reader fence version, and companion WAL/journal cleanup on the staged copy before publishing.
4. Re-run the migration command a second time against the migrated copy and confirm it exits cleanly as a deterministic no-op without modifying rows or epochs.
5. Verify that an older reader binary or version-check probe refuses the migrated store with an unsupported-version error before attempting any write.

## Pitfalls

- Never edit an already shipped migration in place; always append a new migration version.
- Never assume an empty table check is enough; verify foreign keys, constraints, and preserved epoch metadata after staging.
- Do not mask partial companion files left behind by interrupted journal modes; fail closed if unexpected WAL/journal files remain in staging.

## Verification

- Run the isolated migration test suite on a fresh copy and on a pre-seeded earlier-version fixture.
- Confirm the second invocation reports zero pending migrations (`skipped`) and leaves database digests and row counts unchanged.
- Confirm version-fence refusal test passes against an older-reader version check before any write occurs.
