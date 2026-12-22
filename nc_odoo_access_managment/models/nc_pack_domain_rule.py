# -*- coding: utf-8 -*-
"""Dynamic record rule (domain access)."""
import logging
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import safe_eval

_logger = logging.getLogger(__name__)


class NcPackDomainRule(models.Model):
    _name = 'nc.pack.domain.rule'
    _description = 'NC Pack — Domain Rule'
    _order = 'pack_id, model_id'

    pack_id = fields.Many2one(
        'nc.access.pack', required=True, ondelete='cascade', index=True,
    )
    active = fields.Boolean(related='pack_id.active', store=True, index=True)
    model_id = fields.Many2one(
        'ir.model', required=True, ondelete='cascade', string='Model',
    )
    model_name = fields.Char(related='model_id.model', store=True, string='Technical Name')

    name = fields.Char(string='Rule Name', required=True, default='NC Domain Rule')
    domain = fields.Char(
        string='Domain',
        required=True,
        default='[]',
        help='Standard Odoo domain expression. The rule applies on top of '
             'any existing access rule, restricting visible records.',
    )
    perm_read = fields.Boolean(string='Apply to Read', default=True)
    perm_write = fields.Boolean(string='Apply to Write', default=True)
    perm_create = fields.Boolean(string='Apply to Create', default=True)
    perm_unlink = fields.Boolean(string='Apply to Delete', default=True)

    rule_id = fields.Many2one(
        'ir.rule',
        string='Generated ir.rule',
        readonly=True,
        ondelete='set null',
    )

    note = fields.Char(string='Note')

    @api.depends('name', 'model_id')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s · %s' % (rec.model_id.name or '?', rec.name or '')

    @api.constrains('domain')
    def _check_domain(self):
        for rec in self:
            try:
                parsed = safe_eval(rec.domain or '[]', {'uid': 1})
                if not isinstance(parsed, list):
                    raise ValueError('domain must be a list')
            except Exception as exc:
                raise ValidationError(
                    _('Invalid domain on rule "%s": %s') % (rec.name, exc)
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
        # Drop the linked ir.rule too.
        to_unlink_rules = self.mapped('rule_id')
        packs = self.mapped('pack_id')
        result = super().unlink()
        if to_unlink_rules:
            try:
                to_unlink_rules.sudo().unlink()
            except Exception:
                _logger.exception('Domain rule: ir.rule cleanup failed')
        if packs:
            try:
                self.env['nc.view.builder']._rebuild_domain_rules(packs)
            except Exception:
                _logger.exception('Domain rule rebuild failed on unlink')
        return result

    def _maybe_rebuild(self, rules):
        packs = rules.mapped('pack_id')
        if not packs:
            return
        try:
            self.env['nc.view.builder']._rebuild_domain_rules(packs)
        except Exception:
            _logger.exception('Domain rule rebuild failed')
