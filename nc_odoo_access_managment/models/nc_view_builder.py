# -*- coding: utf-8 -*-
"""NC View Builder — generation engine.

This abstract model owns *every* runtime side-effect that turns a pack of
declarative rules into actual Odoo artefacts:

* generated ``ir.ui.view`` records (field, button, model, filter rules),
* generated ``ir.rule`` records (domain rules).

Design properties:

* **Idempotent.** Calling ``_rebuild_*`` twice on the same pack produces
  the same artefacts (no duplication).  Each generated record is keyed by
  a stable ``key`` field so we can ``search_or_create``.
* **Self-cleaning.** Removing a rule or pack drops all artefacts it
  produced.  No orphans.
* **Defensive.** Builder methods log and swallow errors instead of
  breaking the pack write — a broken view doesn't bring the system down.
"""
import logging
from lxml import etree

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


# Marker prefix for every artefact we generate.  Used in cleanup queries.
NC_KEY_PREFIX = 'nc_generated.'


class NcViewBuilder(models.AbstractModel):
    _name = 'nc.view.builder'
    _description = 'NC Access Pack — View Generation Engine'

    # ------------------------------------------------------------------
    # Public orchestration
    # ------------------------------------------------------------------
    @api.model
    def _rebuild_all(self, packs):
        """Regenerate every artefact for the given packs."""
        if not packs:
            return
        self._rebuild_field_views(packs)
        self._rebuild_button_views(packs)
        self._rebuild_filter_views(packs)
        self._rebuild_model_views(packs)
        self._rebuild_domain_rules(packs)
        # Menus and toolbar actions need no artefacts — they're handled at
        # runtime by the ir.ui.menu override and the JS patch.
        _logger.info('NC View Builder: rebuild complete for %d pack(s)', len(packs))

    @api.model
    def _cleanup_generated(self, packs):
        """Drop every artefact owned by the given packs."""
        if not packs:
            return
        try:
            views = self.env['ir.ui.view'].sudo().search([
                ('nc_pack_id', 'in', packs.ids),
            ])
            views.unlink()
        except Exception:
            _logger.exception('Cleanup of generated views failed')
        try:
            # See _rebuild_domain_rules — generated rules carry an
            # ``NC_GEN/<pack_id>/`` name prefix (we can't store a FK on
            # ir.rule in V19).
            prefixes = ['NC_GEN/%s/' % pid for pid in packs.ids]
            rules = self.env['ir.rule'].sudo()
            for prefix in prefixes:
                rules |= rules.search([('name', '=like', prefix + '%')])
            rules.unlink()
        except Exception:
            _logger.exception('Cleanup of generated ir.rule failed')

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _get_default_view(self, model_name, view_type):
        """Return the default ``ir.ui.view`` of the given type for a model.

        Falls back to None if the model has no view of that type — that
        usually means the model has no UI, and we silently skip rebuilds.
        """
        IrUiView = self.env['ir.ui.view'].sudo()
        view = IrUiView.search([
            ('model', '=', model_name),
            ('type', '=', view_type),
            ('mode', '=', 'primary'),
        ], order='priority asc, id asc', limit=1)
        return view or None

    def _pack_groups(self, pack):
        """Return the res.groups records associated with a pack.

        Generated views target these groups so that *only* members of the
        pack see them.
        """
        return pack.profile_ids.mapped('group_id')

    def _ensure_group_xmlid(self, group):
        """Return ``module.xmlid`` for a res.groups record, creating an
        ``ir.model.data`` row if none exists.

        V19 forbids ``group_ids`` on inherited views, so we restrict access
        via the ``groups="..."`` attribute on individual XML elements — and
        that attribute only understands xmlids (not database ids).
        """
        if not group:
            return None
        IMD = self.env['ir.model.data'].sudo()
        existing = IMD.search([
            ('model', '=', 'res.groups'),
            ('res_id', '=', group.id),
            ('module', '=', 'nc_odoo_access_managment'),
        ], limit=1)
        if existing:
            return '%s.%s' % (existing.module, existing.name)
        new_name = 'nc_profile_group_%d' % group.id
        IMD.create({
            'name': new_name,
            'module': 'nc_odoo_access_managment',
            'model': 'res.groups',
            'res_id': group.id,
            'noupdate': True,
        })
        return 'nc_odoo_access_managment.%s' % new_name

    def _pack_blocking_groups_str(self, pack):
        """Build the negative-groups attribute value for a pack.

        Returns a string like ``"!mod.grp_a,!mod.grp_b"`` suitable to be
        assigned to the ``groups`` attribute on a view element.  An element
        with such an attribute is HIDDEN from users in any of those groups
        — exactly the restriction semantics we want for a pack.

        Returns ``None`` if the pack has no profiles (nothing to restrict).
        """
        xmlids = []
        for profile in pack.profile_ids:
            xid = self._ensure_group_xmlid(profile.group_id)
            if xid:
                xmlids.append('!%s' % xid)
        return ','.join(xmlids) if xmlids else None

    def _resolve_combined_tree(self, model_name, view_type):
        """Return the lxml tree of a model's fully-combined arch, or None.

        V19 is strict: an ``<xpath>`` in a generated inherited view that
        matches *no* node makes the whole target model un-openable (the
        error surfaces at render time, not at view-creation time, so it
        cannot be caught in ``_make_view``).  We therefore introspect the
        resolved arch up-front and only emit XPaths for elements that
        actually exist.
        """
        base_view = self._get_default_view(model_name, view_type)
        if not base_view:
            return None
        try:
            arch = base_view._get_combined_arch()
            if isinstance(arch, str):
                return etree.fromstring(arch)
            return arch
        except Exception:
            _logger.exception(
                'NC View Builder: could not resolve combined arch for %s/%s',
                model_name, view_type,
            )
            return None

    def _make_view(self, pack, key_suffix, model_name, view_type, arch_xml, name=None):
        """Create or update a single generated view.

        :param pack: parent ``nc.access.pack`` record (one-and-only-one).
        :param str key_suffix: stable suffix that uniquely identifies the
            view across rebuilds.  Joined with :data:`NC_KEY_PREFIX` and
            the pack id to form ``key``.
        :param str model_name: target model the view inherits from.
        :param str view_type: ``form`` / ``list`` / ``search`` / ``kanban``.
        :param str arch_xml: full XML arch (must be valid).
        :param str name: human-readable name.
        :returns: ``ir.ui.view`` record.
        """
        base_view = self._get_default_view(model_name, view_type)
        if not base_view:
            return self.env['ir.ui.view']
        IrUiView = self.env['ir.ui.view'].sudo()
        key = '%spack_%d.%s' % (NC_KEY_PREFIX, pack.id, key_suffix)
        existing = IrUiView.search([('key', '=', key)], limit=1)
        vals = {
            'name': name or 'NC Generated · %s' % key_suffix,
            'type': view_type,
            'model': model_name,
            'mode': 'extension',
            'inherit_id': base_view.id,
            'arch_db': arch_xml,
            'key': key,
            'active': True,
            'nc_pack_id': pack.id,
            'nc_generated': True,
            'priority': 99,
        }
        try:
            if existing:
                existing.write(vals)
                return existing
            return IrUiView.create(vals)
        except Exception as exc:
            # Most common cause in V19: an XPath in the generated arch can't
            # locate a button/field/etc. because the user gave a name that
            # doesn't exist on this model's view.  We don't want one bad
            # rule to break the whole rebuild — log and move on.
            _logger.warning(
                'NC View Builder: skipped generated view (key=%s, model=%s, type=%s): %s',
                key, model_name, view_type, exc,
            )
            return self.env['ir.ui.view']

    def _drop_views(self, pack, key_prefix_for_pack):
        """Remove all views of a given key-prefix family for a pack.

        Called at the start of each rebuild method to wipe stale entries
        before recreating fresh ones.
        """
        IrUiView = self.env['ir.ui.view'].sudo()
        full_prefix = '%spack_%d.%s' % (NC_KEY_PREFIX, pack.id, key_prefix_for_pack)
        old = IrUiView.search([
            ('key', '=like', full_prefix + '%'),
            ('nc_pack_id', '=', pack.id),
        ])
        if old:
            old.unlink()

    # ------------------------------------------------------------------
    # FIELD RULES
    # ------------------------------------------------------------------
    @api.model
    def _rebuild_field_views(self, packs):
        for pack in packs:
            self._drop_views(pack, 'field_')
            if not pack.active:
                continue
            # Group rules by (model, view_type) — we want one generated
            # view per (pack, model, type) combo.
            by_model = {}
            for rule in pack.field_rule_ids:
                if not rule.model_id or not rule.field_ids:
                    continue
                by_model.setdefault(rule.model_id.model, []).append(rule)
            for model_name, rules in by_model.items():
                for view_type in ('form', 'list'):
                    self._build_field_view(pack, model_name, view_type, rules)

    def _build_field_view(self, pack, model_name, view_type, rules):
        """Build a single inherited view for field rules of a model."""
        # Flatten: { field_name: {'hide': bool, 'readonly': bool, 'required': bool} }
        targets = {}
        for rule in rules:
            for f in rule.field_ids:
                state = targets.setdefault(f.name, {})
                if rule.hide:
                    state['hide'] = True
                if rule.readonly:
                    state['readonly'] = True
                if rule.required:
                    state['required'] = True
        if not targets:
            return
        root = etree.Element('data')
        for fname, state in targets.items():
            xpath = etree.SubElement(root, 'xpath', expr="//field[@name='%s']" % fname, position='attributes')
            if state.get('hide'):
                attr = etree.SubElement(xpath, 'attribute', name='invisible')
                attr.text = '1'
                attr = etree.SubElement(xpath, 'attribute', name='column_invisible')
                attr.text = '1'
            if state.get('readonly'):
                attr = etree.SubElement(xpath, 'attribute', name='readonly')
                attr.text = '1'
            if state.get('required') and view_type == 'form':
                attr = etree.SubElement(xpath, 'attribute', name='required')
                attr.text = '1'
        arch = etree.tostring(root, pretty_print=False).decode()
        self._make_view(
            pack,
            'field_%s_%s' % (model_name.replace('.', '_'), view_type),
            model_name,
            view_type,
            arch,
            name='NC · Field Rules · %s (%s)' % (model_name, view_type),
        )

    # ------------------------------------------------------------------
    # BUTTON / TAB RULES
    # ------------------------------------------------------------------
    @api.model
    def _rebuild_button_views(self, packs):
        for pack in packs:
            self._drop_views(pack, 'button_')
            if not pack.active:
                continue
            by_model = {}
            for rule in pack.button_rule_ids:
                if not rule.model_id:
                    continue
                by_model.setdefault(rule.model_id.model, []).append(rule)
            for model_name, rules in by_model.items():
                self._build_button_view(pack, model_name, rules, view_type='form')
                # Kanban-button hiding requires kanban-view inheritance.
                if any(r.hide_kanban_buttons for r in rules):
                    self._build_kanban_button_view(pack, model_name, rules)

    def _build_button_view(self, pack, model_name, rules, view_type='form'):
        buttons, pages = set(), set()
        for rule in rules:
            buttons.update(rule._all_button_names())
            pages.update(rule._all_tab_names())
        if not buttons and not pages:
            return
        blocking = self._pack_blocking_groups_str(pack)
        if not blocking:
            return  # No profiles in pack → nothing to restrict.
        # V19: skip any button/page name absent from the target view — an
        # unmatched XPath breaks the whole model at render time.
        tree = self._resolve_combined_tree(model_name, view_type)
        if tree is None:
            return
        existing_buttons = {b.get('name') for b in tree.iter('button') if b.get('name')}
        existing_pages = {p.get('name') for p in tree.iter('page') if p.get('name')}
        skipped = (buttons - existing_buttons) | (pages - existing_pages)
        if skipped:
            _logger.warning(
                'NC View Builder: %s — button/tab names absent from the %s '
                'view, skipped: %s', model_name, view_type, ', '.join(sorted(skipped)),
            )
        buttons &= existing_buttons
        pages &= existing_pages
        if not buttons and not pages:
            return
        root = etree.Element('data')
        # V19: hide via groups="!xmlid_a,!xmlid_b" — only users NOT in any
        # of the pack's profile groups will see the element.
        for bname in buttons:
            xp = etree.SubElement(root, 'xpath', expr="//button[@name='%s']" % bname, position='attributes')
            attr = etree.SubElement(xp, 'attribute', name='groups')
            attr.text = blocking
        for pname in pages:
            xp = etree.SubElement(root, 'xpath', expr="//page[@name='%s']" % pname, position='attributes')
            attr = etree.SubElement(xp, 'attribute', name='groups')
            attr.text = blocking
        arch = etree.tostring(root, pretty_print=False).decode()
        self._make_view(
            pack,
            'button_%s_%s' % (model_name.replace('.', '_'), view_type),
            model_name,
            view_type,
            arch,
            name='NC · Buttons & Tabs · %s' % model_name,
        )

    def _build_kanban_button_view(self, pack, model_name, rules):
        """Hide named buttons in the kanban view.

        V19: the old ``<xpath expr="//button">`` blanket selector breaks
        every model whose kanban view has no <button> at all (the error
        surfaces when the model is opened, not when the view is created).
        We now target each *named* button individually and skip entirely
        when the kanban view has none.
        """
        blocking = self._pack_blocking_groups_str(pack)
        if not blocking:
            return
        tree = self._resolve_combined_tree(model_name, 'kanban')
        if tree is None:
            return
        kanban_buttons = {b.get('name') for b in tree.iter('button') if b.get('name')}
        if not kanban_buttons:
            _logger.info(
                'NC View Builder: kanban view of %s has no named buttons — '
                'nothing to hide.', model_name,
            )
            return
        root = etree.Element('data')
        for bname in kanban_buttons:
            xp = etree.SubElement(root, 'xpath', expr="//button[@name='%s']" % bname, position='attributes')
            attr = etree.SubElement(xp, 'attribute', name='groups')
            attr.text = blocking
        arch = etree.tostring(root, pretty_print=False).decode()
        self._make_view(
            pack,
            'button_%s_kanban' % model_name.replace('.', '_'),
            model_name,
            'kanban',
            arch,
            name='NC · Kanban Buttons · %s' % model_name,
        )

    # ------------------------------------------------------------------
    # FILTER RULES
    # ------------------------------------------------------------------
    @api.model
    def _rebuild_filter_views(self, packs):
        for pack in packs:
            self._drop_views(pack, 'filter_')
            if not pack.active:
                continue
            by_model = {}
            for rule in pack.filter_rule_ids:
                if not rule.model_id:
                    continue
                by_model.setdefault(rule.model_id.model, []).append(rule)
            for model_name, rules in by_model.items():
                self._build_filter_view(pack, model_name, rules)

    def _build_filter_view(self, pack, model_name, rules):
        filters, groupbys = set(), set()
        for rule in rules:
            for n in rule._names_list(rule.filter_names):
                filters.add(n)
            for n in rule._names_list(rule.groupby_names):
                groupbys.add(n)
        if not filters and not groupbys:
            return
        root = etree.Element('data')
        for fname in filters | groupbys:
            xp = etree.SubElement(root, 'xpath', expr="//filter[@name='%s']" % fname, position='attributes')
            attr = etree.SubElement(xp, 'attribute', name='invisible')
            attr.text = '1'
        arch = etree.tostring(root, pretty_print=False).decode()
        self._make_view(
            pack,
            'filter_%s_search' % model_name.replace('.', '_'),
            model_name,
            'search',
            arch,
            name='NC · Search Filters · %s' % model_name,
        )

    # ------------------------------------------------------------------
    # MODEL CRUD RULES
    # ------------------------------------------------------------------
    @api.model
    def _rebuild_model_views(self, packs):
        """Model-CRUD rules generate NO views any more — cleanup only.

        The old approach (root ``create="false"`` attributes on an
        inherited view) had two fatal flaws:

        1. it extended ONE primary view, while models like account.move
           have a dozen primary views per type — the action the user
           actually opens rarely showed the restriction;
        2. root attributes can't be group-scoped, so the restriction
           applied to EVERY user, not just the pack's.

        Enforcement now lives in the RPC gate (controllers/dataset.py —
        web_save/unlink/copy/...) and per-user button hiding in the JS
        patch (static/src/js/model_crud_patch.js) fed by session_info.
        """
        for pack in packs:
            self._drop_views(pack, 'model_')

    # ------------------------------------------------------------------
    # DOMAIN RULES
    # ------------------------------------------------------------------
    @api.model
    def _rebuild_domain_rules(self, packs):
        """Generate / update an ``ir.rule`` for each ``nc.pack.domain.rule``.

        V19 NOTE: we cannot store an ``nc_pack_id`` Many2one on ``ir.rule``
        (adding fields to ``ir.rule`` triggers an internal V19 quirk where
        ``_search`` builds a list-typed security domain that then chokes on
        ``optimize_full``).  We tag generated rules by the ``name`` prefix
        ``NC_GEN/<pack_id>/`` instead — stable enough for cleanup queries.
        """
        IrRule = self.env['ir.rule'].sudo()
        for pack in packs:
            name_prefix = 'NC_GEN/%s/' % pack.id
            # Drop orphaned rules first (no longer referenced by any nc_rule).
            old_rules = IrRule.search([('name', '=like', name_prefix + '%')])
            kept = self.env['ir.rule']
            for nc_rule in pack.domain_rule_ids:
                if not nc_rule.active or not nc_rule.model_id:
                    if nc_rule.rule_id:
                        nc_rule.rule_id.unlink()
                        nc_rule.rule_id = False
                    continue
                groups = self._pack_groups(pack)
                vals = {
                    'name': '%s%s · %s' % (name_prefix, pack.name, nc_rule.name),
                    'model_id': nc_rule.model_id.id,
                    'domain_force': nc_rule.domain or '[]',
                    'perm_read': nc_rule.perm_read,
                    'perm_write': nc_rule.perm_write,
                    'perm_create': nc_rule.perm_create,
                    'perm_unlink': nc_rule.perm_unlink,
                    'groups': [(6, 0, groups.ids)],
                    'active': True,
                }
                if nc_rule.rule_id:
                    nc_rule.rule_id.write(vals)
                    kept |= nc_rule.rule_id
                else:
                    new_rule = IrRule.create(vals)
                    nc_rule.rule_id = new_rule.id
                    kept |= new_rule
            # Anything left in old_rules but not in kept is stale.
            stale = old_rules - kept
            if stale:
                stale.unlink()
