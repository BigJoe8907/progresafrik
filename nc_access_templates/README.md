# NC Access Templates & Password Policy

Companion module to `nc_odoo_access_managment` providing two independent features:

## 1. Access Pack Templates

Pre-built `nc.access.pack` definitions admins can instantiate in one click.

Templates ship with sensible defaults for:

* **Read-Only Auditor** — system-wide read-only access
* **Junior Salesperson** — limited Sales role, no Settings access
* **View-Only User** — navigation only, no CRUD on common business models
* **No Export Allowed** — DLP/compliance-friendly, hides export everywhere
* **Intern** — light-touch profile, no chatter / no dev mode

A template carries its own menu/field/button/model CRUD rules. The
`Apply Template` button materialises a real `nc.access.pack` with all
rules copied over so the admin can tweak.

Menu: `Access Management > Configuration > Pack Templates`.

## 2. Password Policy

Centralised password policy enforced on `res.users` create/write.

Configurable from `Settings > NC Access Management > Password Policy (Extended)`:

* Minimum length
* Require uppercase / lowercase / digit / special character
* Password history (block reuse of last N)
* Minimum password age in days (prevent self-service spam-change)

History entries are stored as werkzeug hashes (NOT plaintext) in
`nc.password.history`. An `@api.autovacuum` keeps the table from growing
without bound.

## V19 quirks accounted for

* No `groups_id` — use `group_ids`
* No `category_id` on `res.groups`
* `models.Constraint` not used; sticking with `_sql_constraints`
* All view directives use `invisible="<expr>"`, not legacy `attrs`
* `<tree>` replaced with `<list>` and `view_mode="kanban,list,form"`
* `fields.Datetime.now` (callable) used as default
* `@api.model_create_multi` on every `create()` override
* `self.env.uid` used in place of deprecated `self._uid`
