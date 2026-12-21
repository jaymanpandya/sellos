# Deployment (SOS-P0-08)

Code: `sellos/provisioning/deploy.py`. Commands: `deploy/deploy.sh`, `deploy/promote.sh`, `deploy/upgrade.sh`.
Running them on staging is SOS-P0-08D (AMP Labs). The build loop only runs `--dry-run` and the local
tenant-site tests.

## Commands

* `deploy/deploy.sh <tag> [--dry-run]` puts a release tag (`v1.2.3`, or `v1.2.3-rc1`) on staging.
* `deploy/promote.sh <tag> [--dry-run]` puts the same tag on production. Its first step checks the tag is
  the one checked out on staging.
* `--dry-run` prints every step as a line starting with `+ ` for staging and for production, and reaches
  no server. A real run needs `SELLOS_STAGING_HOST` or `SELLOS_PRODUCTION_HOST` (`user@host`) in the
  environment, and `SELLOS_REMOTE_BENCH_DIR` if the bench is not `~/sellos-bench`. It runs the steps over
  ssh in order and stops at the first one that fails.
* Steps: record the current tag, fetch tags, check out the tag, install requirements, build, rolling
  upgrade, restart.
* `deploy/upgrade.sh [--dry-run] [--backup] (--all-sites | --site SITE ...)` is the rolling upgrade. It backs
  up (with `--backup`) and migrates the sites one at a time, in order. At the first failure it stops, prints
  `FAILED <site>: <reason>`, lists the sites it left untouched and exits 1. Sites after the failed one are
  not backed up, migrated or changed.

## Outgoing email (SOS-INT-2)

* Where it is set: the Email card on Integrations (a Company Admin). Only SMTP sends mail today; the Provider API key sends nothing.
* What `sellos.mail.apply_email_settings` does: it reads the saved email details and makes or updates one Email Account, `SellOS Outgoing`, as the default outgoing account (TLS on port 587, SSL on 465). Blank details switch that account off and never delete it. No other Email Account is edited. It runs when the card is saved and, once, in the patch `int_2_apply_email_settings` on `bench migrate`, so a site with saved details needs no password entered again. Every email the product sends goes through `sellos.mail.send_mail`.
* Check it with bench: `bench --site SITE execute sellos.mail.mail_state` prints `ready`, `not_set` or `failed`, and `bench --site SITE execute sellos.mail.state_reason` says why in plain words. To repair a site, `bench --site SITE execute sellos.mail.apply_email_settings`.

### What SOS-INT-3 added

* Frappe does not log in to the SMTP host while a patch runs, and `frappe.sendmail(now=True)` only queues the send for after the commit. So an account built by the INT-2 patch could have no working login and still read ready, and the Users page said "Invitation sent" for a message that was not sent.
* `ready` now needs the account to carry a login and a decryptable password and a real SMTP login to have passed for the details saved now (`sellos.mail.verify_login`, run on every save, by the patch and by Send test email). `send_mail` sends at once, reads the Email Queue row and answers ok only when it is Sent; `invite_user` and `resend_invitation` return `invited: false` with a plain `reason` otherwise.
* On a deployed site: `git pull` the app, then `bench --site SITE migrate`. The patch `int_3_verify_email_login` re-applies the saved details with the real login check on every site that is not already ready; a failure is written to the Error Log in plain words and shown on the Email card and the Users page. Then open Integrations, Email, press Send test email and read the result. If no details were saved, nothing is changed.

## Rollback

1. Find the failed site in the upgrade output, and the previous tag in the first step's output
   (`Record the tag now deployed`).
2. Sites before the failed one are migrated. Sites after it are still on the old schema.
3. Put the old code back on the server: `git -C apps/sellos checkout --detach <previous tag>`,
   `bench build --app sellos`, `bench restart`.
4. Restore every migrated site and the failed one from the backup the upgrade made just before its
   migration (`bench --site <site> restore <backup file> --db-root-username <provisioner>`; backups are in
   `sites/<site>/private/backups`). The code is older than the schema, so a site must be restored, not left.
5. Run `deploy/upgrade.sh --backup --all-sites` on the old tag to confirm every site migrates, then run
   the smoke test of staging.
6. Fix the failing migration in a new tag. Never edit a tag that has been deployed.
