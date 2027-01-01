# A request that arrives while the daemon stops (C10)

Area `daemon shutdown queue`. Found by forcing the race suspected in C10.

**Adversary:** none. Two threads of our own daemon, in an order that a busy machine can produce.

**Invariant.** Every request that was accepted is answered exactly once, or its connection is closed, within the shared
stop deadline.

**Cause.** `OwnerLoop.stop` set `_stopping` first and closed the queue later, in `begin_stop()`. The owner thread ends
when it sees `_stopping` and an empty queue, so it could be gone before the queue refused new work. A request that was
authenticated before the stop then entered a queue nobody reads, and `stop` still reported `STOPPED`.

**Fix.** No new lock, flag or queue.

- `mark_stopping()` closes the queue, and `stop` calls it before it sets `_stopping`.
- `_owner_main` cleans up after any `BaseException`, so requests still in the queue are answered when the thread is ended.
- An owner task that ends the thread answers its own caller first (`_owner_loop_queue.py`).

**Sibling sweep.**

| Path | Result |
|---|---|
| Other ways into the request queue | none: `submit` goes through `submit_reply` |
| Operator calls, capture batches, worker commands | adding work and checking `_stopping` share one lock; what is left is answered when the owner ends. The task that was running is fixed here |
| A stop that overruns | closes the queue and answers what is not committed; a commit that hangs leaves its connection to be closed at the deadline |
| Restore | read only: it rebinds the stores on the same queue and does not open a closed one |
| A start that fails | read only: its own handler, unchanged |
| A request held between its reservation and the queue | answered as soon as its thread runs again; its connection is closed at the deadline (F209) |
| Two requests that expire together, and the first one's callback blocks | the second waits for the callback; its connection is closed at the deadline (F209, older than this change) |
| An operator call that is running when the stop begins | answered once, but it can be with `daemon_unavailable` although the call commits afterwards (F208, older than this change) |

**Lens.**

| Lens | Result |
|---|---|
| 1 Crash between two steps | not applicable: nothing new is written |
| 2 Restore | holds: see the sweep |
| 3 Old binaries and data | not applicable: no stored or sent format changes |
| 4 Every path | fixed here: queued requests and the running owner task |
| 5 Concurrency | fixed here: the queue closes before the owner may end. `mark_stopping()` takes the queue lock inside the lifecycle lock; no path takes them the other way round, and the wake-up only sets an event |
| 6 Authority | not applicable: who may call what is unchanged |
| 7 Unknown outcomes | fixed here: an ended thread reports `CLOSE_FAILED` and its callers get an error; F208 stays open |
| 8 What leaves the machine | holds: the log names an error code only |
| 9 The world outside | holds: closing connections at the deadline is unchanged |
| 10 Evidence | fixed here after review: each of the three changes has a test that fails without it |
| 11 Documents | fixed here: rows C10, C12, F208 and F209 |

## Independent review, round 1

By another tool than the one that wrote the fix, read only. It rejected the change with four findings and reproduced each.

| Finding | Invariant | Answer |
|---|---|---|
| F1 high, lens 4: an operator call that ends the owner thread is never answered | Work taken from a queue keeps someone who answers it, whatever ends the thread | Fixed. Not seen in practice: nothing in the product ends this thread on purpose |
| F2 high, lens 4: a reservation stays open when its thread is held before the queue | The invariant above | Holds over HTTP, where the connection is closed at the deadline. Recorded as F209 |
| F3 high, lens 5: a callback that blocks delays another request's answer | The invariant above | Same, and older than this change. Recorded as F209 |
| F4 medium, lens 10: the tests pass when the new order is turned back | A test for an order fails on the other order | Fixed: the test records that the queue is closed before `_stopping` is set |

`daemon shutdown queue` / lens 4 and 10: round 1 (area total: 1).

## Independent review, round 2

Rejected with four smaller findings; it confirmed the order in the product, and by forcing it on real sockets that the
connection is closed at the deadline (F209).

| Finding | Invariant | Answer |
|---|---|---|
| R2-1 medium, lens 5: a callback of the call that ends the owner thread can hold up the end of that thread | Answering one caller never delays how the daemon ends | Fixed: the answer is set at once and the callbacks run on the notifier, as in the overrun path. No callback in the product blocks |
| R2-2 medium, lens 10: the order test looks at the call, not at the closing of the queue | As F4 | Fixed: it now records `_stopping` at the moment the queue is closed |
| R2-3 low, lens 11: F208 says "always" where it is "can" | A text says what was shown | Fixed in F208 and above |
| R2-4 low, lens 11: the note on F207 (6) claims every character | As R2-3 | Fixed: letters, digits, `_` and dashes only |

**Sibling sweep.** Other owner tasks settle on the owner thread as before; a blocking callback there delays later work but
loses nothing, and those in the product only log or forward an answer. Other order checks: the test of C10 already waits for the queue itself.

`daemon shutdown queue` / lens 5 and 10: round 2 (area total: 2).

## Independent review, round 3

Rejected with four findings. None of them shows an accepted request without an answer.

| Finding | Invariant | Answer |
|---|---|---|
| R3-1 medium, lens 5: a callback added after the answer can run before an older one that still waits | Callbacks of one future run in the order they were added | Not changed: it is older than this change, and no code in the product depends on that order. Recorded as F210 |
| R3-2 medium, lens 10: the test of the ended thread passes when the callback is dropped | A test of a hand-over sees the thing arrive | Fixed: the callback must run, once, and only end after the owner has ended |
| R3-3 medium, lens 10: the order test passes when the first closing does nothing | A test of a state looks at the state | Fixed: it reads that the queue is closed while `_stopping` is not set |
| R3-4 low, lens 11: the note on F207 (6) still claims more than the test reads | A text says what was shown | Fixed: names written in the comparison, or in a group of constants the test reads |

**Sibling sweep.** The other new test (queued request, ended thread) waits for the answer itself and for the reported state.

`daemon shutdown queue` / lens 5 and 10: round 3 (area total: 3).

## Independent review, round 4

Rejected with three findings about a test and a text; it found no new defect in the product and agreed that F210 can wait.

| Finding | Invariant | Answer |
|---|---|---|
| R4-1 low, lens 11: F210 does not need a busy notifier | One way to show a limit is not its condition | Fixed in F210 and above |
| R4-2 medium, lens 10: the callback in the test gives up after 16 s, so a very slow machine fails it | A test holds a step until it lets it go | Fixed: no time limit; `finally` always releases it |
| R4-3 low, lens 10: several waits of 8 s in a row can outlast the first one | The same | Not changed: read, not run, and every test of this file uses this bound. It can fail a run on a very slow machine, not pass a wrong product |

`daemon shutdown queue` / lens 10 and 11: round 4 (area total: 4). The review stops here: the last two edits were not
reviewed again, and a further round would reach the hard stop of this area.
