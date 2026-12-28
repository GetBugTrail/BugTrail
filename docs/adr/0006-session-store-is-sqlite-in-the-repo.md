# Session history is SQLite inside the repository

Status: accepted, 2026-12-28.

History is what makes 'this error came back' possible, and it is the thing a competitor cannot copy from a single investigation.

Decision: a SQLite file under .bugtrail/ in the repository. No service, no account. Consequence: history is per clone and not shared between machines. That is the price of the no-account promise, and it is the right price.
