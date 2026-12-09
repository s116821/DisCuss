## Why

SQLite transactions and atomic health-file replacements can delay Discord callbacks when local storage is busy.

## What Changes

Move runtime database work and health writes to a single disk worker and serve capture-policy checks from memory.

## Capabilities

### Modified Capabilities

- `application-runtime` isolates blocking storage from Discord event processing.

## Impact

The existing SQLite schema, health format, reports, commands and installation layout remain compatible.
