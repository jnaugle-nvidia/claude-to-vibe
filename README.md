# claude-to-vibe

Import your Claude.ai chats into [Mistral Vibe](https://github.com/mistralai/mistral-vibe).

The tool reads `Conversations.json` from a Claude data export and creates:

1. **Native Vibe sessions** in `~/.vibe/logs/session/` — real session folders with `meta.json` +
   `messages.jsonl`, resumable with `vibe --resume`.
2. **Markdown transcripts** grouped by Claude project, for readable archives.

Each Claude project becomes a folder under the output directory. That folder is also the
working directory stored in its sessions' metadata, so Vibe's resume picker shows each
project's sessions when you launch Vibe from that folder.

Everything runs locally. No data leaves your machine. Requires Python 3.9+, standard library only
(CI verifies the tests on Python 3.12 and 3.13).

## Installation

```bash
# from GitHub
pip install git+https://github.com/jnaugle-nvidia/claude-to-vibe.git

# or from a clone
pip install .
```

This installs the `claude-to-vibe` command. You can also run the script directly without
installing: `python3 claude_to_vibe.py ...`.

## Step 1: Export your data from Claude

1. Go to [claude.ai](https://claude.ai) → **Settings → Privacy → Your data → Export data**.
2. Anthropic prepares an archive and sends you a download link by email.
3. Download it. You can pass the `.zip` directly to the tool, or extract it first.

## Step 2: Run the importer

```bash
python3 claude_to_vibe.py /path/to/export.zip
# or, after installation:
claude-to-vibe /path/to/export.zip
# or
claude-to-vibe /path/to/Conversations.json
```

This creates:

```
claude-migration/
  MIGRATION_REPORT.md
  website-redesign/
    transcripts/
      refactor-auth-module.md
      ...
  personal/
    transcripts/
    ...
  ungrouped/          # conversations that had no project
```

and writes the Vibe sessions to `~/.vibe/logs/session/`.

## Step 3: Resume your imported chats in Vibe

```bash
cd claude-migration/website-redesign
vibe --resume
```

Pick a session from the list. The full conversation is loaded as context, so you can ask
follow-up questions in the context of the imported chat.

## Options

| Option | Description |
| --- | --- |
| `--output DIR` | Root for transcripts and project folders (default: `./claude-migration`). |
| `--vibe-home DIR` | Vibe home directory (default: `~/.vibe`). |
| `--project NAME` | Only import conversations from this Claude project. |
| `--dry-run` | Preview what would be imported without writing anything. |
| `--no-sessions` | Write only Markdown transcripts. |
| `--no-transcripts` | Write only Vibe sessions. |
| `--update` | Append new messages to already-imported sessions instead of skipping them. |

## Notes and limitations

- **Working directory matters.** Vibe's resume picker only lists sessions whose stored
  working directory matches the folder you launch Vibe from. The importer handles this by
  giving each project its own folder — just `cd` into it before running `vibe --resume`.
- **Attachments** are included as `[Attached file: name]` followed by their extracted text,
  when the export contains it.
- **System and empty messages** from the export are skipped. Conversations left with no
  usable messages are not imported; they are listed in `MIGRATION_REPORT.md` instead.
- **Transcript filenames** come from the conversation name. When several conversations in
  one project share a name, a short conversation ID is appended so no transcript is lost.
- Importing is additive: existing Vibe sessions are never modified or deleted. Re-running
  the importer skips conversations whose Claude ID already exists in Vibe session metadata
  instead of creating duplicates (transcripts are refreshed on each run).
- `--update` syncs conversations that grew after the first import: it appends new messages
  to the existing session. It assumes chats grow append-only and verifies the existing
  messages match the export's prefix, leaving the session unchanged on any mismatch.
- The parser tolerates common schema variations (key names like `text`/`content`,
  `chat_messages`/`messages`, top-level list or `{"conversations": [...]}`), but if your
  export has an unusual structure, open an issue with an anonymized sample.

## Development

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
