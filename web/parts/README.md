# Parts of the page

Each file exports one function: `export default kit => ({...})`. app.js calls it once. Everything in the result is optional:

- `sections`: `{key: [icon, title_es, title_en, subtitle_es, subtitle_en]}` adds an entry to the menu.
- `pages`: `{key: () => html}` the page of that entry.
- `cards`: `{key: () => html}` html added at the end of any page, for example `ajustes` (settings) or `guia`.
- `ticket(t)`, `incident(c)`: html inside the window of one ticket or one breach case.
- `top(key)`: html above any page, for a notice.
- `onOpen(key)`: a page was opened; load what it needs, then `kit.render()`.
- `onClick(event, q)`: `q(selector)` is `event.target.closest(selector)`. Return true if it was yours. Called before app.js looks.
- `onChange(element)`: a field changed. Return true if it was yours.
- `onInput(element)`: somebody types in a field. Return true if it was yours.
- `onSubmit(form)`: the same for forms (give the form an id of your own).

`kit`: `L(es, en)`, `esc` (for every value that comes from outside), `api(path, body)` (POST with a body, GET without), `state()` (the last
`/api/state`, with `state().<feature>` from the module's `state()` on the server), `toast`, `fail`, `after(promise, message)`, `dialog(title, html)`,
`closeDialog`, `render`, `refresh`, `go(key)`, `F(id, label, type, more)`, `PW()` and `CODE()` (fields `acPw`, `acCode`), `w(table, key)`, `pill`, `who`,
`date`, `ago`, `stat`, `frow`, `empty`, `RULE`, `SEV`, `download`, `lang()`, `$`, `$$`.

The pages show both in the classic dashboard and in the windows of the new interface (web/os/desk.js; in the Equipo window as tabs): find elements by id, never by the container of the classic one.

No inline scripts or `onclick`: the page's security policy blocks them.
