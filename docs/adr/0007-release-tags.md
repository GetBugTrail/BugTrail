# v1 is a moving major tag; v1.x.y is immutable

Status: accepted, 2026-12-28.

Marketplace users pin a tag and expect it to keep working, while the project needs to ship fixes without asking everyone to edit a workflow.

Decision: v1.x.y never moves; v1 is re-pointed to the newest compatible release; breaking changes get v2. The action installs from the repository at the pinned ref, never from PyPI, so a pin freezes the code but not its dependencies. Consequence: dependency drift is the one way a pinned action can change behaviour, and the docs say so.
