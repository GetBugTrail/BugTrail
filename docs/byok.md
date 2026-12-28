# The optional AI step, with your own key

BugTrail's ranking is deterministic and needs no key. The AI step only writes a plain-English
summary of the evidence it was given, and it is off unless you configure it. When you do, the key
is yours: it stays on your machine, and nothing in this repository or in a saved session ever
contains it.

## Three providers, all OpenAI-compatible

| provider | environment variable | base URL | where to get a key |
| --- | --- | --- | --- |
| Groq | `GROQ_API_KEY` | `https://api.groq.com/openai/v1` | https://console.groq.com/keys |
| Google Gemini | `GEMINI_API_KEY` | `https://generativelanguage.googleapis.com/v1beta/openai/` | https://aistudio.google.com/apikey |
| OpenRouter | `OPENROUTER_API_KEY` | `https://openrouter.ai/api/v1` | https://openrouter.ai/keys |

Each of those offers a free tier of some size, and the size changes: check the provider's own
pricing page rather than trusting a number in this file. A local OpenAI-compatible endpoint such
as Ollama needs no key at all and costs nothing; that remains the cheapest way to try the AI step.

## Setting it up

```bash
bugtrail config set-key --provider groq     # input is hidden, nothing is echoed
bugtrail config show                        # which providers have a key, masked
bugtrail config clear-key --provider groq
```

`set-key` writes to `$XDG_CONFIG_HOME/bugtrail/credentials` (or `~/.config/bugtrail/credentials`),
mode `600`, outside the repository. On Windows there are no POSIX mode bits, so the protection
there is the ACL on your user profile directory, which is not world-readable by default; the file
still lives outside the repository, and nothing writes it anywhere else. `config show` prints the key masked and says whether it came
from the environment or the file.

Then point the project at that provider once:

```bash
bugtrail init --base-url https://api.groq.com/openai/v1 --model llama-3.1-8b-instant
```

## Where the key is allowed to go

- Into the request to the provider you chose, and nowhere else.
- The environment wins over the file, so CI can pass `GROQ_API_KEY` as a secret and a stale file
  on disk cannot shadow it.
- Never into `bugtrail.toml`, which lives in your repository and gets committed.
- Never into a saved session, a report, a comment, or a log line. There is a test that asserts a
  session cannot contain the key.

## With no key

Every deterministic command works: `investigate`, `hotspots`, `impacted`, `review`, `study`,
`report`, `history`, `cost`. The report prints the ranked evidence and says the AI summary was
skipped, because no key was configured. That is a mode, not a failure, and it is the mode most
people should use: the ranking is the product, and the summary is a convenience.
