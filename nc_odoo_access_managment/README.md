# NC Odoo Access Management

Centralized access-rights manager for Odoo 19 Enterprise — a clean,
V19-native rewrite (no monkey-patching, no jQuery, no deprecated APIs).

## Features

- **User Profiles** — wrap `res.groups` with extra metadata (users,
  activation dates, colour) for reusable permission bundles.
- **Access Packs** — combine profiles, restrictions and companies into a
  single applicable bundle.
- **Hide menus / fields / buttons / tabs / filters / group-bys / toolbar
  actions** — declarative rules, materialised by an idempotent view-builder
  service.  Buttons and tabs are *picked from a list* discovered by
  scanning the model's views (`nc.view.button` catalog, refreshed when
  the model is selected); free-text technical names remain available as
  a fallback.
- **Field flags** — hide / readonly / required, per model / field.
- **Model-level CRUD** — block create / edit / delete / duplicate / export /
  archive / document upload, or mark the whole model read-only.  Enforced
  server-side at *RPC* level (including `web_save`, the V17+ form-save
  entry point) and per-user in the UI (session flags + JS patch on the
  view controllers).
- **Domain rules** — generate `ir.rule` records on the fly.
- **Multi-company** — every pack lists `company_ids`; restrictions only
  apply when one of these companies is active.
- **Password expiration** — N-day policy with D-7 / D-1 / D-0 email
  reminders and a daily cron.
- **Session activity** — log every login / logout with duration and IP;
  admin can force-logout from the UI (enforced on the session's next
  request via `ir.http`).
- **Audit log** — pick which models to audit; create / write / unlink
  on those models produce log entries.  An optional global switch audits
  every non-technical model (full coverage requires
  `nc_access_audit_plus`).
- **Hide chatter / disable developer mode** — coarse per-pack toggles;
  chatter is hidden via a `session_info` flag + frontend CSS, developer
  mode is stripped from the session on every request.
- **Password minimum length** — enforced whenever a password is set or
  changed (`0` disables the check).
- **Force login (impersonate)** — admin button on a user record; the
  original admin uid is stashed in the session for revert.

## Architectural choices

- View restrictions are materialised as **generated `ir.ui.view`
  records** (not runtime `get_view` patches).  See `nc.view.builder`.
- Menus are hidden by overriding `ir.ui.menu._visible_menu_ids`, which
  is both performant (cached) and minimally invasive.
- Toolbar actions are filtered at render time by an Owl-3 `patch()` on
  `ActionMenus` — see `static/src/js/action_menu_patch.js`.
- RPC-level CRUD checks live in `controllers/dataset.py`, overriding
  `DataSet.call_kw` for defense in depth.
- Request-level enforcement (force-logout, developer-mode stripping,
  `session_info` pack flags) lives in `models/ir_http.py`, hooked on
  `ir.http._authenticate`.

## Install

1. Drop the folder under your Odoo `addons` path.
2. Update apps list.
3. Install **NC Odoo Access Management**.

## License

LGPL-3.
