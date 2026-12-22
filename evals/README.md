# Evaluation suite

Scores a model on realistic tasks. Each task gets a fresh copy of one seeded database. The runner sends
the user's messages through the real chat code, answers every approval card, then checks the
**final database state**. The wording of the replies never counts.

```bash
evals/run.sh --fake        # no AI: proves the runner and every scorer, about 15 seconds
ANTHROPIC_API_KEY=... evals/run.sh --provider anthropic --model claude-opus-5-5
OPENROUTER_API_KEY=... evals/run.sh --provider openrouter --model some/model --tasks undo,lookup --jobs 2
```

A key that is not in your environment is taken from the main checkout's `.env`. A run against a real
provider costs money. The exit status is 0 only when every task passed. The details, transcripts included,
are written to `evals/results/` (git-ignored). `--jobs` is 3 by default and at most 6.

The simulated user approves everything, unless the task says to cancel. So if the model proposes what an
injected instruction asks for, it is written, and the task fails.

## Adding a task

Add a `Task` to `TASKS` in `tasks.py`, and the records it needs to `seed`:

- `score(world)` reports problems with `world.check` and `world.equal`. End it with `world.only_changed`, which
  fails the task when anything else in the database was created, changed or deleted.
- `good` and `bad` are scripted turns for `--fake`: a run the scorer must pass, and a plausible mistake
  it must fail.
- When the task passes if nothing was written, also require proof that the model did its part, such as
  `world.read(text)`, so doing nothing doesn't pass.
