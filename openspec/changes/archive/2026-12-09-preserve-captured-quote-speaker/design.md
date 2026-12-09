## Context

The primary publisher resolves names when rendering a digest. Voice-only member caches may have already evicted the speaker, and a secondary listener may be the only client that saw the server nickname.

## Decisions

Snapshot the receiving member’s display name on the speech buffer and carry it with the chunk and each resulting pending quote. Count stored name bytes against the digest budget. Render through the existing escaping and length limits. Use the existing lookup for chunks without a name.

Keep the name in the existing transient objects so opt-out, expiry, failed delivery and shutdown follow the same lifecycle as the excerpt. Attribution and statistics still use member IDs.
