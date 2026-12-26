# Tests that failed once and then passed

A test listed here is not to be trusted blindly, and not to be ignored: if it fails again, keep the whole output and find the cause.

## 1. Browser check: the note of the score, in Firefox

- **Name:** `web/dev/check.mjs`, part `os`, function `widgetsCheck`, the step before "the score says how it is calculated, in Spanish".
- **Seen:** 2026-12-26, once, with `BROWSER=firefox node web/dev/check.mjs os`. It passed in the next two runs and in every run since, and in Chrome.
- **Error:**

      FAIL desktop page.click: Timeout 30000ms exceeded.
      Call log:
        - waiting for locator('#os .w[data-w=stats] details.how summary')

- **Cause:** not known. The widget "Métricas", just added with a click in Inicio, was not on the panel. The part stops at the first such error, so
  the steps after it did not run that time.

## 2. Server tests: backup, on a loaded laptop

- **Name:** two tests of `server/tests/test_backup.py` (their names were not kept).
- **Seen:** 2026-12-26, once, in a full run of `./run.sh test`. The file passed alone and in every full run since.
- **Errors:** `pg_ctl: could not start server` and `database "ontagio_import1" does not exist`.
- **Cause:** probably the slow disk: a second PostgreSQL did not start in time. Not proven.

## 3. Server tests: the lock that never comes

- **Name:** `server/tests/test_turns.py::test_the_lock_never_comes`.
- **Seen:** 2026-12-26, once, in a full run of `./run.sh test`. The file passed alone right after (14 of 14).
- **Error:** `AssertionError`: `assert most == {"ontagio_app": 3, "ontagio_login": 1}`, with `{'ontagio_app': 2} != {'ontagio_app': 3}`.
- **Cause:** probably timing: the test looks for two seconds for all requests to stand in line, and on a loaded laptop one had not arrived. Not proven.
