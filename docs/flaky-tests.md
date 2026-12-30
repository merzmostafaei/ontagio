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

## 4. Server tests: a busy company, on a loaded laptop

- **Name:** `server/tests/test_staff.py::test_a_busy_company_blocks_nobody_else`.
- **Seen:** 2026-12-29, once, in a full run of `./run.sh test`. It passed alone right after.
- **Error:** the answer took 4.3 s; the test allows less than 4 s.
- **Cause:** probably the load of the laptop. Not proven.

## 5. Server tests: programs that did not start in time, on a loaded laptop

- **Name:** four tests of `server/tests/test_commands.py`: `test_demo_ends_cleanly`, `test_two_programs_one_database`, `test_as_a_service_it_leaves_the_database_alone`, `test_the_staff_demo`.
- **Seen:** 2026-12-29, once, in a full run while browser checks and other tests ran beside it. `test_backup.py` was also cut off after 170 s in that run. Both files passed right after.
- **Error:** `AssertionError: did not ...` (the program was not up in time).
- **Cause:** probably the load. Not proven.

## 6. Browser check: the confirm button in an alert that an agent just answered

- **Name:** `web/dev/check.mjs`, part `agents`, the step "a person decides".
- **Seen:** 2026-12-30, once, while the full server tests ran at the same time. It passed when run again.
- **Error:** the alert showed the agent's answer, but not the button "Confirmar y cerrar" (`[data-soc-confirm]`).
- **Cause:** found on 2026-12-30, when it failed a second time under load. The page read the suggestions before the agents' answers, so an answer that came in between was shown
  without its button. The answers are now read first (`features.state`).

## 7. Browser check: the picture of an agent's card, just after its trial

- **Name:** `web/dev/check.mjs`, part `team`, the picture `team-position-trial.png`.
- **Seen:** 2026-12-30, once, with another part running beside it.
- **Error:** `locator.screenshot: Element is not attached to the DOM`.
- **Cause:** found. The page draws the card again when the trial ends, and the picture was being taken of the old one. It is now taken again (`cardShot`).
