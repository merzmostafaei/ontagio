# Outside software in Ontagio

**Checked on 2026-12-25. Result: no known security problem that reaches Ontagio, and nothing has to be updated today.** Do it again once a
month and before each release: this page is only true for its date.

Sent to outside services: package names and versions, nothing else.

## Python packages

| File | What it is |
|---|---|
| `server/requirements-direct.txt` | what Ontagio imports; edit this one |
| `server/requirements.txt` | all packages that a server installs, exact versions with hashes. Made by a program |
| `server/requirements-test.txt` | the file above and pytest, for a development computer |

"OSV" is the answer of <https://osv.dev> for this exact version. "Newest" is what pypi.org offered that day.

| Package | Version | Needed by | OSV | Newest | Licence |
|---|---|---|---|---|---|
| aiohttp | 3.14.5 | Ontagio | none | yes | Apache-2.0 and MIT |
| cryptography | 51.0.1 | Ontagio | none, see below | yes | Apache-2.0 or BSD-3-Clause |
| segno | 1.6.6 | Ontagio | none | yes | BSD |
| psycopg | 3.3.11 | Ontagio | none | yes | LGPL-3.0 |
| psycopg-binary | 3.3.11 | psycopg | none, see below | yes | LGPL-3.0 |
| psycopg-pool | 3.3.4 | Ontagio | none | yes | LGPL-3.0 |
| aiohappyeyeballs | 2.7.1 | aiohttp | none | yes | PSF-2.0 |
| aiosignal | 1.4.0 | aiohttp | none | yes | Apache-2.0 |
| attrs | 26.1.0 | aiohttp | none | yes | MIT |
| frozenlist | 1.8.0 | aiohttp | none | yes | Apache-2.0 |
| idna | 3.22 | aiohttp | none | yes | BSD-3-Clause |
| multidict | 7.3.0 | aiohttp | none | yes | Apache-2.0 |
| propcache | 0.5.4 | aiohttp | none | yes | Apache-2.0 |
| yarl | 1.25.1 | aiohttp | none | yes | Apache-2.0 |
| cffi | 2.1.1 | cryptography | none | yes | MIT-0 |
| pycparser | 3.12 | cffi | none | yes | BSD-3-Clause |
| typing-extensions | 4.16.0 | psycopg, aiosignal | none | yes | PSF-2.0 |
| *only for tests:* pytest | 9.2.0 | | none | yes | MIT |
| pytest-asyncio | 1.5.0 | | none | yes | Apache-2.0 |
| iniconfig | 2.3.1 | pytest | none | yes | MIT |
| packaging | 26.4 | pytest | none | yes | Apache-2.0 or BSD-2-Clause |
| pluggy | 1.7.0 | pytest | none | yes | MIT |
| pygments | 2.21.1 | pytest | none | yes | BSD-2-Clause |

**Libraries inside two of these packages.** OSV does not look inside, so they were compared by hand:

