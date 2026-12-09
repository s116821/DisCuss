## ADDED Requirements

### Requirement: Stable speaker attribution after voice departure

A detection quote SHALL use the server display name observed by the receiving listener at capture when available. The name SHALL travel only with transient speech and excerpt data locally and count toward the pending excerpt byte budget. Existing label escaping, fallback and cleanup rules SHALL apply.

#### Scenario: Speaker leaves before publication

- **WHEN** a listener captures a named speaker and the speaker leaves before recognition completes or a digest is sent
- **THEN** the primary publisher uses the observed name even when its current member and user caches have no entry

#### Scenario: A queued page is retried

- **WHEN** delivery retries after the speaker leaves or changes their display name
- **THEN** the quote retains the same escaped capture-time label
