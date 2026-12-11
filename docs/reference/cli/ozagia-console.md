# `ozagia-console`

> **Generated file.** Built by `scripts/docs/generate_docs.py` from `src/ozagia/console.py` (ozagia `0.1.5.dev0`). Do not edit by hand: change the source code and regenerate.

Source: `src/ozagia/console.py` (`ozagia-console` entry point).

# `ozagia-console`

serve a loopback-first Ozagia project console

```
usage: ozagia-console [-h] [--root ROOT] [--host HOST] [--port PORT] [--open]
                      [--token TOKEN] [--allow-remote] [--public-read-only]
                      [--runner-proxy IP|HOSTNAME]
                      [--runner-project ID|NAME|ROOT|STATE_DIR]
                      [--project ID|NAME|ROOT[|STATE_DIR]] [--oidc-issuer URL]
                      [--oidc-client-id ID] [--oidc-client-secret-file PATH]
                      [--public-url URL] [--allow-remote-writes]
                      [--auto-decide-interval SECONDS] [--agent-service PATH]
                      [--ui {classic,next}]
```

| option | type | values | default | help |
|---|---|---|---|---|
| `--root` |  |  |  | repository root (default: the current checkout) |
| `--host` |  |  | `127.0.0.1` | bind host (default: 127.0.0.1; loopback only) |
| `--port` | int |  | 0 | bind port (default: 0, an ephemeral port) |
| `--open` |  |  |  | open the token URL in the default browser |
| `--token` |  |  |  | explicit URL-safe token (default: a random token) |
| `--allow-remote` |  |  |  | allow a non-loopback bind; requires --token (not recommended) |
| `--public-read-only` |  |  |  | allow unauthenticated remote reads; all writes remain disabled |
| `--runner-proxy` |  |  |  | grant runner activity to one SSO-enforcing direct proxy peer and hostname |
| `--runner-project` |  |  | [] | register a journal only for authenticated Live Runs, not general project views |
| `--project` |  |  | [] | override projects for this console process (repeatable); STATE_DIR is optional and relative paths are rooted at ROOT |
| `--oidc-issuer` |  |  |  | OpenID Connect issuer, e.g. https://auth.example.org/application/o/ozagia/ |
| `--oidc-client-id` |  |  |  | — |
| `--oidc-client-secret-file` |  |  |  | — |
| `--public-url` |  |  |  | the site's public origin; the redirect URI is <URL>/auth/callback |
| `--allow-remote-writes` |  |  |  | accept writes from signed-in principals on a non-loopback bind (requires --oidc-issuer; roles still apply) |
| `--auto-decide-interval` | int |  |  | let the gate policy decide pending gates whose automatic-v1 conditions hold, checking every SECONDS (at least 15). Off by default. Needs a console that accepts writes: a local token console, or --oidc-issuer with --allow-remote-writes |
| `--agent-service` |  |  |  | the owner's agent service socket. The Run lens uses it on request and never starts it; refused with --public-read-only |
| `--ui` |  |  | `classic` | site served at / (default: classic). 'next' serves the new site built from web/; /classic always serves the classic console |
