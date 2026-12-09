## Decisions

Create, use and close the runtime SQLite connection on one ordered worker. Keep Discord and capture objects on the asyncio loop. Submit complete transactions, return detached results and await required writes. Apply restrictive privacy commands before waiting on persistence and permit collection again only after a successful enabling commit. Verify pending quote backing before delivery and refresh cached policy for external database changes.

Snapshot health on the loop and coalesce pending snapshots on the shared worker. Drain the final stopped snapshot before closing the store. Offline CLI operations continue to use a synchronous connection.
