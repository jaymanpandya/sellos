# Backups and restore (SOS-P1-14)

`scripts/site-backup.sh` (code: `sellos/provisioning/backups.py`) backs up every tenant site, prunes old
backups and restores one site as a new tenant site.

```
scripts/site-backup.sh backup  [--local-folder DIR]
scripts/site-backup.sh prune   [--local-folder DIR] [--days 30]
scripts/site-backup.sh restore [--local-folder DIR] <site or tenant id> <new tenant id> [--stamp S]
```

* One backup per site is named with the site and the date: `<site>/<YYYYMMDD-HHMMSS>-database.sql.gz`,
  `-files.tar`, `-private-files.tar` and `-config.json` (the site's encryption key only).
* The store is a local folder (`--local-folder`) or Spaces. Spaces keys come only from
  `SELLOS_SPACES_KEY`, `SELLOS_SPACES_SECRET`, `SELLOS_SPACES_BUCKET`, `SELLOS_SPACES_REGION` and optionally
  `SELLOS_SPACES_ENDPOINT` (https only). They are never printed, logged or written, and are not passed to the
  commands the backup runs. The store talks to Spaces with the standard library (Signature V4).
* Prune removes every backup older than 30 days (the stamp in its name) and leaves anything else.
* Restore builds a new tenant site through `sellos.provisioning.tenant_sites` and never overwrites one.
* The nightly schedule, 30 days in Spaces and the staging restore are SOS-P1-14D (AMP Labs).
