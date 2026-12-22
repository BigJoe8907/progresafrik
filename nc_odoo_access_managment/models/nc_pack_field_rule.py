# -*- coding: utf-8 -*-
"""Field-level rule.

For a given model, hide / make readonly / make required a set of fields.
The view builder transforms these flags into inherited ``ir.ui.view``
records that target the model's default form / list view.
"""
import logging
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class NcPackFieldRule(models.Model):
    _name = 'nc.pack.field.rule'
    _description = 'NC Pack — Field Rule'
    _order = 'pack_id, model_id'

    pack_id = fields.Many2one(
        'nc.access.pack', required=True, ondelete='cascade', index=True,
    )
    active = fields.Boolean(related='pack_id.active', store=True, index=True)

    model_id = fields.Many2one(
        'ir.model', required=True, ondelete='cascade', string='Model',
    )
    model_name = fields.Char(related='model_id.model', store=True, string='Technical Name')
    field_ids = fields.Many2many(
        'ir.model.fields',
        'nc_field_rule_field_rel',
        'rule_id',
        'field_id',
        string='Fields',
        domain="[('model_id', '=', model_id)]",
        required=True,
    )
    hide = fields.Boolean(string='Hide')
    readonly = fields.Boolean(string='Read-Only')
    required = fields.Boolean(string='Required')

    note = fields.Char(string='Note')

    @api.constrains('hide', 'readonly', 'required')
    def _check_mode(self):
        for rec in self:
            if not (rec.hide or rec.readonly or rec.required):
                raise ValidationError(
                    _('Field rule "%s" must enable at least one mode '
                      '(hide / readonly / required).') % (rec.display_name or rec.id)
                )

    @api.depends('model_id', 'field_ids')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s · %d field(s)' % (
                rec.model_id.name or '?', len(rec.field_ids),
            )

    @api.model_create_multi
    def create(self, vals_list):
        rules = super().create(vals_list)
        self._maybe_rebuild(rules)
        return rules

    def write(self, vals):
        result = super().write(vals)
        self._maybe_rebuild(self)
        return result

    def unlink(self):
        packs = self.mapped('pack_id')
        result = super().unlink()
        if packs:
            try:
                self.env['nc.view.builder']._rebuild_field_views(packs)
            except Exception:
                _logger.exception('Field rule cleanup failed')
        return result

    def _maybe_rebuild(self, rules):
        packs = rules.mapped('pack_id')
        if not packs:
            return
        try:
            self.env['nc.view.builder']._rebuild_field_views(packs)
        except Exception:
            _logger.exception('Field rule rebuild failed')
