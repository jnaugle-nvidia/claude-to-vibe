#!/usr/bin/env python3
"""claude-to-vibe: import Claude.ai conversation exports into Mistral Vibe.

Reads Conversations.json from a Claude data export (plain .json, .zip, or the
extracted folder) and creates:

  1. Native Vibe sessions in ~/.vibe/logs/session/ (meta.json + messages.jsonl),
     resumable with `vibe --resume` from the matching project directory.
  2. Markdown transcripts grouped by Claude project, for readable archives.

Everything runs locally. No data leaves your machine.
"""

from __future__ import annotations

import argparse
import getpass
import json
import re
import sys
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

METADATA_FILENAME = "meta.json"
MESSAGES_FILENAME = "messages.jsonl"


# ---------------------------------------------------------------------------
# Input handling
# ---------------------------------------------------------------------------


def load_conversations(export_path: str) -> list[dict]:
    """Load raw conversation dicts from a json file, zip, or export folder."""
    path = Path(export_path).expanduser()
    if not path.exists():
        sys.exit(f"Error: path does not exist: {path}")

    if path.is_dir():
        candidates = list(path.rglob("Conversations.json"))
        if not candidates:
            sys.exit(f"Error: no Conversations.json found under {path}")
        path = candidates[0]
    elif path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.endswith("Conversations.json")]
            if not names:
                sys.exit(f"Error: no Conversations.json found in {path}")
            raw = json.loads(zf.read(names[0]).decode("utf-8"))
            return _extract_list(raw, path)

    raw = json.loads(path.read_text(encoding="utf-8"))
    return _extract_list(raw, path)


def _extract_list(raw, source: Path) -> list[dict]:
    if isinstance(raw, list):
        conversations = raw
    elif isinstance(raw, dict):
        conversations = None
        for key in ("conversations", "data", "items", "results"):
            if isinstance(raw.get(key), list):
                conversations = raw[key]
                break
        if conversations is None:
            sys.exit(
                f"Error: could not find a conversations list in {source}. "
                "Expected a JSON array or an object with a 'conversations' key."
            )
    else:
        sys.exit(f"Error: unexpected JSON structure in {source}")
    return [c for c in conversations if isinstance(c, dict)]


# ---------------------------------------------------------------------------
# Normalization (tolerant of schema variations in exports)
# ---------------------------------------------------------------------------


def _first(mapping: dict, keys, default=None):
    for key in keys:
        if mapping.get(key) is not None:
            return mapping[key]
    return default


def _parse_timestamp(value, default: datetime) -> datetime:
    if not value or not isinstance(value, str):
        return default
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return default
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _message_text(message: dict) -> str:
    text = _first(message, ("text", "content", "message", "body"), "")
    if isinstance(text, list):
        parts = []
        for part in text:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
            else:
                parts.append(str(part))
        text = "\n".join(parts)
    return text if isinstance(text, str) else str(text)


def _attachment_text(message: dict) -> str:
    attachments = message.get("attachments") or []
    chunks = []
    for att in attachments:
        if not isinstance(att, dict):
            continue
        name = att.get("file_name") or att.get("name") or "attachment"
        extracted = att.get("extracted_content") or att.get("text") or ""
        if extracted:
            chunks.append(f"[Attached file: {name}]\n{extracted}")
        else:
            chunks.append(f"[Attached file: {name}]")
    return "\n\n".join(chunks)


