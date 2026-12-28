# The fallback reads source files only, and only the root commit's file list

Status: accepted, 2026-12-28.

The first fallback scanned every file in the repository and produced confident nonsense: it blamed docs and configuration, and it repeated the same reason twice.

Decision: the fallback considers source extensions only, follows the function named by the error when there is one, and uses the root commit's file list as the candidate set; reasons are de-duplicated and request-shaped strings match one regex. Consequence: fewer leads, each one defensible.
