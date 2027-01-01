"""Sample Claude data-export fixture with two projects and edge cases."""

SAMPLE = {
    "conversations": [
        {
            "uuid": "conv-1111",
            "name": "Refactor auth module",
            "created_at": "2025-11-02T10:15:00Z",
            "updated_at": "2025-11-02T11:00:00Z",
            "project": {"uuid": "proj-1", "name": "Website Redesign"},
            "chat_messages": [
                {
                    "uuid": "msg-1",
                    "created_at": "2025-11-02T10:15:00Z",
                    "sender": "user",
                    "text": "Can you refactor the auth module?",
                    "attachments": [],
                },
                {
                    "uuid": "msg-2",
                    "created_at": "2025-11-02T10:16:00Z",
                    "sender": "assistant",
                    "text": "Sure — here's a plan.",
                    "attachments": [],
                },
                {
                    "uuid": "msg-3",
                    "created_at": "2025-11-02T10:20:00Z",
                    "sender": "user",
                    "text": "Details attached",
                    "attachments": [
                        {
                            "file_name": "auth-notes.txt",
                            "extracted_content": "Use JWT with rotating keys.",
                        }
                    ],
                },
            ],
        },
        {
            "uuid": "conv-2222",
            "name": "Landing page copy",
            "created_at": "2025-11-03T09:00:00+00:00",
            "updated_at": "2025-11-03T09:30:00+00:00",
            "project": {"uuid": "proj-1", "name": "Website Redesign"},
            "chat_messages": [
                {"uuid": "msg-4", "sender": "user", "text": "Write hero copy."},
                {"uuid": "msg-5", "sender": "assistant", "text": "Here you go."},
            ],
        },
        {
            "uuid": "conv-3333",
            "name": "Meal prep ideas",
            "created_at": "2025-12-01T18:00:00Z",
            "updated_at": "2025-12-01T18:05:00Z",
            "project": {"uuid": "proj-2", "name": "Personal"},
            "chat_messages": [
                {"uuid": "msg-6", "sender": "user", "text": "High-protein lunches?"},
                {"uuid": "msg-7", "sender": "assistant", "text": "Try chicken bowls."},
                {"uuid": "msg-8", "sender": "system", "text": "internal note"},
                {"uuid": "msg-9", "sender": "user", "text": ""},
            ],
        },
        {
            "uuid": "conv-4444",
            "created_at": "2025-12-02T08:00:00Z",
            "chat_messages": [
                {"uuid": "msg-10", "sender": "user", "text": "No project conversation"}
            ],
        },
    ]
}
