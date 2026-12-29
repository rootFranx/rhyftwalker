# Database backups

`rhyftwalker backup` and every upgrade write here: a `.dump` archive and a `.json`
manifest that belongs with it. They are not encrypted and hold everything
recorded, so treat them like the database.

Git ignores everything in this folder except this file. Backup, checking and
restore are described in [docs/operations.md](../docs/operations.md#backup).
