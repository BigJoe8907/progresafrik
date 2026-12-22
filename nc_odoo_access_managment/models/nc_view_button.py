# -*- coding: utf-8 -*-
"""Catalog of buttons & tabs discovered on a model's views.

Lets admins *pick* the element to hide instead of typing technical
``@name`` values by hand.  Entries are (re)generated on demand by
:meth:`_scan_model`, which introspects the model's combined form / list /
kanban arches through ``nc.view.builder._resolve_combined_tree`` — the
same resolver the builder uses, so anything listed here is guaranteed to
pass the builder's existence check.
"""
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class NcViewButton(models.Model):
    _name = 'nc.view.button'
    _description = 'NC View Button / Tab Catalog'
    _order = 'model_id, kind, label'

    model_id = fields.Many2one(
        'ir.model', required=True, ondelete='cascade', index=True,
        string='Model',
    )
    model_name = fields.Char(
        related='model_id.model', store=True, string='Technical Model',
    )
    name = fields.Char(
        string='Technical Name', required=True,
        help='The @name attribute of the <button>/<page> element.',
    )
    label = fields.Char(
        string='Label',
        help='Human-readable label (the string attribute on the view '
             'element), falls back to the technical name.',
    )
    kind = fields.Selection([
        ('button', 'Button'),
        ('page', 'Tab / Page'),
    ], required=True, default='button', index=True)
    view_types = fields.Char(
        string='Found In',
        help='Comma-separated view types where the element appears '
             '(form, list, kanban).',
    )

    _sql_constraints = [
        ('uniq_model_name_kind',
         'unique(model_id, name, kind)',
         'This view element is already catalogued for this model.'),
    ]

    @api.depends('label', 'name', 'kind')
    def _compute_display_name(self):
        for rec in self:
            if rec.label and rec.label != rec.name:
                rec.display_name = '%s (%s)' % (rec.label, rec.name)
            else:
                rec.display_name = rec.name or _('New')

    # ------------------------------------------------------------------
    # Scan
    # ------------------------------------------------------------------
    @api.model
    def _scan_model(self, model):
        """(Re)build the catalog for one model and return its entries.

        :param model: an ``ir.model`` record or a technical model name.
        Defensive — returns whatever already exists on any error, so a
        broken view never blocks the rule form.
        """
        try:
            if isinstance(model, str):
                model_rec = self.env['ir.model'].sudo().search(
                    [('model', '=', model)], limit=1)
            else:
                model_rec = model.sudo() if model else None
            if not model_rec:
                return self.browse()

            Builder = self.env['nc.view.builder']
            # (name, kind) -> {'label': str, 'view_types': set}
            found = {}
            for view_type in ('form', 'list', 'kanban'):
                tree = Builder._resolve_combined_tree(model_rec.model, view_type)
                if tree is None:
                    continue
                for node in tree.iter('button'):
                    bname = node.get('name')
                    if not bname:
                        continue
                    entry = found.setdefault(
                        (bname, 'button'), {'label': '', 'view_types': set()})
                    entry['view_types'].add(view_type)
                    if not entry['label']:
                        entry['label'] = (
                            node.get('string') or node.get('help') or ''
                        )
                if view_type == 'form':
                    for node in tree.iter('page'):
                        pname = node.get('name')
                        if not pname:
                            continue
                        entry = found.setdefault(
                            (pname, 'page'), {'label': '', 'view_types': set()})
                        entry['view_types'].add(view_type)
                        if not entry['label']:
                            entry['label'] = node.get('string') or ''

            existing = self.sudo().search([('model_id', '=', model_rec.id)])
            by_key = {(r.name, r.kind): r for r in existing}
            for (name, kind), info in found.items():
                vals = {
                    'label': info['label'] or name,
                    'view_types': ', '.join(sorted(info['view_types'])),
                }
                rec = by_key.pop((name, kind), None)
                if rec:
                    if rec.label != vals['label'] or rec.view_types != vals['view_types']:
                        rec.write(vals)
                else:
                    self.sudo().create({
                        'model_id': model_rec.id,
                        'name': name,
                        'kind': kind,
                        **vals,
                    })
            # Prune stale entries that no rule references any more.
            stale = self.sudo().browse([r.id for r in by_key.values()])
            if stale:
                Rule = self.env['nc.pack.button.rule'].sudo()
                keep = (
                    Rule.search([('button_ids', 'in', stale.ids)]).mapped('button_ids')
                    | Rule.search([('tab_ids', 'in', stale.ids)]).mapped('tab_ids')
                )
                (stale - keep).unlink()
            return self.sudo().search([('model_id', '=', model_rec.id)])
        except Exception:
            _logger.exception('NC View Button: scan failed')
            return self.browse()
