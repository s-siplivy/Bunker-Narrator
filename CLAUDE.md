# Bunker-Narrator

Private web app for the card game "Bunker": the user photographs the cards, an LLM recognises them
and writes what happens next, code rolls the dice, and the result is one Russian MP3 with the story.
Python, FastAPI, server-rendered pages, SQLite; runs in Docker on a Raspberry Pi 5, developed on
Windows 11. **Current stage: built, not yet run on the Pi.** Update this line and the status in
`README.md` when that changes.

## Start here

- If `PLAN.md` exists in the root, read it first. It is local and git-ignored and holds the agreed
  decisions and the steps. Work on the first unchecked step.
- After finishing a step: tick it, remove its details, and from then on trust the code.
- If `PLAN.md` is missing, do not invent it: rely on the code and ask the user.
- Never start a new step without the user's explicit go. Ask about unclear requirements first.

## Commands

```powershell
.\dev.ps1 [-Port 8000]                     # run with reload on 0.0.0.0
.\test.ps1 [pytest args]                   # tests
.\ci.ps1 [-Docker]                         # ruff, format check, tests; optional image build
.\publish.ps1 -Version 0.1.0 [-DryRun]     # CI, then build linux/arm64 and push
```

A change is done when `.\ci.ps1` passes. Shared script helpers are in `scripts/common.ps1`.

## Module map

Imports only go down: `web -> pipeline -> game / llm / speech -> core`.

| Path | Holds |
|---|---|
| `app/main.py` | FastAPI application factory; starts and stops the worker |
| `app/reset_password.py` | console command for a forgotten password |
| `app/web/` | routes, `templates/`, `static/`; `forms.py` reads the session forms |
| `app/pipeline/` | session state, photos, recognition, generation stages, worker, tokens and cost of games |
| `app/game/` | pure rules: no web, database, LLM or other `app` imports, no I/O |
| `app/llm/` | providers, schemas, cache, model prices; `prompts/` has one file per stage and the `shared_*` parts |
| `app/speech/` | voices, Silero, text normalisation, word stress (`stress.py`), effects, mixing |
| `app/core/` | config, database, settings store, encryption, users, storage paths |

`game`, `llm` and `speech` do not import each other; `pipeline` connects them.

## Language

- English: code, comments, docs, prompts, commit messages.
- Russian: UI text, generated stories, audio.
- Talk to the user in Russian.

## Development principles

- KISS: plain functions and the standard library first. A class needs state or a second
  implementation.
- YAGNI: add modules, settings and dependencies only when the current step uses them.
- DRY: one place for each rule, default value and path. Do not merge code that only looks alike.
- SOLID where it pays off: one responsibility per module; a small interface for LLM providers and
  for speech engines, so a new one is a new module and callers do not change.
- Comments are few and explain why, not what.
- Modules and public functions have short docstrings. Use type hints.

## Game invariants

- Code rolls the dice and computes; the LLM only judges and writes.
- Rolls are saved before any story is written, so a story cannot change an outcome.
- The reward and the consequence of an event are fixed before its roll and count only later.
- Every card above the threshold in `app/game/settings.py` counts and is on the result page. The
  track names the strongest and tells the rest as one sum; the writer gets those that are named.
- Only the introduction of an event is heard before its roll: it must not hint at the result. The
  narrator has the last line of an event.
- Players use custom cards: never hard-code a list of cards or their effects. Only the demo provider
  knows its own canned ones.
- The default chances and limits were balanced by simulation; see the comment there before you change
  one of them.

## Sessions

- The database is the queue: the worker runs one stage at a time for the sessions with the status
  `recognizing` or `generating` and saves the state after each. Never keep progress only in memory.
- The web changes a session only in `review` and `failed`, and in `done` to voice it again. Every
  save checks the revision, so an outdated tab or a double click can neither overwrite nor start
  anything.
- A stage changes the state only when it has succeeded. A new stage is an entry in `STAGES`.
- Unexpected errors go to the log; the user sees a short Russian text without details.

## Tests

- Cover main behaviour only; this is a hobby project.
- No network. Use the demo provider, never a real LLM.

## Security

- No secrets in the repository, the image or the logs.
- API keys are stored encrypted and never shown again.
- Uploaded files are re-encoded; never store or serve the original bytes.

## Constraints

- The app is served over plain HTTP: no microphone access, no PWA install.
- The target is `linux/arm64`: check that wheels exist (for the Python version in `Dockerfile`)
  before adding a dependency.
- No Node and no ffmpeg.

## Git and shell

- Commit only when the user asks. Do not push unless asked. The user manages remotes.
- Scripts target Windows PowerShell 5.1 and stay ASCII: no `&&`, no ternary, no `2>&1` on native
  commands.