def normalize_conversation(raw: dict) -> dict:
    conv_id = str(_first(raw, ("uuid", "id", "conversation_id"), uuid4().hex))
    created = _parse_timestamp(
        _first(raw, ("created_at", "createdAt", "created")), datetime.now(timezone.utc)
    )
    updated = _parse_timestamp(
        _first(raw, ("updated_at", "updatedAt", "updated")), created
    )

    project_raw = raw.get("project")
    if isinstance(project_raw, dict):
        project = _first(project_raw, ("name", "title", "uuid", "id"))
    else:
        project = _first(raw, ("project_name", "project"), project_raw)
    if not project:
        project = _first(raw, ("project_uuid", "project_id"))
    project = str(project) if project else "Ungrouped"

    messages = []
    skipped_system = 0
    for msg in _first(raw, ("chat_messages", "messages", "history"), []) or []:
        if not isinstance(msg, dict):
            continue
        sender = _first(msg, ("sender", "role", "author"), "user")
        if isinstance(sender, dict):
            sender = sender.get("role", "user")
        sender = str(sender).lower()
        if sender == "system":
            skipped_system += 1
            continue
        role = "assistant" if sender == "assistant" else "user"
        text = _message_text(msg)
        attachments = _attachment_text(msg)
        if attachments:
            text = f"{text}\n\n{attachments}" if text else attachments
        if not text.strip():
            continue
        messages.append(
            {
                "role": role,
                "content": text,
                "created_at": _parse_timestamp(msg.get("created_at"), created),
                "id": str(_first(msg, ("uuid", "id"), uuid4().hex)),
            }
        )

    name = _first(raw, ("name", "title", "full_name"))
    if not name:
        first_user = next((m for m in messages if m["role"] == "user"), None)
        name = first_user["content"][:50] if first_user else conv_id
    name = str(name).strip() or conv_id

    return {
        "id": conv_id,
        "name": name,
        "project": project,
        "created_at": created,
        "updated_at": updated,
        "messages": messages,
        "skipped_system": skipped_system,
    }


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------


def slugify(text: str, fallback: str = "item") -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:60] or fallback


def session_title(conversation: dict) -> str:
    name = conversation["name"]
    return name if len(name) <= 50 else name[:50] + "…"


def write_vibe_session(conversation: dict, project_dir: Path, session_root: Path) -> Path:
    """Write one native Vibe session folder and return its path."""
    session_id = uuid4().hex
    start = conversation["created_at"].astimezone(timezone.utc)
    folder_name = f"session_{start.strftime('%Y%m%d_%H%M%S')}_{session_id[:8]}"
    session_dir = session_root / folder_name
    session_dir.mkdir(parents=True, exist_ok=False)

    environment = {"working_directory": str(project_dir.resolve())}
    environment["claude_project"] = conversation["project"]
    environment["claude_conversation_id"] = conversation["id"]
    environment["claude_message_count"] = str(len(conversation["messages"]))

    metadata = {
        "session_id": session_id,
        "parent_session_id": None,
        "start_time": start.isoformat(),
        "end_time": conversation["updated_at"].astimezone(timezone.utc).isoformat(),
        "git_commit": None,
        "git_branch": None,
        "environment": environment,
        "username": getpass.getuser(),
        "title": session_title(conversation),
        "title_source": "manual",
    }
    (session_dir / METADATA_FILENAME).write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    lines = []
    for message in conversation["messages"]:
        entry = {
            "role": message["role"],
            "content": message["content"],
            "message_id": uuid4().hex,
        }
        lines.append(json.dumps(entry, ensure_ascii=False))
    (session_dir / MESSAGES_FILENAME).write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    return session_dir


