# NC Access Audit Plus

Companion module to `nc_odoo_access_managment` that adds:

## Field-level diff

Every `nc.audit.log` entry now carries a one-to-many of
`nc.audit.field.change` rows — one per modified field — with:

* `field_name` / `field_label` / `field_type`
* `old_value` (textually-serialised)
* `new_value` (textually-serialised)

Binary and image fields are stored as `<binary>`. Collections are
JSON-serialised and truncated at 4 KB to keep the audit table sane.

## Forensic timeline

Press the `Forensic Timeline` button at the top of any audit entry to
see every other entry on the *same record* — grouped by operation.

Public RPC:
`nc.audit.log.action_open_forensic_timeline_for(model_name, res_id)`.

## How the diff is captured

We override `models.AbstractModel('base').write()` and `.create()` to:

1. Check the audited-models config parameter.
2. Snapshot the pre-write values of the keys in `vals`.
3. Delegate to `super().write(vals)`.
4. Emit one `_record(...)` per record with `{'old': {...}, 'new': {...}}`.

The hook is wrapped in try/except at every layer: a buggy audit must
never break a legitimate user action.

A short blocklist of system models (`mail.message`, `bus.bus`, `ir.*`,
`nc.audit.log` itself, etc.) is hard-coded to avoid infinite recursion
and noise.

## V19 quirks accounted for

* No `attrs="..."` — direct `invisible="<expr>"` on view buttons
* `<tree>` replaced with `<list>` everywhere
* `@api.model_create_multi` on every `create()` override
* `ondelete='cascade'` on the M2O back-reference; `required=True` is OK
  here because cascade is consistent (field changes do not outlive
  their parent log)
