# NC Access Dashboard

Companion module to `nc_odoo_access_managment` providing an Owl 3
client-action dashboard with live KPIs:

* **Users** — active internal user count
* **Packs** — active vs total
* **Profiles** — total defined
* **Sessions** — last 24h
* **Audit · Today / Last 7 Days** — entry volume
* **Passwords expiring soon / expired** — counts
* **Top restricted models** — top 5 by # of active model rules
* **Top audited models** — top 5 by audit-log volume over 30d

Every tile is clickable and opens a pre-filtered list view of the
underlying business data via `action.doAction({...})`.

A 60-second auto-refresh keeps numbers fresh. There is also a manual
**Refresh** button at the top right.

## Architecture

* **Model**: `nc.access.dashboard` (`models.TransientModel`) exposes a
  single `@api.model get_dashboard_data()` RPC method returning a dict
  of all KPIs. Every metric is wrapped in try/except so a missing
  model in a partial install never breaks the whole dashboard.
* **Client action**: tag `nc_access_dashboard` registered against an
  Owl 3 `Component` in `static/src/js/dashboard.js`.
* **Template**: `static/src/xml/dashboard.xml`.
* **Styling**: `static/src/scss/dashboard.scss` (subtle card hover).
* **Menu**: `Access Management > Dashboard` (sequence 1, top of the app).

## V19 quirks accounted for

* Owl 3 component pattern with `static template`, `static props = ["*"]`
* `useService("orm")` / `useService("action")` — modern V19 services
* `action.doAction({...})` (modern form), never `.do_action(...)`
* `view_mode="list,form"`, no `<tree>` anywhere
* `read_group` used for the top-N model lists
* RPC entry point declared `@api.model` so it works with `orm.call`
