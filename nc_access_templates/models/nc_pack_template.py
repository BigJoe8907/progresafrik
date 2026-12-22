# -*- coding: utf-8 -*-
"""NC Access Pack Templates.

A template is a pre-built definition of an access pack.  Admin clicks
"Apply Template" and the template is materialized into a real
``nc.access.pack`` (with all its rules).
"""
import logging
from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class NcAccessPackTemplate(models.Model):
    _name = 'nc.access.pack.template'
    _description = 'NC Access Pack Template'
    _order = 'severity desc, name'

    name = fields.Char(required=True)
    description = fields.Text()
    icon = fields.Char(default='fa-shield', help='Font Awesome icon name.')
    severity = fields.Selection(
        [
            ('low', 'Low'),
            ('medium', 'Medium'),
            ('high', 'High'),
        ],
        default='medium',
        required=True,
    )
    active = fields.Boolean(default=True)

    # Coarse toggles mirroring nc.access.pack
    readonly_system = fields.Boolean(string='System-wide Read-Only')
    hide_chatter = fields.Boolean(string='Hide Chatter')
    disable_dev_mode = fields.Boolean(string='Disable Developer Mode')

    # Rule lines
    template_menu_rule_ids = fields.One2many(
        'nc.access.pack.template.menu.rule', 'template_id',
        string='Menu Rules',
    )
    template_field_rule_ids = fields.One2many(
        'nc.access.pack.template.field.rule', 'template_id',
        string='Field Rules',
    )
    template_button_rule_ids = fields.One2many(
        'nc.access.pack.template.button.rule', 'template_id',
        string='Button Rules',
    )
    template_model_rule_ids = fields.One2many(
        'nc.access.pack.template.model.rule', 'template_id',
        string='Model Rules',
    )

    # ------------------------------------------------------------------
    # Apply
    # ------------------------------------------------------------------
    def action_apply(self):
        """Clone this template into a real ``nc.access.pack``."""
        self.ensure_one()
        Pack = self.env['nc.access.pack'].sudo()
        new_pack = Pack.create({
            'name': _('%s (from template)') % self.name,
            'description': self.description or '',
            'readonly_system': self.readonly_system,
            'hide_chatter': self.hide_chatter,
            'disable_dev_mode': self.disable_dev_mode,
        })
        MenuRule = self.env['nc.pack.menu.rule'].sudo()
        for tmpl in self.template_menu_rule_ids:
            if tmpl.menu_ids:
                MenuRule.create({
                    'pack_id': new_pack.id,
                    'menu_ids': [(6, 0, tmpl.menu_ids.ids)],
                    'note': tmpl.note or '',
                })
        FieldRule = self.env['nc.pack.field.rule'].sudo()
        for tmpl in self.template_field_rule_ids:
            if tmpl.model_id and tmpl.field_ids:
                FieldRule.create({
                    'pack_id': new_pack.id,
                    'model_id': tmpl.model_id.id,
                    'field_ids': [(6, 0, tmpl.field_ids.ids)],
                    'hide': tmpl.hide,
                    'readonly': tmpl.readonly,
                    'required': tmpl.required,
                    'note': tmpl.note or '',
                })
        ButtonRule = self.env['nc.pack.button.rule'].sudo()
        for tmpl in self.template_button_rule_ids:
            if tmpl.model_id:
                ButtonRule.create({
                    'pack_id': new_pack.id,
                    'model_id': tmpl.model_id.id,
                    'button_names': tmpl.button_names or '',
                    'tab_names': tmpl.tab_names or '',
                    'note': tmpl.note or '',
                })
        ModelRule = self.env['nc.pack.model.rule'].sudo()
        for tmpl in self.template_model_rule_ids:
            if tmpl.model_id:
                ModelRule.create({
                    'pack_id': new_pack.id,
                    'model_id': tmpl.model_id.id,
                    'hide_create': tmpl.hide_create,
                    'hide_edit': tmpl.hide_edit,
                    'hide_delete': tmpl.hide_delete,
                    'hide_duplicate': tmpl.hide_duplicate,
                    'hide_archive': tmpl.hide_archive,
                    'hide_export': tmpl.hide_export,
                    'model_readonly': tmpl.model_readonly,
                    'note': tmpl.note or '',
                })
        return {
            'type': 'ir.actions.act_window',
            'name': _('Access Pack'),
            'res_model': 'nc.access.pack',
            'res_id': new_pack.id,
            'view_mode': 'form',
            'target': 'current',
        }


class NcAccessPackTemplateMenuRule(models.Model):
    _name = 'nc.access.pack.template.menu.rule'
    _description = 'NC Access Pack Template - Menu Rule'
    _order = 'template_id'

    template_id = fields.Many2one(
        'nc.access.pack.template', required=True, ondelete='cascade', index=True,
    )
    menu_ids = fields.Many2many(
        'ir.ui.menu',
        'nc_tmpl_menu_rule_menu_rel',
        'rule_id',
        'menu_id',
        string='Menus to Hide',
    )
    note = fields.Char()


class NcAccessPackTemplateFieldRule(models.Model):
    _name = 'nc.access.pack.template.field.rule'
    _description = 'NC Access Pack Template - Field Rule'
    _order = 'template_id, model_id'

    template_id = fields.Many2one(
        'nc.access.pack.template', required=True, ondelete='cascade', index=True,
    )
    model_id = fields.Many2one('ir.model', ondelete='cascade', string='Model')
    field_ids = fields.Many2many(
        'ir.model.fields',
        'nc_tmpl_field_rule_field_rel',
        'rule_id',
        'field_id',
        string='Fields',
        domain="[('model_id', '=', model_id)]",
    )
    hide = fields.Boolean(string='Hide')
    readonly = fields.Boolean(string='Read-Only')
    required = fields.Boolean(string='Required')
    note = fields.Char()


class NcAccessPackTemplateButtonRule(models.Model):
    _name = 'nc.access.pack.template.button.rule'
    _description = 'NC Access Pack Template - Button Rule'
    _order = 'template_id, model_id'

    template_id = fields.Many2one(
        'nc.access.pack.template', required=True, ondelete='cascade', index=True,
    )
    model_id = fields.Many2one('ir.model', ondelete='cascade', string='Model')
    button_names = fields.Char(
        string='Button Names',
        help='Comma-separated list of @name values for <button> tags to hide.',
    )
    tab_names = fields.Char(
        string='Tab/Page Names',
        help='Comma-separated list of @name values for <page> tags to hide.',
    )
    note = fields.Char()


class NcAccessPackTemplateModelRule(models.Model):
    _name = 'nc.access.pack.template.model.rule'
    _description = 'NC Access Pack Template - Model Rule'
    _order = 'template_id, model_id'

    template_id = fields.Many2one(
        'nc.access.pack.template', required=True, ondelete='cascade', index=True,
    )
    model_id = fields.Many2one('ir.model', ondelete='cascade', string='Model')
    hide_create = fields.Boolean()
    hide_edit = fields.Boolean()
    hide_delete = fields.Boolean()
    hide_duplicate = fields.Boolean()
    hide_archive = fields.Boolean()
    hide_export = fields.Boolean()
    model_readonly = fields.Boolean()
    note = fields.Char()
