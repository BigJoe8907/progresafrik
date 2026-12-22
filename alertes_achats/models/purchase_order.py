# -*- coding: utf-8 -*-
from datetime import timedelta
from dateutil.relativedelta import relativedelta
from odoo import _, fields, models


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    is_initiated_by_management = fields.Boolean(
        string="Initie par la gerance", tracking=True, copy=False)

    def button_confirm(self):
        res = super().button_confirm()
        for order in self:
            if order.state in ('purchase', 'done'):
                order._run_purchase_alerts()
        return res

    def _run_purchase_alerts(self):
        self.ensure_one()
        self._check_price_unusual()
        self._check_quantity_excessive()
        self._check_frequency_abnormal()
        self._check_supplier_change()

    def _check_supplier_change(self):
        """Un produit habituellement achete aupres d'un fournisseur est
        soudainement commande ailleurs : ce n'est pas interdit, mais cela
        doit se voir."""
        Alert = self.env['purchase.alert'].sudo()
        months = Alert._get_int('supplier_change_months', 12)
        min_orders = Alert._get_int('supplier_change_min_orders', 3)
        cutoff = fields.Datetime.now() - relativedelta(months=months)
        POLine = self.env['purchase.order.line'].sudo()
        partner = self.partner_id.commercial_partner_id
        for line in self.order_line:
            if not line.product_id:
                continue
            past_lines = POLine.search([
                ('product_id', '=', line.product_id.id),
                ('order_id.state', 'in', ('purchase', 'done')),
                ('order_id.date_approve', '>=', cutoff),
                ('order_id', '!=', self.id),
            ])
            if len(past_lines) < min_orders:
                continue
            suppliers = past_lines.mapped(
                'order_id.partner_id.commercial_partner_id')
            if partner in suppliers:
                continue
            # Fournisseur historique majoritaire
            counts = {}
            for past in past_lines:
                key = past.order_id.partner_id.commercial_partner_id
                counts[key] = counts.get(key, 0) + 1
            usual = max(counts, key=counts.get)
            Alert.create({
                'alert_type': 'supplier_change',
                'severity': 'info',
                'description': _(
                    "Changement de fournisseur sur le BC %(po)s.\n"
                    "Produit : %(p)s\nNouveau fournisseur : %(new)s\n"
                    "Fournisseur habituel : %(old)s "
                    "(%(n)s commandes sur %(m)s mois)\n\n"
                    "Verifier que le choix est justifie (prix, qualite, "
                    "delai, disponibilite) et que la comparaison est "
                    "conservee.",
                    po=self.name, p=line.product_id.display_name,
                    new=partner.display_name, old=usual.display_name,
                    n=counts[usual], m=months),
                'purchase_order_id': self.id,
                'product_id': line.product_id.id,
                'partner_id': self.partner_id.id,
                'company_id': self.company_id.id,
            })

    def _check_price_unusual(self):
        Alert = self.env['purchase.alert'].sudo()
        threshold_pct = Alert._get_float('price_deviation_pct', 30.0)
        partner = self.partner_id.commercial_partner_id
        for line in self.order_line:
            if not line.product_id or line.price_unit <= 0:
                continue
            supplierinfo = self.env['product.supplierinfo'].sudo().search([
                ('partner_id', '=', partner.id),
                ('product_tmpl_id', '=', line.product_id.product_tmpl_id.id),
            ], limit=1, order='create_date desc')
            if not supplierinfo or supplierinfo.price <= 0:
                continue
            deviation = abs(line.price_unit - supplierinfo.price) / supplierinfo.price * 100
            if deviation <= threshold_pct:
                continue
            Alert.create({
                'alert_type': 'price_unusual',
                'severity': 'warning',
                'description': _(
                    "Prix inhabituel sur le BC %(po)s :\n"
                    "Produit : %(p)s\nPrix unitaire : %(price).2f\n"
                    "Dernier prix fournisseur : %(ref).2f\n"
                    "Ecart : %(dev).0f%% (seuil : %(th).0f%%)",
                    po=self.name, p=line.product_id.display_name,
                    price=line.price_unit, ref=supplierinfo.price,
                    dev=deviation, th=threshold_pct),
                'purchase_order_id': self.id,
                'product_id': line.product_id.id,
                'partner_id': self.partner_id.id,
                'company_id': self.company_id.id,
            })

    def _check_quantity_excessive(self):
        Alert = self.env['purchase.alert'].sudo()
        factor = Alert._get_float('quantity_factor', 2.0)
        period_months = Alert._get_int('quantity_period_months', 6)
        cutoff = fields.Datetime.now() - relativedelta(months=period_months)
        POLine = self.env['purchase.order.line'].sudo()
        for line in self.order_line:
            if not line.product_id or line.product_qty <= 0:
                continue
            past_lines = POLine.search([
                ('product_id', '=', line.product_id.id),
                ('order_id.state', 'in', ('purchase', 'done')),
                ('order_id.date_approve', '>=', cutoff),
                ('order_id', '!=', self.id),
            ])
            if len(past_lines) < 3:
                continue
            avg = sum(past_lines.mapped('product_qty')) / len(past_lines)
            if avg <= 0 or line.product_qty <= avg * factor:
                continue
            Alert.create({
                'alert_type': 'quantity_excessive',
                'severity': 'warning',
                'description': _(
                    "Quantite excessive sur le BC %(po)s :\n"
                    "Produit : %(p)s\nQuantite : %(qty).2f\n"
                    "Moyenne historique (%(months)s mois) : %(avg).2f\n"
                    "Seuil : x%(factor).1f",
                    po=self.name, p=line.product_id.display_name,
                    qty=line.product_qty, months=period_months,
                    avg=avg, factor=factor),
                'purchase_order_id': self.id,
                'product_id': line.product_id.id,
                'partner_id': self.partner_id.id,
                'company_id': self.company_id.id,
            })

    def _check_frequency_abnormal(self):
        Alert = self.env['purchase.alert'].sudo()
        min_days = Alert._get_int('frequency_min_days', 7)
        cutoff = fields.Datetime.now() - timedelta(days=min_days)
        POLine = self.env['purchase.order.line'].sudo()
        for line in self.order_line:
            if not line.product_id:
                continue
            recent = POLine.search([
                ('product_id', '=', line.product_id.id),
                ('order_id.partner_id', '=', self.partner_id.id),
                ('order_id.state', 'in', ('purchase', 'done')),
                ('order_id.date_approve', '>=', cutoff),
                ('order_id', '!=', self.id),
            ], limit=1)
            if not recent:
                continue
            Alert.create({
                'alert_type': 'frequency_abnormal',
                'severity': 'info',
                'description': _(
                    "Frequence d'achat anormale :\n"
                    "Produit : %(p)s deja commande aupres de %(s)s "
                    "dans les %(d)s derniers jours.\n"
                    "BC anterieur : %(po)s\nBC courant : %(po2)s",
                    p=line.product_id.display_name, s=self.partner_id.display_name,
                    d=min_days, po=recent.order_id.name, po2=self.name),
                'purchase_order_id': self.id,
                'product_id': line.product_id.id,
                'partner_id': self.partner_id.id,
                'company_id': self.company_id.id,
            })
