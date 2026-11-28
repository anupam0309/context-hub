# Judging findings

Read the cited lines and reproduce before acting. Classify each finding as one of:
- **Holds:** the claim is true. Fix it and add a test if it was a behaviour defect.
- **Holds, differently:** there is a real problem but not the one named. Fix the real one and say so.
- **Ambiguous:** both readings are defensible, so it is a decision. Decide, record the reasoning next to the code, and encode it in a test.
- **Does not hold:** the code is right. Say why in one line. If a careful reader misread it, still consider a clarifying rename or comment.
- **Out of scope:** real but unrelated. Record it in the tech-debt register or issue tracker; do not widen the change.

## Classes reviewers are strong at, and authors wave away
- **Dormant does not mean safe.** A change behind a flag that is off can still alter something clients that already shipped also compute. Ask what already-deployed code reads this.
- **Side effects of merely viewing.** A query that opens a live connection, or a read that mutates, should not fire on a surface that says the thing is paused or read-only.
- **Provenance from a nullable relation.** An absent grantor, owner or author is not evidence that nobody granted it.
- **Two doors for one write.** One surface tells the user to do something the other cannot do; one path checks permission and its sibling does not.
- **Unreachable states.** A page or step whose lower half cannot be reached, or a recovery path nobody can trigger.

## Contradictions across rounds
When round N says X and round N+1 says not-X, do not alternate. Write down both readings, pick one on the product's stated rules, put the reasoning in a comment or ADR, add a test that fails for the other reading, and pass the decision to the next round as "already settled".

## Feeding the next round
Give the reviewer the earlier findings and the decisions taken ("already settled / out of scope") so it does not re-report them.