def update_vibe_session(session_dir: Path, conversation: dict) -> int:
    """Append new messages to an existing imported session.

    Returns the number of appended messages, or 0 when the export has no
    new messages. Raises ValueError when the existing history does not match
    the export's prefix, so the session is left untouched.
    """
    messages_path = session_dir / MESSAGES_FILENAME
    meta_path = session_dir / METADATA_FILENAME

    existing_entries = [
        json.loads(line)
        for line in messages_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    existing_count = len(existing_entries)
    new_messages = conversation["messages"][existing_count:]
    if not new_messages:
        return 0

    prefix = conversation["messages"][:existing_count]
    for entry, message in zip(existing_entries, prefix):
        if entry.get("role") != message["role"] or entry.get("content") != message["content"]:
            raise ValueError(
                f"Existing session history does not match the export prefix "
                f"for conversation '{conversation['name']}'"
            )

    with messages_path.open("a", encoding="utf-8") as f:
        for message in new_messages:
            entry = {
                "role": message["role"],
                "content": message["content"],
                "message_id": uuid4().hex,
            }
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    metadata = json.loads(meta_path.read_text(encoding="utf-8"))
    metadata["end_time"] = conversation["updated_at"].astimezone(timezone.utc).isoformat()
    metadata["environment"]["claude_message_count"] = str(len(conversation["messages"]))
    meta_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
    return len(new_messages)


def write_transcript(
    conversation: dict, transcript_dir: Path, disambiguate: bool = False
) -> Path:
    transcript_dir.mkdir(parents=True, exist_ok=True)
    slug = slugify(conversation["name"])
    if disambiguate:
        slug = f"{slug}-{slugify(conversation['id'], fallback='id')[:8]}"
    path = transcript_dir / f"{slug}.md"
    lines = [
        f"# {conversation['name']}",
        "",
        f"- Claude conversation ID: `{conversation['id']}`",
        f"- Project: {conversation['project']}",
        f"- Created: {conversation['created_at'].isoformat()}",
        f"- Messages: {len(conversation['messages'])}",
        "",
        "---",
        "",
    ]
    for message in conversation["messages"]:
        speaker = "You" if message["role"] == "user" else "Claude"
        lines.append(f"## {speaker}")
        lines.append("")
        lines.append(message["content"])
        lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def find_imported_sessions(session_root: Path) -> dict[str, Path]:
    """Map Claude conversation IDs to session dirs for previously imported sessions."""
    sessions: dict[str, Path] = {}
    if not session_root.is_dir():
        return sessions
    for meta_path in session_root.glob(f"*/{METADATA_FILENAME}"):
        try:
            metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        conv_id = (metadata.get("environment") or {}).get("claude_conversation_id")
        if conv_id:
            sessions[str(conv_id)] = meta_path.parent
    return sessions


def main(argv=None) -> int:
    args = parse_args(argv)

    raw_conversations = load_conversations(args.export)
    conversations = [normalize_conversation(c) for c in raw_conversations]

    if args.project:
        conversations = [c for c in conversations if c["project"] == args.project]

    skipped_empty = [c for c in conversations if not c["messages"]]
    conversations = [c for c in conversations if c["messages"]]

    if not conversations:
        if skipped_empty:
            sys.exit(
                "Error: no conversations to import — every conversation had no usable messages."
            )
        sys.exit("Error: no conversations to import (check --project filter).")

    if skipped_empty:
        names = ", ".join(f"'{c['name']}'" for c in skipped_empty)
        print(
            f"Warning: skipped {len(skipped_empty)} conversation(s) with no usable "
            f"messages: {names}"
        )

    output_root = Path(args.output).expanduser().resolve()
    session_root = Path(args.vibe_home).expanduser() / "logs" / "session"
    imported_by_id = (
        find_imported_sessions(session_root) if not args.no_sessions else {}
    )
    imported_ids = set(imported_by_id)

    projects: dict[str, list[dict]] = {}
    for conv in conversations:
        projects.setdefault(conv["project"], []).append(conv)

    total_messages = sum(len(c["messages"]) for c in conversations)
    print(f"Claude export: {len(conversations)} conversations in {len(projects)} project(s), "
          f"{total_messages} messages")
    for project, convs in sorted(projects.items()):
        print(f"  - {project}: {len(convs)} conversation(s)")

    if args.dry_run:
        already = sum(1 for c in conversations if c["id"] in imported_ids)
        if already and args.update:
            print(
                f"{already} conversation(s) already imported; with --update, "
                "new messages would be appended."
            )
        elif already:
            print(f"{already} conversation(s) already imported and would be skipped.")
        print("\nDry run — nothing was written.")
        return 0

    report_lines = [
        "# Claude → Vibe migration report",
        "",
        f"- Conversations imported: {len(conversations)}",
        f"- Projects: {len(projects)}",
        f"- Messages: {total_messages}",
        "",
        "## How to resume a session",
        "",
        "Each Claude project became a folder here. To see its imported sessions in Vibe,",
        "launch Vibe from that folder and use the resume picker:",
        "",
        "```bash",
        "cd <project-folder>",
        "vibe --resume",
        "```",
        "",
        "Markdown transcripts are in each project's `transcripts/` folder.",
        "",
    ]

    imported_sessions = 0
    skipped_existing: list[dict] = []
    updated_sessions: list[tuple[dict, int]] = []
    for project, convs in sorted(projects.items()):
        project_dir = output_root / slugify(project, fallback="ungrouped")
        project_dir.mkdir(parents=True, exist_ok=True)
        slug_counts = Counter(slugify(c["name"]) for c in convs)
        report_lines.append(f"## {project}")
        report_lines.append("")
        for conv in sorted(convs, key=lambda c: c["created_at"]):
            if not args.no_transcripts:
                write_transcript(
                    conv,
                    project_dir / "transcripts",
                    disambiguate=slug_counts[slugify(conv["name"])] > 1,
                )
            if not args.no_sessions:
                if conv["id"] in imported_ids:
                    if args.update:
                        try:
                            appended = update_vibe_session(imported_by_id[conv["id"]], conv)
                        except ValueError as e:
                            print(f"Warning: {e}; leaving session unchanged.")
                            appended = 0
                        if appended:
                            updated_sessions.append((conv, appended))
                            report_lines.append(
                                f"- {conv['name']} (id `{conv['id']}`) — updated with "
                                f"{appended} new message(s)"
                            )
                            continue
                    skipped_existing.append(conv)
                    report_lines.append(
                        f"- {conv['name']} (id `{conv['id']}`) — skipped, already imported"
                    )
                    continue
                write_vibe_session(conv, project_dir, session_root)
                imported_sessions += 1
            report_lines.append(
                f"- {conv['name']} ({len(conv['messages'])} messages, id `{conv['id']}`)"
            )
        report_lines.append("")

    if skipped_empty:
        report_lines.append("## Skipped conversations")
        report_lines.append("")
        report_lines.append("These had no usable messages after filtering:")
        report_lines.append("")
        for conv in skipped_empty:
            report_lines.append(f"- {conv['name']} (id `{conv['id']}`)")
        report_lines.append("")

    if updated_sessions:
        report_lines.append("## Updated sessions")
        report_lines.append("")
        for conv, appended in updated_sessions:
            report_lines.append(
                f"- {conv['name']} (id `{conv['id']}`): {appended} new message(s) appended"
            )
        report_lines.append("")

    if skipped_existing:
        report_lines.append("## Already imported (skipped)")
        report_lines.append("")
        report_lines.append("These already exist as Vibe sessions and were not duplicated:")
        report_lines.append("")
        for conv in skipped_existing:
            report_lines.append(f"- {conv['name']} (id `{conv['id']}`)")
        report_lines.append("")

    report_lines.append(
        f"Vibe sessions written to `{session_root}`: {imported_sessions}"
    )
    report_lines.append("")
    output_root.mkdir(parents=True, exist_ok=True)
    (output_root / "MIGRATION_REPORT.md").write_text(
        "\n".join(report_lines), encoding="utf-8"
    )

    print(f"\nDone. {imported_sessions} Vibe session(s) written to {session_root}")
    if updated_sessions:
        total_appended = sum(appended for _, appended in updated_sessions)
        print(
            f"Updated {len(updated_sessions)} existing session(s) with "
            f"{total_appended} new message(s)."
        )
    if skipped_existing:
        print(
            f"Skipped {len(skipped_existing)} conversation(s) already imported "
            "as Vibe sessions."
        )
    print(f"Transcripts and report written to {output_root}")
    print("To resume: cd into a project folder under the output dir, then `vibe --resume`.")
    return 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Import a Claude.ai data export into Mistral Vibe sessions "
        "and Markdown transcripts, grouped by Claude project.",
    )
    parser.add_argument(
        "export",
        help="Path to Conversations.json, the export .zip, or the extracted export folder.",
    )
    parser.add_argument(
        "--output",
        default="claude-migration",
        help="Root folder for transcripts and project folders (default: ./claude-migration). "
        "Each project folder is also the Vibe working directory for its sessions.",
    )
    parser.add_argument(
        "--vibe-home",
        default=str(Path.home() / ".vibe"),
        help="Vibe home directory (default: ~/.vibe). Sessions go to <vibe-home>/logs/session.",
    )
    parser.add_argument(
        "--project",
        help="Only import conversations belonging to this Claude project name.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show what would be imported without writing anything.",
    )
    parser.add_argument(
        "--no-sessions",
        action="store_true",
        help="Only write Markdown transcripts, no Vibe sessions.",
    )
    parser.add_argument(
        "--no-transcripts", action="store_true", help="Only write Vibe sessions."
    )
    parser.add_argument(
        "--update",
        action="store_true",
        help="Append new messages to sessions already imported from this export. "
        "By default, already-imported conversations are skipped.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    sys.exit(main())
