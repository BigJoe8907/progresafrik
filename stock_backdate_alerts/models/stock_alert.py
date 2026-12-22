# -*- coding: utf-8 -*-
import logging
from odoo import models, fields, api, _

_logger = logging.getLogger(__name__)


class StockAlertLine(models.Model):
    _name = 'stock.alert.line'
    _description = 'Alerte de stock'
    _order = 'create_date desc'

    name = fields.Char(string='Reference', compute='_compute_name', store=True)
    product_id = fields.Many2one(
        'product.product', string='Produit', required=True, ondelete='cascade', index=True,
    )
    product_tmpl_id = fields.Many2one(
        'product.template', related='product_id.product_tmpl_id', store=True,
    )
    company_id = fields.Many2one(
        'res.company', string='Societe', required=True,
        default=lambda self: self.env.company,
    )
    qty_available = fields.Float(string='Quantite disponible', digits='Product Unit of Measure')
    qty_alert = fields.Float(string="Seuil d'alerte", digits='Product Unit of Measure')
    qty_diff = fields.Float(string='Manque', compute='_compute_diff', store=True)
    state = fields.Selection([
        ('open', 'Ouverte'),
        ('done', 'Resolue'),
        ('ignored', 'Ignoree'),
    ], default='open', string='Statut', tracking=True)
    note = fields.Text(string='Note')

    @api.depends('product_id', 'create_date')
    def _compute_name(self):
        for rec in self:
            if rec.product_id and rec.create_date:
                rec.name = "ALERTE-%s-%s" % (
                    rec.product_id.default_code or rec.product_id.id,
                    rec.create_date.strftime('%Y%m%d'),
                )
            else:
                rec.name = "Alerte"

    @api.depends('qty_available', 'qty_alert')
    def _compute_diff(self):
        for rec in self:
            rec.qty_diff = (rec.qty_alert or 0.0) - (rec.qty_available or 0.0)

    def action_resolve(self):
        self.write({'state': 'done'})

    def action_ignore(self):
        self.write({'state': 'ignored'})

    @api.model
    def _cron_check_stock_alerts(self):
        Product = self.env['product.product']
        templates = self.env['product.template'].search([
            ('alert_active', '=', True),
            ('alert_qty', '>', 0),
        ])
        if not templates:
            _logger.info("Stock alerts: aucun produit en surveillance.")
            return
        products = Product.search([('product_tmpl_id', 'in', templates.ids)])
        _logger.info("Stock alerts: %s produits surveilles.", len(products))

        alerts_created = self.env['stock.alert.line']
        for product in products:
            qty_avail = product.qty_available
            threshold = product.product_tmpl_id.alert_qty
            if qty_avail < threshold:
                today = fields.Date.context_today(self)
                existing = self.search([
                    ('product_id', '=', product.id),
                    ('state', '=', 'open'),
                    ('create_date', '>=', today),
                ], limit=1)
                if existing:
                    existing.write({
                        'qty_available': qty_avail,
                        'qty_alert': threshold,
                    })
                    alerts_created |= existing
                    continue
                alert = self.create({
                    'product_id': product.id,
                    'company_id': self.env.company.id,
                    'qty_available': qty_avail,
                    'qty_alert': threshold,
                })
                alerts_created |= alert

        for alert in alerts_created:
            alert._send_notifications()
        _logger.info("Stock alerts: %s alertes generees / mises a jour.", len(alerts_created))
        return alerts_created

    def _send_notifications(self):
        self.ensure_one()
        product = self.product_id
        recipients = product.product_tmpl_id._get_alert_recipients()
        if not recipients:
            return
        try:
            self.env['mail.activity'].create({
                'res_model_id': self.env.ref('product.model_product_template').id,
                'res_id': product.product_tmpl_id.id,
                'activity_type_id': self.env.ref('mail.mail_activity_data_todo').id,
                'summary': _("Stock sous le seuil d'alerte"),
                'note': _(
                    "Le produit <b>%s</b> a une quantite disponible de <b>%.2f</b> "
                    "inferieure au seuil d'alerte de <b>%.2f</b>."
                ) % (product.display_name, self.qty_available, self.qty_alert),
                'user_id': recipients[0].id,
                'date_deadline': fields.Date.context_today(self),
            })
        except Exception as e:
            _logger.warning("Echec creation activite alerte : %s", e)

        template = self.env.ref(
            'stock_backdate_alerts.mail_template_stock_alert',
            raise_if_not_found=False,
        )
        if template:
            for user in recipients:
                if user.partner_id and user.partner_id.email:
                    try:
                        template.send_mail(self.id, force_send=False, email_values={
                            'email_to': user.partner_id.email,
                        })
                    except Exception as e:
                        _logger.warning("Echec envoi email alerte a %s : %s", user.login, e)
