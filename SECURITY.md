# Security

my-todo keeps your tasks in a local SQLite database. The CLI and terminal UIs need no network
access; the web UI and its JSON API are the parts to secure.

## How the app limits risk

- **Listening:** `todo web` binds to `127.0.0.1` by default and refuses any other address unless
  `TODO_WEB_ALLOWED_EMAIL` is set.
- **Web authentication:** the app has no login of its own. Put it behind an authenticating proxy
  such as Cloudflare Access; with `TODO_WEB_ALLOWED_EMAIL` set, every page request must carry the
  `Cf-Access-Authenticated-User-Email` header with that address. Configure the proxy *before*
  exposing the app: without it, a client could send that header itself.
- **Cross-site requests:** POSTs whose `Origin` names another host are rejected.
- **API:** `/todo/api` is off unless a bearer token is configured (`TODO_WEB_API_TOKEN_FILE`). The
  token is compared in constant time. It never unlocks the web pages, and the email header never
  unlocks the API. Behind Cloudflare Access, give agents a service token as well.
- **Rendering:** task notes are rendered as Markdown with raw HTML escaped; `javascript:` and
  `data:` links are dropped; task links must be `http(s)`.
- **Integrations:** the external time tracker, Telegram and Google Calendar are off until you
  configure them; their requests are best effort and time out after a few seconds.

## Keeping your data private

- Keep personal settings and secrets in `~/.config/my-todo/config.env` and token files with mode
  600, never in the repository.
- The database (`~/.local/share/my-todo/todo.db`, or `TODO_DB`) holds all your tasks, history and
  reports; back it up and keep it out of shared folders.
- Use HTTPS whenever the web UI is reachable beyond your own machine.

## Reporting a vulnerability

Please report security issues privately through GitHub's "Report a vulnerability" (Security
advisories) on this repository rather than opening a public issue.
