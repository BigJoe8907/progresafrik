# -*- coding: utf-8 -*-
"""Per-field diff entries linked to one nc.audit.log row."""
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class NcAuditFieldChange(models.Model):
    _name = 'nc.audit.field.change'
    _description = 'NC Audit — Field Change'
    _order = 'create_date desc, id desc'
    _rec_name = 'field_label'

    audit_log_id = fields.Many2one(
        'nc.audit.log', required=True, ondelete='cascade', index=True,
    )
    field_name = fields.Char(required=True, index=True)
    field_label = fields.Char(string='Field')
    field_type = fields.Char()
    old_value = fields.Text()
    new_value = fields.Text()
    # Related to the parent log's create_date so it shows up on the
    # forensic timeline list ordering.
    created_at = fields.Datetime(
        related='audit_log_id.create_date', store=True, index=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        # Populate field_label / field_type from ir.model.fields when
        # caller did not provide them.
        IrModelField = self.env['ir.model.fields'].sudo()
        for vals in vals_list:
            if vals.get('field_label') and vals.get('field_type'):
                continue
            log_id = vals.get('audit_log_id')
            field_name = vals.get('field_name')
            if not log_id or not field_name:
                continue
            try:
                log = self.env['nc.audit.log'].sudo().browse(log_id)
                model_name = log.model_name
                if not model_name:
                    continue
                ir_field = IrModelField.search([
                    ('model', '=', model_name),
                    ('name', '=', field_name),
                ], limit=1)
                if ir_field:
                    if not vals.get('field_label'):
                        vals['field_label'] = ir_field.field_description or field_name
                    if not vals.get('field_type'):
                        vals['field_type'] = ir_field.ttype or ''
            except Exception:
                _logger.debug(
                    'NC Audit field-change label lookup failed',
                    exc_info=True,
                )
        return super().create(vals_list)
