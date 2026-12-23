# -*- coding: utf-8 -*-
import logging
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

COST_METHODS = {
    'standard': "Cout standard",
    'fifo': "Premier entre, premier sorti",
    'average': "Cout moyen pondere",
}

SALES_SOURCES = [
    ('pos', "Point de vente"),
    ('sale', "Commandes de vente"),
    ('both', "Point de vente et commandes de vente"),
]


class MargeAnalysis(models.Model):
    _name = 'marge.analysis'
    _description = "Analyse de marge produit"
    _order = 'markup_rate asc, id'
    _rec_name = 'product_id'

    # ------------------------------------------------------------------
    # Identification
    # ------------------------------------------------------------------
    product_id = fields.Many2one(
        'product.product', string="Article", required=True,
        ondelete='cascade', index=True)
    categ_id = fields.Many2one(
        related='product_id.categ_id', string="Categorie", store=True)
    uom_name = fields.Char(related='product_id.uom_id.name', string="Unite")
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company, index=True)
    date_from = fields.Date(string="Debut de periode", readonly=True)
    date_to = fields.Date(string="Fin de periode", readonly=True)
    period_days = fields.Integer(string="Jours analyses", readonly=True)
    compute_date = fields.Datetime(string="Calcule le", readonly=True)
    source = fields.Selection(
        SALES_SOURCES, string="Source des ventes", readonly=True,
        help="D'ou viennent les quantites et le chiffre d'affaires de cette "
             "ligne : tickets de caisse, commandes de vente confirmees, ou "
             "les deux.")

    # ------------------------------------------------------------------
    # Prix et cout
    # ------------------------------------------------------------------
    price_catalog_ttc = fields.Float(
        string="Prix catalogue TTC", readonly=True,
        help="Prix de la fiche produit tel qu'il est saisi.")
    price_catalog_ht = fields.Float(
        string="Prix catalogue HT", readonly=True,
        help="Prix de la fiche produit retraite des taxes incluses dans le prix.")
    price_real_ht = fields.Float(
        string="Prix pratique HT", readonly=True,
        help="Chiffre d'affaires hors taxes de la periode divise par les quantites "
             "vendues. Il tient compte des remises accordees.")
    cost_unit = fields.Float(
        string="Cout unitaire", readonly=True,
        help="Cout tel que valorise dans Odoo : cout moyen pondere ou cout standard "
             "selon la methode de la categorie du produit.")
    cost_method = fields.Char(string="Methode de valorisation", readonly=True)

    # ------------------------------------------------------------------
    # Marge
    # ------------------------------------------------------------------
    basis = fields.Selection([
        ('real', "Prix pratique"), ('catalog', "Prix catalogue"),
    ], string="Base retenue", readonly=True)
    price_used_ht = fields.Float(
        string="Prix retenu HT", readonly=True,
        help="Prix effectivement utilise pour le taux de marque, selon la base "
             "choisie dans les parametres.")
    margin_unit = fields.Float(
        string="Marge unitaire", readonly=True,
        help="Prix de vente HT retenu diminue du cout unitaire.")
    markup_rate = fields.Float(
        string="Taux de marque (%)", readonly=True, index=True,
        help="Marge unitaire rapportee au prix de vente HT retenu.")
    markup_rate_catalog = fields.Float(string="Taux sur catalogue (%)", readonly=True)
    markup_rate_real = fields.Float(string="Taux sur prix pratique (%)", readonly=True)
    markup_gap = fields.Float(
        string="Ecart au seuil (pts)", readonly=True,
        help="Taux de marque diminue du seuil minimal. Negatif, l'article est sous "
             "le seuil.")

    markup_status = fields.Selection([
        ('insufficient', "Sous le seuil"),
        ('vigilance', "Zone de vigilance"),
        ('correct', "Au-dessus du seuil"),
        ('unknown', "Calcul impossible"),
    ], string="Situation", readonly=True, index=True)

    # ------------------------------------------------------------------
    # Volumes et resultat
    # ------------------------------------------------------------------
    qty_sold = fields.Float(string="Qte vendue", readonly=True, digits='Product Unit')
    revenue_ht = fields.Float(string="CA HT", readonly=True)
    cost_of_sales = fields.Float(
        string="Cout des ventes", readonly=True,
        help="Quantites vendues valorisees au cout unitaire courant.")
    margin_total = fields.Float(
        string="Marge degagee", readonly=True,
        help="CA hors taxes diminue du cout des ventes, sur la periode analysee.")
    margin_share = fields.Float(
        string="Part du resultat (%)", readonly=True,
        help="Contribution de l'article a la marge totale degagee par la societe "
             "sur la periode.")
    abc_class = fields.Selection([
        ('a', "A"), ('b', "B"), ('c', "C"),
    ], string="Classe ABC", readonly=True, index=True,
        help="Poids de l'article dans le chiffre d'affaires hors taxes.")

    # ------------------------------------------------------------------
    # Stock et tresorerie
    # ------------------------------------------------------------------
    qty_available = fields.Float(
        string="Stock", readonly=True, digits='Product Unit')
    stock_value = fields.Float(
        string="Valeur du stock", readonly=True,
        help="Stock valorise au cout unitaire. C'est la tresorerie immobilisee "
             "par l'article.")
    daily_sales = fields.Float(string="Ventes/jour", readonly=True)
    coverage_days = fields.Float(
        string="Couverture (jours)", readonly=True,
        help="Nombre de jours de vente que le stock represente. Vide lorsque "
             "l'article ne se vend pas.")
    days_since_last_sale = fields.Integer(string="Jours sans vente", readonly=True)

    # ------------------------------------------------------------------
    # Anomalies
    # ------------------------------------------------------------------
    has_no_cost = fields.Boolean(string="Cout absent", readonly=True)
    cost_over_price = fields.Boolean(string="Vendu a perte", readonly=True)
    negative_stock = fields.Boolean(string="Stock negatif", readonly=True)
    dormant_stock = fields.Boolean(string="Stock dormant", readonly=True)
    excessive_coverage = fields.Boolean(string="Couverture excessive", readonly=True)
    anomaly = fields.Selection([
        ('no_cost', "Cout absent"),
        ('cost_over_price', "Vendu a perte"),
        ('negative_stock', "Stock negatif"),
        ('dormant_stock', "Stock dormant"),
        ('excessive_coverage', "Couverture excessive"),
    ], string="Anomalie principale", readonly=True, index=True)
    anomaly_note = fields.Char(string="Detail de l'anomalie", readonly=True)

    # ------------------------------------------------------------------
    # Orientation
    # ------------------------------------------------------------------
    recommendation = fields.Selection([
        ('fix', "Corriger le parametrage"),
        ('raise_price', "Augmenter le prix"),
        ('stop', "Arreter ou solder"),
        ('push', "Mettre en avant"),
        ('reposition', "Repositionner"),
        ('keep', "Conserver en l'etat"),
    ], string="Orientation", readonly=True, index=True)

    # ==================================================================
    # Collecte
    # ==================================================================
    @api.model
    def _resolve_source(self, company, date_from, date_to, source=None):
        """Source effectivement utilisee : 'pos', 'sale' ou 'both'.

        En automatique, la caisse prime des qu'elle a encaisse des tickets sur
        la periode ; sans aucun ticket, on se rabat sur les commandes de vente.
        """
        source = source or company.marge_source or 'auto'
        if source != 'auto':
            return source
        return 'pos' if self._fetch_pos_sales(
            company, date_from, date_to) else 'sale'

    def _fetch_sales(self, company, date_from, date_to, source='pos'):
        """Ventes hors taxes par produit, selon la source retenue."""
        if source == 'pos':
            return self._fetch_pos_sales(company, date_from, date_to)
        sales = self._fetch_order_sales(company, date_from, date_to)
        if source == 'sale':
            return sales
        # Une commande de vente reglee en caisse existe des deux cotes : on la
        # garde cote commande, sinon elle compterait double.
        tickets = self._fetch_pos_sales(
            company, date_from, date_to, skip_sale_orders=True)
        for pid, row in tickets.items():
            known = sales.get(pid)
            if not known:
                sales[pid] = row
                continue
            known['qty'] = (known['qty'] or 0.0) + (row['qty'] or 0.0)
            known['revenue_ht'] = ((known['revenue_ht'] or 0.0)
                                   + (row['revenue_ht'] or 0.0))
            known['last_day'] = max(known['last_day'], row['last_day'])
        return sales

    def _fetch_order_sales(self, company, date_from, date_to):
        """Ventes hors taxes par produit, issues des commandes confirmees.

        Les quantites sont ramenees a l'unite de l'article et les montants a la
        devise de la societe : une commande peut etre passee au carton ou en
        devise etrangere. Les acomptes ne sont pas des ventes d'articles.
        """
        self.env.flush_all()
        tz = self.env.user.tz or 'UTC'
        dt_from = datetime.combine(date_from - timedelta(days=1), time.min)
        dt_to = datetime.combine(date_to + timedelta(days=2), time.min)
        self.env.cr.execute("""
            SELECT l.product_id AS pid,
                   SUM(l.product_uom_qty * u.factor / pu.factor) AS qty,
                   SUM(l.price_subtotal
                       / COALESCE(NULLIF(o.currency_rate, 0), 1)) AS revenue_ht,
                   MAX((o.date_order AT TIME ZONE 'UTC' AT TIME ZONE %s)::date) AS last_day
              FROM sale_order_line l
              JOIN sale_order o ON o.id = l.order_id
              JOIN product_product p ON p.id = l.product_id
              JOIN product_template t ON t.id = p.product_tmpl_id
              JOIN uom_uom u ON u.id = l.product_uom_id
              JOIN uom_uom pu ON pu.id = t.uom_id
             WHERE o.company_id = %s
               AND o.state = 'sale'
               AND l.display_type IS NULL
               AND l.is_downpayment IS NOT TRUE
               AND l.product_uom_qty != 0
               AND o.date_order >= %s AND o.date_order < %s
               AND (o.date_order AT TIME ZONE 'UTC' AT TIME ZONE %s)::date
                   BETWEEN %s AND %s
             GROUP BY l.product_id
        """, [tz, company.id, dt_from, dt_to, tz, date_from, date_to])
        return {r['pid']: r for r in self.env.cr.dictfetchall()}

    def _fetch_pos_sales(self, company, date_from, date_to,
                         skip_sale_orders=False):
        """Ventes hors taxes par produit, issues des tickets de caisse."""
        self.env.flush_all()
        # Le lien ticket -> commande n'existe qu'avec le module pos_sale.
        extra = ("AND l.sale_order_line_id IS NULL" if skip_sale_orders
                 and 'sale_order_line_id' in self.env['pos.order.line']._fields
                 else "")
        tz = self.env.user.tz or 'UTC'
        dt_from = datetime.combine(date_from - timedelta(days=1), time.min)
        dt_to = datetime.combine(date_to + timedelta(days=2), time.min)
        self.env.cr.execute("""
            SELECT l.product_id AS pid,
                   SUM(l.qty) AS qty,
                   SUM(l.price_subtotal) AS revenue_ht,
                   MAX((o.date_order AT TIME ZONE 'UTC' AT TIME ZONE %s)::date) AS last_day
              FROM pos_order_line l
              JOIN pos_order o ON o.id = l.order_id
             WHERE o.company_id = %s
               AND o.state IN ('paid', 'done', 'invoiced')
               AND o.date_order >= %s AND o.date_order < %s
               AND (o.date_order AT TIME ZONE 'UTC' AT TIME ZONE %s)::date
                   BETWEEN %s AND %s
               """ + extra + """
             GROUP BY l.product_id
        """, [tz, company.id, dt_from, dt_to, tz, date_from, date_to])
        return {r['pid']: r for r in self.env.cr.dictfetchall()}

    def _fetch_stock(self, company, product_ids=None):
        """Stock des emplacements internes de la societe, par produit."""
        domain = [
            ('company_id', '=', company.id),
            ('location_id.usage', 'in', ('internal', 'transit')),
        ]
        if product_ids is not None:
            domain.append(('product_id', 'in', list(product_ids)))
        groups = self.env['stock.quant'].sudo()._read_group(
            domain, ['product_id'], ['quantity:sum'])
        return {product.id: quantity for product, quantity in groups}

    # ==================================================================
    # Prix hors taxes
    # ==================================================================
    @staticmethod
    def _price_excluding_tax(product, company):
        """Retire du prix catalogue les taxes qui y sont incluses.

        Chez SOPAI la TVA 18 % est parametree comme incluse dans le prix : le
        prix de la fiche produit est donc un prix TTC, et l'utiliser tel quel
        surestimerait le taux de marque de plusieurs points.
        """
        price = product.list_price or 0.0
        taxes = product.taxes_id.filtered(
            lambda t: not t.company_id or t.company_id == company)
        rate = sum(
            t.amount for t in taxes
            if t.price_include and t.amount_type == 'percent')
        if rate:
            return price / (1.0 + rate / 100.0)
        return price

    # ==================================================================
    # Moteur
    # ==================================================================
    @api.model
    def run_analysis(self, company, date_from, date_to, source=None):
        company = company or self.env.company
        if date_from > date_to:
            raise UserError(_("La date de debut doit preceder la date de fin."))
        period_days = (date_to - date_from).days + 1

        target = company.marge_target_rate
        vigilance = company.marge_vigilance_rate
        basis = company.marge_basis or 'real'

        source = self._resolve_source(company, date_from, date_to, source)
        sales = self._fetch_sales(company, date_from, date_to, source)
        stock = self._fetch_stock(company)

        # Perimetre : ce qui s'est vendu, plus ce qui dort en stock. Les
        # articles en stock sans aucune vente sont precisement ceux qui
        # immobilisent de la tresorerie sans contrepartie.
        product_ids = set(sales) | {pid for pid, qty in stock.items() if qty}
        products = self.env['product.product'].browse(list(product_ids)).exists()
        products = products.filtered('is_storable')

        rows = []
        for product in products:
            sale = sales.get(product.id)
            qty_sold = (sale['qty'] or 0.0) if sale else 0.0
            revenue = (sale['revenue_ht'] or 0.0) if sale else 0.0
            last_day = sale['last_day'] if sale else False

            cost = product.standard_price or 0.0
            price_ttc = product.list_price or 0.0
            price_catalog = self._price_excluding_tax(product, company)
            price_real = (revenue / qty_sold) if qty_sold > 0 else 0.0
            price_used = price_real if (basis == 'real' and price_real > 0) \
                else price_catalog

            rate_catalog = ((price_catalog - cost) / price_catalog * 100.0
                            if price_catalog > 0 and cost > 0 else 0.0)
            rate_real = ((price_real - cost) / price_real * 100.0
                         if price_real > 0 and cost > 0 else 0.0)

            calculable = cost > 0 and price_used > 0
            margin_unit = (price_used - cost) if calculable else 0.0
            rate = (margin_unit / price_used * 100.0) if calculable else 0.0

            if not calculable:
                status = 'unknown'
            elif rate < target:
                status = 'insufficient'
            elif rate <= vigilance:
                status = 'vigilance'
            else:
                status = 'correct'

            qty_stock = stock.get(product.id, 0.0)
            daily = qty_sold / period_days if period_days else 0.0
            coverage = (qty_stock / daily) if daily > 0 and qty_stock > 0 else 0.0
            since = ((date_to - last_day).days if last_day else period_days)

            anomalies = self._detect_anomalies(
                company, cost, price_used, qty_stock, qty_sold, since, coverage)

            rows.append({
                'product_id': product.id,
                'company_id': company.id,
                'date_from': date_from,
                'date_to': date_to,
                'period_days': period_days,
                'compute_date': fields.Datetime.now(),
                'source': source,
                'price_catalog_ttc': price_ttc,
                'price_catalog_ht': price_catalog,
                'price_real_ht': price_real,
                'cost_unit': cost,
                'cost_method': COST_METHODS.get(
                    product.categ_id.property_cost_method, ''),
                'basis': basis,
                'price_used_ht': price_used,
                'margin_unit': margin_unit,
                'markup_rate': rate,
                'markup_rate_catalog': rate_catalog,
                'markup_rate_real': rate_real,
                'markup_gap': (rate - target) if calculable else 0.0,
                'markup_status': status,
                'qty_sold': qty_sold,
                'revenue_ht': revenue,
                'cost_of_sales': qty_sold * cost,
                'margin_total': revenue - qty_sold * cost if cost > 0 else 0.0,
                'qty_available': qty_stock,
                'stock_value': qty_stock * cost,
                'daily_sales': daily,
                'coverage_days': coverage,
                'days_since_last_sale': since,
                **anomalies,
            })

        self._assign_abc(rows)
        self._assign_share(rows)
        self._assign_recommendation(rows, target)
        records = self._upsert(company, rows)
        _logger.info("marge_produits : %s articles analyses pour %s (source %s)",
                     len(records), company.name, source)
        return records

    @staticmethod
    def _detect_anomalies(company, cost, price, qty_stock, qty_sold, since, coverage):
        vals = {
            'has_no_cost': cost <= 0,
            'cost_over_price': bool(cost > 0 and price > 0 and cost >= price),
            'negative_stock': qty_stock < 0,
            'dormant_stock': bool(qty_stock > 0 and qty_sold <= 0
                                  and since >= company.marge_dormant_days),
            'excessive_coverage': bool(
                coverage > company.marge_coverage_alert_days > 0),
        }
        # Ordre volontaire : un cout absent rend tout le reste ininterpretable.
        if vals['has_no_cost']:
            main, note = 'no_cost', "Aucun cout valorise : la marge ne peut pas etre calculee"
        elif vals['negative_stock']:
            main, note = 'negative_stock', "Stock theorique negatif : sorties non couvertes par des entrees"
        elif vals['cost_over_price']:
            main, note = 'cost_over_price', "Le cout unitaire atteint ou depasse le prix de vente"
        elif vals['dormant_stock']:
            main, note = 'dormant_stock', "Stock immobilise sans aucune vente sur la periode"
        elif vals['excessive_coverage']:
            main, note = 'excessive_coverage', (
                "Le stock represente %d jours de vente" % round(coverage))
        else:
            main, note = False, False
        vals['anomaly'] = main
        vals['anomaly_note'] = note
        return vals

    @staticmethod
    def _assign_abc(rows):
        total = sum(r['revenue_ht'] for r in rows) or 0.0
        if total <= 0:
            for r in rows:
                r['abc_class'] = 'c'
            return
        cumulated = 0.0
        for r in sorted(rows, key=lambda x: -x['revenue_ht']):
            cumulated += r['revenue_ht']
            share = cumulated / total
            r['abc_class'] = 'a' if share <= 0.80 else ('b' if share <= 0.95 else 'c')

    @staticmethod
    def _assign_share(rows):
        total = sum(r['margin_total'] for r in rows if r['margin_total'] > 0) or 0.0
        for r in rows:
            r['margin_share'] = (r['margin_total'] / total * 100.0) if total else 0.0

    @staticmethod
    def _assign_recommendation(rows, target):
        """Croise la marge et le poids commercial pour proposer une orientation."""
        for r in rows:
            gros = r['abc_class'] in ('a', 'b')
            if r['markup_status'] == 'unknown' or r['anomaly'] in (
                    'no_cost', 'negative_stock'):
                r['recommendation'] = 'fix'
            elif r['markup_status'] == 'insufficient':
                r['recommendation'] = 'raise_price' if gros else 'stop'
            elif r['anomaly'] in ('dormant_stock', 'excessive_coverage'):
                r['recommendation'] = 'reposition'
            elif r['markup_status'] == 'correct' and gros:
                r['recommendation'] = 'push'
            else:
                r['recommendation'] = 'keep'

    def _upsert(self, company, rows):
        existing = self.search([('company_id', '=', company.id)])
        by_product = {rec.product_id.id: rec for rec in existing}
        to_create, touched = [], self.browse()
        for vals in rows:
            record = by_product.pop(vals['product_id'], None)
            if record:
                record.write(vals)
                touched |= record
            else:
                to_create.append(vals)
        if to_create:
            touched |= self.create(to_create)
        # Un article ni vendu ni en stock sort du perimetre : sa ligne n'a plus
        # d'objet, la conserver donnerait une analyse fantome.
        if by_product:
            self.browse([r.id for r in by_product.values()]).unlink()
        return touched

    # ==================================================================
    # Actions
    # ==================================================================
    def action_view_product(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'product.product',
            'res_id': self.product_id.id,
            'view_mode': 'form',
            'views': [[False, 'form']],
            'target': 'current',
        }

    @api.model
    def cron_run_analysis(self):
        companies = self.env['res.company'].search([('marge_cron_active', '=', True)])
        today = fields.Date.context_today(self)
        for company in companies:
            date_from = today - timedelta(days=max(company.marge_period_days, 7))
            try:
                self.with_company(company).run_analysis(company, date_from, today)
            except Exception:
                _logger.exception("marge_produits : echec du calcul pour %s",
                                  company.name)
        return True
