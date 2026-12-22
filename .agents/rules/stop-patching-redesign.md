---
trigger: always_on
---

# Question the design before adding another guard

Why this exists: cleanup of two small O9 config files went through about 82 review/fix rounds and grew to thousands of
lines. It was then deleted and replaced by write-once files. See
`docs/superpowers/specs/2026-12-19-o9-config-content-addressed-design.md`.

## Before writing a protection or cleanup mechanism

1. **Name the adversary.** Write down who or what the code defends against, and what they can already do without it. If
   they already have the same access (for example a process of the same user inside the private data root), do not
   build the defence. Record it as out of scope and ask the owner to confirm. Never drop an existing security
   requirement on your own.
2. **Try to remove the problem first.** Compare at least one design that needs no such mechanism: write once and reuse,
   never delete per run, one simple sweep. Choose the design with the fewest states that can fail.

## While fixing review findings

3. **Count rounds.** Keep a line in the fix note: `<area> / <lens>: round N (area total: M)`. Renaming the finding,
   switching the lens label, changing the task or branch, or receiving a follow-up finding introduced by the previous
   fix in the same area does not reset `N` or `M`.
4. **Hard stop at round 3.** Trigger when a third round finds the same class of defect in the same area (`N >= 3`)
   **or** when three rounds hit the same area even under different lenses (`M >= 3`). Stop. Do not write another fix,
   even if it looks small. In a `/swarm` or multi-agent session, both the worker and the coordinator track these
   counts; hitting the hard stop requires halting further fix dispatch and escalating directly to the owner instead of
   spawning another fix cycle. Give the owner these options and wait for the decision:
   - a simpler design;
   - removing the feature;
   - accepting the risk, stated plainly.
5. **Treat new state as a warning.** If a fix adds a marker, guard file, registry, retry state or flag, first explain in
   the fix note why the existing mechanism cannot cover the case. If this is the second such addition in the area,
   treat it as the hard stop in rule 4.
6. **Fix the invariant, not the example.** Check every sibling path. Also list which existing protections the change
   weakens or bypasses, and keep a test for each.
7. **Keep outcomes separate.** Never merge "transient error", "foreign object", "absent" and "done" into one result.
   Delete only with positive evidence that the object is ours. If the check is inconclusive, keep the object.

## Tests

8. **Test the invariant through public behaviour.** Do not add only a copy of the reported case. Tests tied to internal
   markers or call order make a bad design harder to remove.
9. **Test count is not evidence that the design is right.** Growing code and tests for a small feature are a reason to
   apply rule 4.

"Fix until there are no findings" does not override rule 4. Stopping to ask is the correct result there.