| Inside | Version | Known |
|---|---|---|
| cryptography | OpenSSL 4.1.1 | [Advisory of 2026-12-22](https://openssl-library.org/news/secadv/20261222.txt), three problems of low severity: DTLS; very large base64 input (about 2 GB); a program that accepts wrong certificates on purpose. Ontagio does none of these |
| psycopg-binary | OpenSSL 3.5.10, libpq 18.7 | The same advisory, the first and third. libpq: nothing newer known |

OpenSSL plans the corrected versions for 26 January 2027. **To do then:** look for new versions of these two packages.
The other libraries inside psycopg-binary (Kerberos, LDAP, SASL) were not looked up one by one.

## Libraries in the page (`web/vendor/`)

Each file was compared by SHA-256 with the package published on npm.

| Library | Version | Same as published | OSV | Newest | Licence |
|---|---|---|---|---|---|
| three | 0.128.0 | yes, `build/three.min.js` | none | 0.188.0 | MIT |
| gridstack | 10.3.1 | yes, `dist/gridstack-all.js` and `.min.css` | none | 14.1.1 | MIT |
| jspdf | 4.2.1 | yes, `dist/jspdf.umd.min.js` | none | 4.2.1 | MIT |
| bidi-js (added 2026-12-26) | 1.0.3 | `dist/bidi.min.mjs` of the npm package, as `bidi.min.js` | not asked | 1.0.3 | MIT |
| DejaVu Sans (added 2026-12-26) | 2.37 | from the Debian package `fonts-dejavu-core` | not a program | 2.37 | Bitstream Vera, changes public domain |
| Space Grotesk (fontsource) | same file in 5.2.9 to 5.3.1 | yes | not a program | 5.3.1 | OFL-1.1 |
| JetBrains Mono (fontsource) | same file in 5.1.1 to 5.3.1 | yes | not a program | 5.3.1 | OFL-1.1 |

three and gridstack are old. That is not a security problem today, but old versions may get no corrections. jspdf has small libraries
built in, which were not looked up one by one. `playwright-core` 1.66.1 (Apache-2.0, OSV: none) is only for the browser check on a
development computer.

As a control, the same question for old versions that are known to be bad (jspdf 2.5.1, three 0.120.0, aiohttp 3.9.0) did give notices.

## Programs of the server

| Program | From | Checked |
|---|---|---|
| PostgreSQL 16 | Ubuntu 24.04 | Must be 16.16 or newer. Older ones let somebody with SQL rights of the app role read rows in spite of row security ([CVE-2026-120154](https://www.postgresql.org/support/security/CVE-2026-120154/)). Ubuntu has 16.16 since 2026-12-07 |
| Caddy | its own package source | 2.11.9 was the newest; OSV: none. The version is not fixed by us |
| PostgreSQL 17 (laptop with Parrot OS 7) | Parrot | 17.12-0+deb13u1 in a Parrot 7.5 container on 2026-12-26: has the correction named above |
| Python 3.12, nftables, curl | Ubuntu 24.04 | corrected by Ubuntu's automatic updates |

## Licences

This is a reading of the licences, not legal advice. All of them allow commercial use, also inside a program that is not open.
Ontagio itself is under AGPL-3.0-only (`LICENSE`). Checked on 2026-12-31: every licence below may be combined with it.

- **MIT, BSD, Apache, PSF:** keep the copyright and licence text when you pass the software on. The Python packages bring theirs along.
- **LGPL (psycopg):** used unchanged, as a library, on our own server: nothing more to do. If Ontagio is ever handed to a client to
  install, pass on the licence and let them replace the library; the present form, separate packages, allows that.
- **In the page:** a browser that loads it gets a copy of the files in `web/vendor/`. MIT and OFL ask for the licence texts with each copy:
  they are in `web/vendor/LICENSES.txt`, also those of the small parts built into jspdf. After changing a library, change that file too.
- **The map:** `web/world.json`, the outlines of the countries, is made from Natural Earth 1:110m, version 5.1.2
  (`ne_110m_admin_0_countries.geojson` of github.com/nvkelso/natural-earth-vector): public domain. Only the outlines are kept, as
  `{"rings": [[[longitude, latitude], …], …]}` with one decimal. It replaced on 2026-12-26 a file of unknown origin. The copies in `design/` were
  replaced on 2026-12-31; the old file is still in the git history.
- The agent on a client's server uses only Python itself.

## How to do it again

Look for problems, with [pip-audit](https://pypi.org/project/pip-audit/) (it also asks OSV):

```sh
uvx pip-audit --require-hashes --disable-pip -s osv -r server/requirements.txt
```

Change a version: edit `requirements-direct.txt`, then

```sh
cd server
uv pip compile --no-header --no-annotate --only-binary :all: --generate-hashes --python-version 3.12 \
    --python-platform x86_64-unknown-linux-gnu requirements-direct.txt -o new.txt
```

Put `new.txt` in place of the lines under the comment in `requirements.txt`. For the tests: `requirements-test.txt` holds the lines that
appear in addition when pytest and pytest-asyncio are added. Do the same with `--python-version 3.11` and `aarch64-unknown-linux-gnu`: the
result must be the same file, as on 2026-12-25. Then make a new `.venv` and run all tests; `test_deploy.py` compares the files with `.venv`.
