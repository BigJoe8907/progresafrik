# -*- coding: utf-8 -*-
import re
import unicodedata
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

ALERT_MANAGER_GROUP = 'alertes_achats.group_alert_manager'
ALERT_ACTIVITY_PREFIX = "Alerte Achats"


class PurchaseAlert(models.Model):
    _name = 'purchase.alert'
    _description = "Alerte du circuit Achats"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'detected_date desc, id desc'

    name = fields.Char(string="Reference", required=True, copy=False,
        readonly=True, default='/', index=True)
    alert_type = fields.Selection([
        ('price_unusual', "Prix inhabituel"),
        ('quantity_excessive', "Quantite excessive"),
        ('frequency_abnormal', "Frequence d'achat anormale"),
        ('supplier_change', "Changement inhabituel de fournisseur"),
        ('supplier_created_paid_fast', "Fournisseur cree puis paye immediatement"),
        ('supplier_duplicate', "Doublon de fournisseur"),
        ('supplier_bank_change', "Creation ou modification de coordonnees bancaires"),
        ('supplier_single_source', "Recours durable a un fournisseur unique"),
        ('supplier_unauthorized_change', "Modification par une personne non habilitee"),
        ('stock_negative', "Stock theorique negatif"),
        ('stock_variance', "Ecart stock theorique / physique"),
        ('reception_non_conforming', "Reception non conforme"),
        ('management_initiated_excess', "Multiplication d'achats inities par la gerance"),
        ('operation_modified', "Operation modifiee ou annulee"),
        ('rule_violation', "Non-respect des regles Odoo"),
        ('other', "Autre"),
    ], string="Type", required=True, tracking=True, index=True,
        # Une valeur par defaut est indispensable : les modules qui etendent
        # cette selection (avance_achat) declarent un ondelete « set default »
        # pour que leurs alertes soient requalifiees en « Autre » a la
        # desinstallation, au lieu d'etre supprimees. Sans defaut, Odoo
        # refuse de monter le registre.
        default='other')
    severity = fields.Selection([
        ('info', "Information"), ('warning', "Attention"), ('critical', "Critique"),
    ], string="Severite", default='warning', required=True, tracking=True)
    state = fields.Selection([
        ('new', "Nouvelle"), ('acknowledged', "Prise en compte"),
        ('resolved', "Resolue"), ('dismissed', "Ecartee (faux positif)"),
    ], string="Etat", default='new', required=True, tracking=True)
    detected_date = fields.Datetime(string="Date de detection",
        default=fields.Datetime.now, readonly=True, index=True)
    description = fields.Text(string="Description")
    resolution_note = fields.Text(string="Note de resolution")
    purchase_order_id = fields.Many2one('purchase.order',
        string="Bon de commande", ondelete='set null')
    picking_id = fields.Many2one('stock.picking', string="Reception", ondelete='set null')
    product_id = fields.Many2one('product.product', string="Produit", ondelete='set null')
    partner_id = fields.Many2one('res.partner', string="Fournisseur", ondelete='set null')
    payment_id = fields.Many2one('account.payment', string="Paiement", ondelete='set null')
    stock_request_id = fields.Many2one('stock.request', string="Demande de stock",
        ondelete='set null')
    responsible_id = fields.Many2one('res.users', string="Responsable", tracking=True)
    resolved_by_id = fields.Many2one('res.users', string="Resolue par",
        readonly=True, copy=False)
    resolved_date = fields.Datetime(string="Date de resolution",
        readonly=True, copy=False)
    company_id = fields.Many2one('res.company', string="Societe",
        default=lambda self: self.env.company)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('purchase.alert') or '/'
        records = super().create(vals_list)
        for rec in records:
            rec._notify_responsibles()
        return records

    def _notify_responsibles(self):
        self.ensure_one()
        group = self.env.ref(ALERT_MANAGER_GROUP, raise_if_not_found=False)
        if not group:
            return
        type_label = dict(self._fields['alert_type'].selection).get(
            self.alert_type, self.alert_type)
        summary = "%s : %s" % (ALERT_ACTIVITY_PREFIX, type_label)
        for user in group.user_ids:
            self.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=summary, note=self.description or self.name)

    def _close_alert_activities(self, feedback=None):
        for alert in self:
            activities = alert.activity_ids.filtered(
                lambda a: a.summary and a.summary.startswith(ALERT_ACTIVITY_PREFIX))
            if activities:
                activities.sudo().action_feedback(
                    feedback=feedback or _("Alerte traitee."))

    def action_acknowledge(self):
        for alert in self:
            if alert.state == 'new':
                alert.state = 'acknowledged'
                alert.message_post(body=_("Alerte prise en compte par %(u)s.",
                                          u=self.env.user.name))

    def action_resolve(self):
        for alert in self:
            if alert.state in ('new', 'acknowledged'):
                alert.write({
                    'state': 'resolved',
                    'resolved_by_id': self.env.user.id,
                    'resolved_date': fields.Datetime.now(),
                })
                alert._close_alert_activities(feedback=_("Alerte resolue."))

    def action_dismiss(self):
        for alert in self:
            if alert.state in ('new', 'acknowledged'):
                alert.write({
                    'state': 'dismissed',
                    'resolved_by_id': self.env.user.id,
                    'resolved_date': fields.Datetime.now(),
                })
                alert._close_alert_activities(feedback=_("Alerte ecartee."))

    def action_reset_new(self):
        for alert in self:
            alert.write({'state': 'new', 'resolved_by_id': False, 'resolved_date': False})

    @api.model
    def _get_float(self, key, default):
        ICP = self.env['ir.config_parameter'].sudo()
        try:
            return float(ICP.get_param('alertes_achats.%s' % key, default))
        except (TypeError, ValueError):
            return default

    @api.model
    def _get_int(self, key, default):
        ICP = self.env['ir.config_parameter'].sudo()
        try:
            return int(ICP.get_param('alertes_achats.%s' % key, default))
        except (TypeError, ValueError):
            return default

    @api.model
    def cron_check_negative_stock(self):
        Quant = self.env['stock.quant'].sudo()
        Alert = self.env['purchase.alert'].sudo()
        quants = Quant.search([
            ('location_id.usage', '=', 'internal'),
            ('quantity', '<', 0),
        ])
        for quant in quants:
            existing = Alert.search([
                ('alert_type', '=', 'stock_negative'),
                ('product_id', '=', quant.product_id.id),
                ('state', 'in', ('new', 'acknowledged')),
                ('company_id', '=', quant.company_id.id),
            ], limit=1)
            if existing:
                continue
            Alert.create({
                'alert_type': 'stock_negative',
                'severity': 'warning',
                'description': _("Stock theorique negatif pour %(p)s : %(q).2f %(u)s dans %(l)s.",
                                 p=quant.product_id.display_name, q=quant.quantity,
                                 u=quant.product_uom_id.name or '',
                                 l=quant.location_id.display_name),
                'product_id': quant.product_id.id,
                'company_id': quant.company_id.id or self.env.company.id,
            })

    @api.model
    def _alert_companies(self):
        """Societes sur lesquelles les crons travaillent. Chaque alerte doit
        porter la societe dont les donnees l'ont declenchee, sinon elle
        apparait chez la mauvaise."""
        return self.env['res.company'].sudo().search([])

    @api.model
    def cron_check_management_purchases(self):
        Alert = self.env['purchase.alert'].sudo()
        threshold = Alert._get_int('mgmt_count_threshold', 5)
        period_days = Alert._get_int('mgmt_period_days', 30)
        cutoff = fields.Datetime.now() - timedelta(days=period_days)
        StockRequest = self.env['stock.request'].sudo()
        sr_has_company = 'company_id' in StockRequest._fields
        for company in self._alert_companies():
            po_count = self.env['purchase.order'].sudo().search_count([
                ('is_initiated_by_management', '=', True),
                ('date_approve', '>=', cutoff),
                ('company_id', '=', company.id),
            ])
            sr_domain = [
                ('is_initiated_by_management', '=', True),
                ('request_date', '>=', cutoff),
            ]
            if sr_has_company:
                sr_domain.append(('company_id', '=', company.id))
            sr_count = StockRequest.search_count(sr_domain)
            total = po_count + sr_count
            if total < threshold:
                continue
            existing = Alert.search([
                ('alert_type', '=', 'management_initiated_excess'),
                ('detected_date', '>=', cutoff),
                ('state', 'in', ('new', 'acknowledged')),
                ('company_id', '=', company.id),
            ], limit=1)
            if existing:
                continue
            Alert.create({
                'alert_type': 'management_initiated_excess',
                'severity': 'warning',
                'description': _("Multiplication d'achats inities par la gerance : "
                                 "%(n)s operations sur %(d)s jours "
                                 "(BC : %(po)s, demandes : %(sr)s, seuil : %(th)s).",
                                 n=total, d=period_days, po=po_count, sr=sr_count, th=threshold),
                'company_id': company.id,
            })

    # ------------------------------------------------------------------
    # Surveillance du referencement fournisseur
    # ------------------------------------------------------------------
    def _has_open_alert(self, alert_type, partner=None, product=None,
                        company=None):
        """Evite de recreer la meme alerte a chaque passage du cron tant
        qu'elle n'a pas ete traitee."""
        domain = [('alert_type', '=', alert_type),
                  ('state', 'in', ('new', 'acknowledged'))]
        if partner:
            domain.append(('partner_id', '=', partner.id))
        if product:
            domain.append(('product_id', '=', product.id))
        if company:
            domain.append(('company_id', '=', company.id))
        return bool(self.sudo().search(domain, limit=1))

    @api.model
    def cron_check_new_supplier_payments(self):
        """Fournisseur cree puis paye dans la foulee : le schema type de la
        societe ecran creee pour faire sortir de l'argent."""
        Alert = self.env['purchase.alert'].sudo()
        new_days = Alert._get_int('supplier_new_days', 7)
        scan_days = Alert._get_int('supplier_payment_scan_days', 30)
        scan_cutoff = fields.Date.context_today(self) - timedelta(days=scan_days)
        payments = self.env['account.payment'].sudo().search([
            ('partner_type', '=', 'supplier'),
            ('payment_type', '=', 'outbound'),
            ('date', '>=', scan_cutoff),
            ('state', 'not in', ('draft', 'canceled', 'cancelled', 'rejected')),
        ])
        for payment in payments:
            partner = payment.partner_id.commercial_partner_id
            if not partner or not partner.create_date:
                continue
            delta = (payment.create_date - partner.create_date).days
            if delta > new_days or delta < 0:
                continue
            if Alert._has_open_alert('supplier_created_paid_fast', partner=partner):
                continue
            Alert.create({
                'alert_type': 'supplier_created_paid_fast',
                'severity': 'critical',
                'description': _(
                    "Fournisseur cree puis paye immediatement.\n"
                    "Fournisseur : %(p)s (cree le %(d)s par %(u)s)\n"
                    "Paiement : %(pay)s de %(amt).2f le %(pd)s\n"
                    "Delai : %(n)s jour(s) — seuil : %(th)s\n\n"
                    "Verifier la realite de la prestation ou de la livraison.",
                    p=partner.display_name,
                    d=partner.create_date.strftime('%d/%m/%Y'),
                    u=partner.create_uid.name or '?',
                    pay=payment.name or payment.display_name,
                    amt=payment.amount,
                    pd=payment.date.strftime('%d/%m/%Y') if payment.date else '?',
                    n=delta, th=new_days),
                'partner_id': partner.id,
                'payment_id': payment.id,
                'company_id': payment.company_id.id,
            })

    @api.model
    def _normalize_supplier_name(self, name):
        """Nom reduit a l'essentiel pour comparer deux fiches : casse,
        accents, ponctuation et formes juridiques ecartees."""
        if not name:
            return ''
        text = unicodedata.normalize('NFKD', name)
        text = ''.join(c for c in text if not unicodedata.combining(c))
        text = re.sub(r'[^a-zA-Z0-9]+', ' ', text).lower()
        legal_forms = ('sarl', 'sa', 'sas', 'suarl', 'ets', 'etablissement',
                       'etablissements', 'ste', 'societe', 'entreprise', 'sprl',
                       'gie', 'scoop', 'eurl')
        words = [w for w in text.split() if w and w not in legal_forms]
        return ' '.join(sorted(words))

    @api.model
    def cron_check_duplicate_suppliers(self):
        """Doublons : meme IFU, meme RCCM, meme compte bancaire ou nom
        equivalent une fois normalise."""
        Alert = self.env['purchase.alert'].sudo()
        partners = self.env['res.partner'].sudo().search([
            ('supplier_rank', '>', 0), ('active', '=', True),
            ('parent_id', '=', False),
        ])
        buckets = {}

        def add(key, partner, label):
            if key:
                buckets.setdefault((label, key), self.env['res.partner'].sudo())
                buckets[(label, key)] |= partner

        has_rccm = 'rccm' in self.env['res.partner']._fields
        for partner in partners:
            add((partner.vat or '').strip(), partner, _("IFU"))
            if has_rccm:
                add((partner.rccm or '').strip(), partner, _("RCCM"))
            add(self._normalize_supplier_name(partner.name), partner, _("Nom"))
            for bank in partner.bank_ids:
                add((bank.acc_number or '').replace(' ', ''), partner,
                    _("Compte bancaire"))

        seen_pairs = set()
        for (label, key), group in buckets.items():
            if len(group) < 2:
                continue
            pair_key = tuple(sorted(group.ids))
            if pair_key in seen_pairs:
                continue
            seen_pairs.add(pair_key)
            if Alert._has_open_alert('supplier_duplicate', partner=group[0]):
                continue
            Alert.create({
                'alert_type': 'supplier_duplicate',
                'severity': 'warning',
                'description': _(
                    "Doublon possible de fournisseur (%(l)s identique : "
                    "%(k)s).\n\nFiches concernees :\n%(list)s\n\n"
                    "Fusionner ou archiver la fiche en trop.",
                    l=label, k=key,
                    list="\n".join("- %s (id %s)" % (p.display_name, p.id)
                                   for p in group)),
                'partner_id': group[0].id,
                # Les fiches fournisseurs sont partagees entre societes :
                # le doublon ne se rattache a aucune en particulier.
                'company_id': False,
            })

    @api.model
    def cron_check_single_source(self):
        """Concentration des achats d'un produit sur un seul fournisseur, sans
        justification enregistree sur la fiche."""
        Alert = self.env['purchase.alert'].sudo()
        pct_threshold = Alert._get_float('single_source_pct', 80.0)
        months = Alert._get_int('single_source_months', 6)
        min_orders = Alert._get_int('single_source_min_orders', 5)
        cutoff = fields.Datetime.now() - relativedelta(months=months)
        POLine = self.env['purchase.order.line'].sudo()
        Product = self.env['product.product'].sudo()
        Partner = self.env['res.partner'].sudo()
        has_justification = 'single_source_justification' in Partner._fields
        # La concentration se mesure societe par societe : melanger les
        # achats de deux societes fausserait la part de chaque fournisseur.
        for company in self._alert_companies():
            groups = POLine._read_group(
                [('order_id.state', 'in', ('purchase', 'done')),
                 ('order_id.date_approve', '>=', cutoff),
                 ('order_id.company_id', '=', company.id),
                 ('product_id', '!=', False)],
                groupby=['product_id', 'partner_id'],
                aggregates=['price_subtotal:sum'])
            totals, by_supplier = {}, {}
            for product, partner, amount in groups:
                if not product or not partner:
                    continue
                amount = amount or 0.0
                totals[product.id] = totals.get(product.id, 0.0) + amount
                key = (product.id, partner.commercial_partner_id.id)
                by_supplier[key] = by_supplier.get(key, 0.0) + amount
            for (product_id, partner_id), amount in by_supplier.items():
                total = totals.get(product_id) or 0.0
                if total <= 0:
                    continue
                share = amount / total * 100
                if share < pct_threshold:
                    continue
                product = Product.browse(product_id)
                partner = Partner.browse(partner_id)
                order_count = self.env['purchase.order'].sudo().search_count([
                    ('partner_id', '=', partner_id),
                    ('state', 'in', ('purchase', 'done')),
                    ('date_approve', '>=', cutoff),
                    ('company_id', '=', company.id),
                    ('order_line.product_id', '=', product_id),
                ])
                if order_count < min_orders:
                    continue
                if has_justification and partner.single_source_justification:
                    continue
                if Alert._has_open_alert('supplier_single_source',
                                         partner=partner, product=product,
                                         company=company):
                    continue
                Alert.create({
                    'alert_type': 'supplier_single_source',
                    'severity': 'warning',
                    'description': _(
                        "Recours durable a un fournisseur unique.\n"
                        "Produit : %(prod)s\nFournisseur : %(p)s\n"
                        "Part des achats sur %(m)s mois : %(share).0f%% "
                        "(seuil : %(th).0f%%), sur %(n)s commandes.\n\n"
                        "Aucune justification n'est enregistree sur la fiche "
                        "fournisseur : renseigner le motif du recours exclusif "
                        "ou consulter d'autres fournisseurs.",
                        prod=product.display_name, p=partner.display_name,
                        m=months, share=share, th=pct_threshold, n=order_count),
                    'partner_id': partner_id,
                    'product_id': product_id,
                    'company_id': company.id,
                })
