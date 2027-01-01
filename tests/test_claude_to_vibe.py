import io
import json
import tempfile
import unittest
import zipfile
from contextlib import redirect_stdout
from pathlib import Path

import claude_to_vibe as c2v
from fixtures import SAMPLE


class NormalizeTests(unittest.TestCase):
    def test_normalizes_projects_messages_and_roles(self):
        convs = [c2v.normalize_conversation(c) for c in SAMPLE["conversations"]]
        self.assertEqual(len(convs), 4)
        first = convs[0]
        self.assertEqual(first["project"], "Website Redesign")
        self.assertEqual([m["role"] for m in first["messages"]], ["user", "assistant", "user"])
        self.assertIn("[Attached file: auth-notes.txt]", first["messages"][2]["content"])
        self.assertIn("Use JWT with rotating keys.", first["messages"][2]["content"])

    def test_system_and_empty_messages_are_skipped(self):
        conv = c2v.normalize_conversation(SAMPLE["conversations"][2])
        self.assertEqual(len(conv["messages"]), 2)
        self.assertEqual(conv["skipped_system"], 1)

    def test_missing_name_falls_back_to_first_user_message(self):
        conv = c2v.normalize_conversation(SAMPLE["conversations"][3])
        self.assertEqual(conv["name"], "No project conversation")
        self.assertEqual(conv["project"], "Ungrouped")

    def test_top_level_list_and_alternate_keys(self):
        raw = [
            {
                "id": "x1",
                "title": "Alt schema",
                "project_name": "Proj",
                "messages": [{"role": "user", "content": [{"text": "hello"}]}],
            }
        ]
        conv = c2v.normalize_conversation(raw[0])
        self.assertEqual(conv["name"], "Alt schema")
        self.assertEqual(conv["project"], "Proj")
        self.assertEqual(conv["messages"][0]["content"], "hello")


class LoadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.json_path = self.root / "Conversations.json"
        self.json_path.write_text(json.dumps(SAMPLE), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_from_json_file_and_folder(self):
        self.assertEqual(len(c2v.load_conversations(str(self.json_path))), 4)
        self.assertEqual(len(c2v.load_conversations(str(self.root))), 4)

    def test_load_from_zip(self):
        zip_path = self.root / "export.zip"
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("export/Conversations.json", json.dumps(SAMPLE))
        self.assertEqual(len(c2v.load_conversations(str(zip_path))), 4)


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.export = self.root / "Conversations.json"
        self.export.write_text(json.dumps(SAMPLE), encoding="utf-8")
        self.output = self.root / "out"
        self.vibe_home = self.root / "vibe-home"

    def tearDown(self):
        self.tmp.cleanup()

    def run_import(self, *extra):
        return c2v.main(
            [
                str(self.export),
                "--output",
                str(self.output),
                "--vibe-home",
                str(self.vibe_home),
                *extra,
            ]
        )

    def session_dirs(self):
        session_root = self.vibe_home / "logs" / "session"
        return sorted(session_root.glob("session_*")) if session_root.exists() else []

    def test_full_import_writes_sessions_transcripts_and_report(self):
        self.assertEqual(self.run_import(), 0)
        sessions = self.session_dirs()
        self.assertEqual(len(sessions), 4)
        for session_dir in sessions:
            meta = json.loads((session_dir / "meta.json").read_text(encoding="utf-8"))
            self.assertTrue(meta["session_id"])
            self.assertTrue(meta["title"])
            self.assertEqual(meta["title_source"], "manual")
            self.assertIn("working_directory", meta["environment"])
            lines = (session_dir / "messages.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertTrue(lines)
            for line in lines:
                msg = json.loads(line)
                self.assertIn(msg["role"], ("user", "assistant"))
                self.assertTrue(msg["content"])

        transcripts = list(self.output.rglob("transcripts/*.md"))
        self.assertEqual(len(transcripts), 4)
        self.assertTrue((self.output / "MIGRATION_REPORT.md").exists())
        self.assertTrue((self.output / "website-redesign").is_dir())
        self.assertTrue((self.output / "personal").is_dir())
        self.assertTrue((self.output / "ungrouped").is_dir())

    def test_dry_run_writes_nothing(self):
        self.assertEqual(self.run_import("--dry-run"), 0)
        self.assertEqual(self.session_dirs(), [])
        self.assertFalse(self.output.exists())

    def test_project_filter(self):
        self.assertEqual(self.run_import("--project", "Personal"), 0)
        self.assertEqual(len(self.session_dirs()), 1)
        self.assertFalse((self.output / "website-redesign").exists())

    def test_no_sessions_and_no_transcripts(self):
        self.assertEqual(self.run_import("--no-sessions"), 0)
        self.assertEqual(self.session_dirs(), [])
        self.assertEqual(len(list(self.output.rglob("transcripts/*.md"))), 4)

        other = self.root / "out2"
        self.assertEqual(
            c2v.main(
                [
                    str(self.export),
                    "--output",
                    str(other),
                    "--vibe-home",
                    str(self.vibe_home),
                    "--no-transcripts",
                ]
            ),
            0,
        )
        self.assertEqual(len(self.session_dirs()), 4)
        self.assertEqual(list(other.rglob("transcripts/*.md")), [])


    def write_export(self, conversations):
        self.export.write_text(
            json.dumps({"conversations": conversations}), encoding="utf-8"
        )

    def test_conversation_without_usable_messages_is_skipped(self):
        self.write_export([
            {
                "uuid": "e1",
                "name": "Empty one",
                "created_at": "2025-11-02T10:00:00Z",
                "project": {"name": "Proj"},
                "chat_messages": [
                    {"sender": "system", "text": "internal"},
                    {"sender": "user", "text": ""},
                ],
            },
            {
                "uuid": "ok1",
                "name": "Good conversation",
                "created_at": "2025-11-02T11:00:00Z",
                "project": {"name": "Proj"},
                "chat_messages": [{"sender": "user", "text": "hello"}],
            },
        ])
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            self.assertEqual(self.run_import(), 0)
        self.assertIn("Warning: skipped 1 conversation(s)", stdout.getvalue())
        self.assertIn("Empty one", stdout.getvalue())
        self.assertEqual(len(self.session_dirs()), 1)
        transcripts = list(self.output.rglob("transcripts/*.md"))
        self.assertEqual(len(transcripts), 1)
        report = (self.output / "MIGRATION_REPORT.md").read_text(encoding="utf-8")
        self.assertIn("## Skipped conversations", report)
        self.assertIn("Empty one", report)

    def test_all_conversations_empty_exits_with_error(self):
        self.write_export([
            {
                "uuid": "e1",
                "name": "Empty one",
                "chat_messages": [{"sender": "system", "text": "internal"}],
            },
        ])
        with redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                self.run_import()
        self.assertEqual(self.session_dirs(), [])
        self.assertFalse(self.output.exists())

    def test_duplicate_names_get_distinct_transcripts(self):
        self.write_export([
            {
                "uuid": "dup-1",
                "name": "Same name",
                "created_at": "2025-11-02T11:00:00Z",
                "project": {"name": "Proj"},
                "chat_messages": [{"sender": "user", "text": "first version"}],
            },
            {
                "uuid": "dup-2",
                "name": "Same name",
                "created_at": "2025-11-02T12:00:00Z",
                "project": {"name": "Proj"},
                "chat_messages": [{"sender": "user", "text": "second version"}],
            },
        ])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.run_import(), 0)
        transcripts = list(self.output.rglob("transcripts/same-name-*.md"))
        self.assertEqual(len(transcripts), 2)
        contents = "\n".join(t.read_text(encoding="utf-8") for t in transcripts)
        self.assertIn("first version", contents)
        self.assertIn("second version", contents)
        self.assertEqual(len(self.session_dirs()), 2)

    def test_unique_names_keep_plain_transcript_filenames(self):
        self.write_export([
            {
                "uuid": "u1",
                "name": "Plain name",
                "created_at": "2025-11-02T11:00:00Z",
                "project": {"name": "Proj"},
                "chat_messages": [{"sender": "user", "text": "hello"}],
            },
        ])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.run_import(), 0)
        transcript = self.output / "proj" / "transcripts" / "plain-name.md"
        self.assertTrue(transcript.exists())


    def test_rerun_does_not_duplicate_sessions(self):
        self.write_export([
            {
                "uuid": "dup-1",
                "name": "Repeat me",
                "created_at": "2025-11-02T11:00:00Z",
                "project": {"name": "Proj"},
                "chat_messages": [{"sender": "user", "text": "hello"}],
            },
        ])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.run_import(), 0)
        self.assertEqual(len(self.session_dirs()), 1)

        stdout = io.StringIO()
        with redirect_stdout(stdout):
            self.assertEqual(self.run_import(), 0)
        self.assertEqual(len(self.session_dirs()), 1)
        self.assertIn("already imported", stdout.getvalue())
        report = (self.output / "MIGRATION_REPORT.md").read_text(encoding="utf-8")
        self.assertIn("## Already imported (skipped)", report)

        dry_stdout = io.StringIO()
        with redirect_stdout(dry_stdout):
            self.assertEqual(self.run_import("--dry-run"), 0)
        self.assertIn("already imported and would be skipped", dry_stdout.getvalue())
        self.assertEqual(len(self.session_dirs()), 1)

    def test_rerun_imports_only_new_conversations(self):
        conversation_a = {
            "uuid": "a1",
            "name": "Conversation A",
            "created_at": "2025-11-02T11:00:00Z",
            "project": {"name": "Proj"},
            "chat_messages": [{"sender": "user", "text": "first"}],
        }
        conversation_b = {
            "uuid": "b2",
            "name": "Conversation B",
            "created_at": "2025-11-02T12:00:00Z",
            "project": {"name": "Proj"},
            "chat_messages": [{"sender": "user", "text": "second"}],
        }
        self.write_export([conversation_a])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.run_import(), 0)
        self.assertEqual(len(self.session_dirs()), 1)

        self.write_export([conversation_a, conversation_b])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.run_import(), 0)
        self.assertEqual(len(self.session_dirs()), 2)
        transcripts = list(self.output.rglob("transcripts/*.md"))
        self.assertEqual(len(transcripts), 2)


    def test_update_appends_new_messages(self):
        base = {
            "uuid": "u1",
            "name": "Growing chat",
            "created_at": "2025-11-02T11:00:00Z",
            "updated_at": "2025-11-02T11:05:00Z",
            "project": {"name": "Proj"},
            "chat_messages": [{"uuid": "m1", "sender": "user", "text": "first"}],
        }
        self.write_export([base])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.run_import(), 0)

        grown = dict(base)
        grown["updated_at"] = "2025-11-02T12:00:00Z"
        grown["chat_messages"] = [
            {"uuid": "m1", "sender": "user", "text": "first"},
            {"uuid": "m2", "sender": "assistant", "text": "second"},
            {"uuid": "m3", "sender": "user", "text": "third"},
        ]
        self.write_export([grown])
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            self.assertEqual(self.run_import("--update"), 0)
        self.assertIn("Updated 1 existing session(s) with 2 new message(s)", stdout.getvalue())

        session_dir = self.session_dirs()[0]
        entries = [
            json.loads(line)
            for line in (session_dir / "messages.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(len(entries), 3)
        self.assertEqual([e["role"] for e in entries], ["user", "assistant", "user"])
        self.assertEqual([e["content"] for e in entries], ["first", "second", "third"])
        meta = json.loads((session_dir / "meta.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["environment"]["claude_message_count"], "3")
        self.assertEqual(meta["end_time"], "2025-11-02T12:00:00+00:00")

    def test_update_without_new_messages_is_noop(self):
        self.write_export([
            {
                "uuid": "u1",
                "name": "Static chat",
                "created_at": "2025-11-02T11:00:00Z",
                "project": {"name": "Proj"},
                "chat_messages": [{"sender": "user", "text": "first"}],
            },
        ])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.run_import(), 0)
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            self.assertEqual(self.run_import("--update"), 0)
        self.assertEqual(len(self.session_dirs()), 1)
        session_dir = self.session_dirs()[0]
        lines = (session_dir / "messages.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("already imported", stdout.getvalue())

    def test_update_rejects_changed_history(self):
        original = {
            "uuid": "u1",
            "name": "Changed chat",
            "created_at": "2025-11-02T11:00:00Z",
            "project": {"name": "Proj"},
            "chat_messages": [
                {"uuid": "m1", "sender": "user", "text": "original"},
                {"uuid": "m2", "sender": "assistant", "text": "reply"},
            ],
        }
        self.write_export([original])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(self.run_import(), 0)

        changed = dict(original)
        changed["chat_messages"] = [
            {"uuid": "m1", "sender": "user", "text": "edited"},
            {"uuid": "m2", "sender": "assistant", "text": "reply"},
            {"uuid": "m3", "sender": "user", "text": "new"},
        ]
        self.write_export([changed])
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            self.assertEqual(self.run_import("--update"), 0)
        self.assertIn("does not match", stdout.getvalue())
        session_dir = self.session_dirs()[0]
        entries = [
            json.loads(line)
            for line in (session_dir / "messages.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["content"], "original")


if __name__ == "__main__":
    unittest.main()
