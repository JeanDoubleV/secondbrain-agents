# secondbrain-agents

See which coding-agent sessions are open on your machines, and which ones touch the same files.

If you run several agents at once (two Claude Code sessions, a Codex thread, another one on a server), it is easy to lose track of which one waits for you and to let two of them edit the same file. `sb` reads the local traces these tools already leave, without calling any model, and reports:

- each session's status: running, waiting for an answer or an approval, finished, interrupted;
- **observed conflicts**: a file with uncommitted changes, touched by several sessions, including
  across clones of one repository on different machines;
- machines that stopped reporting: their sessions become "unreachable", never "finished".

Supported agents: Claude Code, Codex, Gemini CLI, Mistral Vibe, OpenCode, Antigravity CLI, Freebuff.
Session status works for all of them, with varying detail. File conflicts only cover edits made with
the editing tools of Claude Code and, partly, Codex: changes made through shell commands are not seen.
"Waiting for approval" is only detected for Claude Code. Recent versions publish it (checked on
2.1.357); for older ones, install the `Notification` hook below. "idle, task running" means that a Claude
Code turn ended but a background command is still running; headless sessions (`claude -p`) do not report it. Codex does not log approval requests, so a tool call without a result for 30 seconds is shown
as "unknown": a long command or an approval prompt. Other agents blocked on an approval may show as running.

Windows and Linux, Python 3.9 or later, no dependencies.

**Status: early.** Extracted from a personal setup. JSON keys and some code identifiers are in French. Not tested on macOS. The adapters read undocumented file formats, so an agent update can break one of them; the others keep working.

## Install

```sh
pip install git+https://github.com/JeanDoubleV/secondbrain-agents
```

## Use

```sh
sb status
```

This scans the current machine (about ten seconds on a busy Windows PC) and shows the
sessions still open, plus any conflict. It makes no extra copy and sends nothing. Example with
made-up sessions:

```text
claude-code  running                1m  webshop (master)                  Fix rounding in cart totals
claude-code  waiting for you       25m  webshop (master)                  Add discount codes
claude-code  waiting for you        2h  docs-site (master)                Rewrite the install page
3 open session(s), 1 recent (--all to list them)
CONFLICT in webshop: uncommitted and touched by several sessions: cart.py
```

Add `--all` to include recent sessions that are no longer open.

### Keep it open, or get notified

```sh
sb status --watch         # refresh every 30 seconds; --watch 60 for every minute
sb status --notify "curl -s -d @- https://ntfy.sh/my-topic"
```

`--notify` runs your command once per new alert, with the text on its standard input. There are two
kinds of alert: a conflict, and a session waiting for approval. Use it with `--watch`, or alone from
cron or Task Scheduler. The text contains session titles and file names, so choose where it goes.

### Several machines

`sb status` only covers the machine you run it on. To see several, write a snapshot on each one,
put the files in one folder and read them together:

```sh
sb collect                            # scan this machine, write a snapshot
sb list --data /shared/folder         # list sessions and their status
sb conflicts --data /shared/folder    # list conflicts
sb alerts --data /shared/folder       # list pending alerts, without sending them
```

Without `--data`, these commands read `~/.secondbrain/export`. Add `--detail` to show titles, paths
and file names, which are only available if the snapshot was written with `"detail": "full"`.

Two optional keys in `~/.secondbrain/config.json` do the copying:

- `"output": "/shared/folder"` writes a second copy of the snapshot there;
- `"push": "user@host"` sends it over SSH to `SecondBrain/_donnees/machines/`, which must
  already exist on that host. A local folder also works.

The French names used by version 0.1.0 (`sb collecte`, `sb etat`, `"sortie"`...) still work.

### Warn an agent when it starts

As a Claude Code `SessionStart` hook, this tells the new session that others are open on the same
repository, and which of your modified files they touched:

```sh
sb hook claude-code ~/.secondbrain/export
```

The same command also records approval requests (`Notification`) and session ends (`SessionEnd`).
To set up all three, merge this into `~/.claude/settings.json`:

```json
{
  "hooks": {
    "SessionStart": [{ "hooks": [{ "type": "command", "command": "sb hook claude-code ~/.secondbrain/export" }] }],
    "Notification": [{ "hooks": [{ "type": "command", "command": "sb hook claude-code" }] }],
    "SessionEnd": [{ "hooks": [{ "type": "command", "command": "sb hook claude-code" }] }]
  }
}
```

At session start, the hook only reads the last snapshot, so run `sb collect` regularly (cron, Task Scheduler).

## Privacy

- Nothing leaves the machine unless you set `output` or `push`, or use `--notify` with a command that
  sends data elsewhere. Alerts contain session titles and file names.
- Snapshots are minimal by default. Titles, working directories, file names, native session IDs, process IDs and error messages are left out. Repositories and files become hashes, which is enough to detect a conflict.
- **Hashes are not anonymisation.** Common names such as `README.md` can be guessed. Machine name, agents, statuses and times stay readable. Do not publish snapshots.
- `"detail": "full"` writes everything; `"diagnostic": true` keeps error messages.
- The local database, `~/.secondbrain/registre.sqlite`, always holds full details.
- Credential files and tables are never read.
- Sessions under `*/private-work` are masked. Set `"exclude": ["*/my-folder", "*/my-folder/*"]` to choose your own patterns.

## Layout

| Path                          | Role                                                        |
| ----------------------------- | ----------------------------------------------------------- |
| `sb/adaptateurs/`             | one read-only module per agent                              |
| `sb/registre.py`              | collection, SQLite history, snapshot                        |
| `sb/coordination.py`          | merging machines, conflicts                                 |
| `sb/hook.py`, `sb/alertes.py` | session hook, alerts                                        |
| `sb/coffre.py`                | optional: outdated project notes in an Obsidian-style vault |

To add an agent, write a module exposing `NOM`, `FOURNISSEUR`, `CAPACITES`, `detecter` and `sessions`, then list it in `sb/adaptateurs/__init__.py`.

## Tests

```sh
python -m unittest discover -s tests
```

38 tests on simulated machines with synthetic data.

## License

MIT
