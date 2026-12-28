# Rank by the functions the trace names, not only by blame

Status: accepted, 2026-12-28.

Blame answers "who last touched this line", which is often a refactor months before the bug. The
first study showed that anchoring on it produced the right commit in the top three for 2 of 13
cases while finding the right file for 8 of 13: the file evidence was far stronger than the
commit evidence, which is the signature of a ranking built on the wrong signal.

Decision: a commit whose diff touches a function the trace names scores above a blame hit, and a
commit that changes that function's definition scores higher still; blame stays as one signal
among several. Adopted only after the pre-registered test in
`docs/study/preregistration-001.md` came back positive: hit@3 2 -> 5, file@3 8 -> 10, hit@1 2 ->
1 on the same 13-case slice. The hit@1 regression is accepted and published rather than tuned
away, because tuning after seeing the result is how the number stops meaning anything.
