# -*- coding: utf-8 -*-
import logging
import math
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.tools import format_date, float_compare, float_round
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

ORDERPOINT_ORIGIN = "reappro_pos"


class ReapproAnalysis(models.Model):
    _name = 'reappro.analysis'
    _description = "Analyse de reapprovisionnement"
    _order = 'amount_sold desc, id'
    _rec_name = 'product_id'

    # ------------------------------------------------------------------
    # Identification
    # ------------------------------------------------------------------
    product_id = fields.Many2one(
        'product.product', string="Produit", required=True,
        ondelete='cascade', index=True)
    categ_id = fields.Many2one(
        related='product_id.categ_id', string="Categorie", store=True)
    uom_name = fields.Char(related='product_id.uom_id.name', string="Unite")
    is_purchased = fields.Boolean(
        string="Achete / revendu", readonly=True,
        help="Le produit a au moins un fournisseur referencie. Les produits "
             "fabriques n'en ont generalement pas : leur reapprovisionnement se "
             "pilote sur les matieres premieres, pas sur le produit fini.")
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company, index=True)
    warehouse_id = fields.Many2one(
        'stock.warehouse', string="Entrepot", required=True, index=True)

    # ------------------------------------------------------------------
    # Periode analysee
    # ------------------------------------------------------------------
    date_from = fields.Date(string="Debut de periode", readonly=True)
    date_to = fields.Date(string="Fin de periode", readonly=True)
    period_days = fields.Integer(string="Jours analyses", readonly=True)
    source = fields.Selection([
        ('pos', "Ventes au point de vente"),
        ('stock', "Mouvements de stock sortants"),
        ('consumption', "Consommation en production"),
    ], string="Source", readonly=True)
    compute_date = fields.Datetime(string="Calcule le", readonly=True)

    # ------------------------------------------------------------------
    # Volumes observes
    # ------------------------------------------------------------------
    qty_sold = fields.Float(string="Qte sortie", readonly=True, digits='Product Unit')
    amount_sold = fields.Float(
        string="Valeur des sorties", readonly=True,
        help="Chiffre d'affaires TTC pour la source Point de vente. Pour la source "
             "Mouvements de stock, estimation basee sur le prix de vente courant.")
    nb_lines = fields.Integer(string="Nb de lignes", readonly=True)
    days_with_sale = fields.Integer(string="Jours avec sortie", readonly=True)
    presence_rate = fields.Float(string="Taux de presence", readonly=True)

    # ------------------------------------------------------------------
    # Regularite et vitesse
    # ------------------------------------------------------------------
    avg_daily = fields.Float(
        string="Conso moy/jour", readonly=True, digits='Product Unit')
    stddev_daily = fields.Float(
        string="Ecart-type/jour", readonly=True, digits='Product Unit',
        help="De combien la sortie d'une journee s'ecarte de la moyenne. C'est "
             "cette irregularite qui dimensionne le stock de securite.")
    avg_daily_recent = fields.Float(
        string="Conso recente/jour", readonly=True, digits='Product Unit')
    trend = fields.Float(
        string="Tendance", readonly=True,
        help="Consommation recente divisee par la consommation moyenne. "
             "Au-dessus de 1 la demande accelere, en dessous elle ralentit.")
    max_daily = fields.Float(
        string="Sortie max/jour", readonly=True, digits='Product Unit')
    adi = fields.Float(
        string="ADI", readonly=True,
        help="Nombre moyen de jours entre deux sorties. 1,00 = sorti tous les jours.")
    cv2 = fields.Float(
        string="CV2", readonly=True,
        help="Carre du coefficient de variation des jours ou le produit est sorti. "
             "Proche de zero, les quantites sont stables.")
    demand_profile = fields.Selection([
        ('regular', "Reguliere"),
        ('erratic', "Erratique"),
        ('intermittent', "Intermittente"),
        ('lumpy', "Sporadique"),
        ('none', "Aucun mouvement"),
    ], string="Profil de demande", readonly=True, index=True)
    days_since_last_sale = fields.Integer(string="Jours sans sortie", readonly=True)
    abc_class = fields.Selection([
        ('a', "A"), ('b', "B"), ('c', "C"),
    ], string="Classe ABC", readonly=True, index=True,
        help="A : les references qui font 80% de la valeur. B : les 15% suivants. "
             "C : le reste.")

    # ------------------------------------------------------------------
    # Politique de stock calculee
    # ------------------------------------------------------------------
    lead_days_used = fields.Integer(string="Delai retenu (jours)", readonly=True)
    consumption = fields.Float(
        string="Conso retenue", readonly=True, digits='Product Unit',
        help="La plus elevee entre la consommation moyenne de la periode et la "
             "consommation recente, pour ne pas sous-doter une reference qui accelere.")
    safety_stock = fields.Float(
        string="Stock de securite", readonly=True, digits='Product Unit')
    reorder_point = fields.Float(
        string="Point de commande", readonly=True, digits='Product Unit',
        help="Quand le stock disponible passe sous ce niveau, il faut commander.")
    target_qty = fields.Float(
        string="Quantite cible", readonly=True, digits='Product Unit',
        help="Niveau auquel remonter le stock lors d'une commande.")

    # ------------------------------------------------------------------
    # Situation et action
    # ------------------------------------------------------------------
    qty_available = fields.Float(
        string="Stock disponible", readonly=True, digits='Product Unit',
        help="Photographie prise au moment du calcul. Le bouton Actualiser le stock "
             "la rafraichit sans relancer toute l'analyse.")
    qty_incoming = fields.Float(
        string="Deja commande", readonly=True, digits='Product Unit',
        help="Quantites attendues sur des receptions non encore validees. "
             "Elles comptent comme du stock a venir : sans cela la reference "
             "serait recommandee a chaque analyse jusqu'a sa livraison.")
    qty_virtual = fields.Float(
        string="Disponible prevu", compute='_compute_action', store=True,
        digits='Product Unit',
        help="Stock disponible augmente de ce qui est deja commande. C'est "
             "cette valeur qui est comparee au point de commande.")
    stockout_days = fields.Integer(
        string="Jours de rupture", readonly=True,
        help="Jours de la periode ou l'article etait a zero. Ils sont exclus "
             "du calcul de la demande moyenne.")
    dow_factor = fields.Float(
        string="Effet jour de semaine", readonly=True, digits=(3, 2),
        help="Rapport entre la demande attendue sur le delai a venir, jour "
             "de semaine par jour de semaine, et la meme duree calculee a "
             "plat. Au-dessus de 1, la periode couverte est chargee.")
    shelf_life_days = fields.Integer(
        string="Duree de vie (jours)", readonly=True,
        help="Duree de conservation de la fiche article. Quand elle est "
             "renseignee, la couverture ne la depasse pas.")
    moq_qty = fields.Float(
        string="Minimum de commande", readonly=True, digits='Product Unit')
    pack_qty = fields.Float(
        string="Conditionnement", readonly=True, digits='Product Unit',
        help="Quantite par colis chez le fournisseur. La quantite proposee "
             "est arrondie a un multiple.")
    qty_to_order = fields.Float(
        string="Qte a commander", compute='_compute_action', store=True,
        digits='Product Unit')
    status = fields.Selection([
        ('to_order', "A commander"),
        ('ok', "Suffisant"),
    ], string="Statut", compute='_compute_action', store=True, index=True)
    coverage_days = fields.Float(
        string="Couverture (jours)", compute='_compute_action', store=True,
        help="Nombre de jours de consommation que le stock disponible represente.")

    urgency = fields.Selection([
        ('critical', "Urgent"),
        ('high', "Prioritaire"),
        ('medium', "A surveiller"),
        ('none', "Sans urgence"),
    ], string="Urgence", compute='_compute_urgency', store=True, index=True,
        help="Croise le manque de couverture avec la regularite des sorties. "
             "Une reference qui sort tous les jours et dont le stock ne tient "
             "pas jusqu'a la prochaine livraison est urgente ; une reference "
             "qui sort une fois par mois ne l'est pas, meme sous son point "
             "de commande.")
    urgency_score = fields.Float(
        string="Score d'urgence", compute='_compute_urgency', store=True,
        help="De 0 a 100. Combine le deficit de couverture face au delai "
             "fournisseur, la regularite des sorties, le poids economique de "
             "la reference et les ruptures deja subies.")
    urgency_reason = fields.Char(
        string="Motif de l'urgence", compute='_compute_urgency', store=True)

    alert = fields.Selection([
        ('rupture', "Rupture probable"),
        ('dormant', "Dormant"),
        ('low_rotation', "Rotation tres faible"),
        ('trend_up', "Hausse forte"),
        ('trend_down', "Baisse forte"),
        ('no_sale', "Aucune sortie"),
    ], string="Alerte", readonly=True, index=True)
    alert_note = fields.Char(string="Detail de l'alerte", readonly=True)

    excluded = fields.Boolean(
        string="Exclue du pilotage",
        help="Coche manuellement pour sortir cette reference des alertes et du "
             "report vers les regles de reapprovisionnement. Conserve d'un calcul "
             "a l'autre.")
    exclusion_reason = fields.Char(string="Motif d'exclusion")
    orderpoint_id = fields.Many2one(
        'stock.warehouse.orderpoint', string="Regle de reapprovisionnement",
        ondelete='set null', readonly=True)
    seller_id = fields.Many2one(
        'res.partner', string="Fournisseur principal", readonly=True, index=True,
        help="Premier fournisseur de la fiche produit. C'est lui qui recevra la "
             "demande de prix generee depuis cette analyse.")
    seller_price = fields.Float(
        string="Prix d'achat", readonly=True,
        help="Prix de la fiche fournisseur, remise deduite, ramene a l'unite de "
             "l'article et a la devise de la societe. Repris a titre indicatif "
             "sur la demande de prix. A confirmer par l'acheteur.")

    # ==================================================================
    # Calculs
    # ==================================================================
    @api.depends('qty_available', 'qty_incoming', 'reorder_point',
                 'target_qty', 'consumption', 'moq_qty')
    def _compute_action(self):
        for rec in self:
            # Le disponible prevu inclut ce qui est deja commande : sans cela
            # une reference commandee mais pas livree reste sous son point de
            # commande et se fait recommander a chaque analyse.
            available = rec.qty_available + rec.qty_incoming
            rec.qty_virtual = available
            raw = max(0.0, rec.target_qty - available)
            rec.qty_to_order = rec._round_to_supplier(raw)
            rec.status = 'to_order' if available <= rec.reorder_point else 'ok'
            rec.coverage_days = (
                available / rec.consumption if rec.consumption > 0 else 0.0)

    # Une reference qui sort tous les jours et dont le stock ne tient pas
    # jusqu'a la livraison manquera a coup sur. Une reference qui sort une
    # fois par mois, sous son point de commande depuis des semaines, ne
    # manquera peut-etre jamais. Les deux apparaissent « a commander » : sans
    # cette distinction, l'acheteur traite une liste ou l'essentiel et
    # l'accessoire ont le meme poids.
    PROFILE_REGULARITY = {
        'regular': 1.0,
        'erratic': 0.75,
        'intermittent': 0.55,
        'lumpy': 0.35,
        'none': 0.0,
    }
    ABC_WEIGHT = {'a': 1.0, 'b': 0.8, 'c': 0.6}

    @api.depends('coverage_days', 'lead_days_used', 'consumption',
                 'presence_rate', 'demand_profile', 'abc_class',
                 'stockout_days')
    def _compute_urgency(self):
        for rec in self:
            rec.urgency_score = 0.0
            rec.urgency = 'none'
            rec.urgency_reason = False
            if rec.consumption <= 0 or rec.demand_profile == 'none':
                continue

            # Part du delai qui n'est pas couverte. 1 = stock nul, 0 = le
            # stock tient jusqu'a la livraison, negatif = confortable.
            horizon = (rec.lead_days_used or 1) + 1
            deficit = (horizon - rec.coverage_days) / horizon
            if deficit <= 0:
                continue

            # Regularite : le profil donne la nature des sorties, le taux de
            # presence leur frequence reelle. On retient le plus prudent des
            # deux pour ne pas surestimer une reference au profil flatteur
            # mais qui n'est sortie que quelques jours.
            regularite = min(
                self.PROFILE_REGULARITY.get(rec.demand_profile, 0.5),
                0.25 + 0.75 * min(max(rec.presence_rate, 0.0), 1.0))
            poids = self.ABC_WEIGHT.get(rec.abc_class, 0.6)
            # Une reference qui a deja manque manquera de nouveau : le
            # dimensionnement en place n'a pas suffi.
            recidive = 1.0 + min(rec.stockout_days, 10) / 20.0

            score = 100.0 * min(deficit, 1.0) * regularite * poids * recidive
            rec.urgency_score = min(round(score, 1), 100.0)

            if rec.urgency_score >= 55:
                rec.urgency = 'critical'
            elif rec.urgency_score >= 35:
                rec.urgency = 'high'
            elif rec.urgency_score >= 18:
                rec.urgency = 'medium'
            else:
                rec.urgency = 'none'
            if rec.urgency != 'none':
                rec.urgency_reason = rec._urgency_reason(deficit)

    def _urgency_reason(self, deficit):
        """Phrase qui dit pourquoi cette reference passe devant les autres."""
        self.ensure_one()
        motifs = []
        delai = self.lead_days_used
        manque = delai - self.coverage_days
        if manque > 0:
            motifs.append(_(
                "il manque %(m)s jour(s) de stock pour tenir le delai de "
                "%(d)s jour(s)", m=round(manque, 1), d=delai))
        else:
            motifs.append(_("le stock arrive au terme du delai fournisseur"))
        if self.demand_profile == 'regular':
            motifs.append(_("sortie reguliere"))
        elif self.presence_rate >= 0.7:
            motifs.append(_("sortie %(p)s%% des jours",
                            p=round(self.presence_rate * 100)))
        if self.stockout_days:
            motifs.append(_("deja %(s)s jour(s) de rupture sur la periode",
                            s=self.stockout_days))
        if self.abc_class == 'a':
            motifs.append(_("classe A"))
        return " ; ".join(motifs)

    def _round_to_supplier(self, quantity):
        """Arrondi a la quantite minimale de commande et au conditionnement.

        Proposer 7 unites quand le fournisseur vend par carton de 12 oblige
        l'acheteur a recorriger chaque ligne, et le chiffre calcule perd sa
        credibilite."""
        self.ensure_one()
        if quantity <= 0:
            return 0.0
        if not self.company_id.reappro_respect_supplier_moq:
            return quantity
        if self.moq_qty and quantity < self.moq_qty:
            quantity = self.moq_qty
        multiple = self.pack_qty
        if multiple and multiple > 0:
            quantity = math.ceil(quantity / multiple) * multiple
        return quantity

    # ==================================================================
    # Collecte de la demande
    # ==================================================================
    def _fetch_daily_demand(self, company, warehouse, date_from, date_to, source):
        """Retourne {product_id: {date: [qty, amount, nb_lignes]}}.

        La date est ramenee dans le fuseau de l'utilisateur : une vente de 23h30
        doit compter sur la journee commerciale ou elle a eu lieu, pas sur la
        suivante en UTC.
        """
        tz = self.env.user.tz or 'UTC'
        # Fenetre elargie d'un jour de chaque cote : le filtre porte sur des
        # horodatages UTC alors que le regroupement se fait en heure locale.
        # Les journees hors periode sont ignorees a la reconstruction des series.
        dt_from = datetime.combine(date_from - timedelta(days=1), time.min)
        dt_to = datetime.combine(date_to + timedelta(days=2), time.min)
        params = [tz, company.id, dt_from, dt_to]

        if source == 'pos':
            query = """
                SELECT l.product_id AS pid,
                       (o.date_order AT TIME ZONE 'UTC' AT TIME ZONE %s)::date AS d,
                       SUM(l.qty) AS qty,
                       SUM(l.price_subtotal_incl) AS amount,
                       COUNT(*) AS nb
                  FROM pos_order_line l
                  JOIN pos_order o ON o.id = l.order_id
                  JOIN pos_session s ON s.id = o.session_id
                  JOIN pos_config c ON c.id = s.config_id
                  LEFT JOIN stock_picking_type pt ON pt.id = c.picking_type_id
                 WHERE o.company_id = %s
                   AND o.state IN ('paid', 'done', 'invoiced')
                   AND o.date_order >= %s AND o.date_order < %s
                   AND pt.warehouse_id = %s
                 GROUP BY l.product_id, d
            """
            params.append(warehouse.id)
        elif source == 'consumption':
            # Matieres premieres : la demande n'est pas une vente mais une
            # sortie vers la production. Deux formes possibles selon que la
            # fabrication passe par des ordres de fabrication (destination
            # « production ») ou par de simples transferts vers les entrepots
            # de transformation (destination interne hors de l'entrepot).
            prefix = (warehouse.view_location_id.parent_path or '') + '%'
            query = """
                SELECT m.product_id AS pid,
                       (m.date AT TIME ZONE 'UTC' AT TIME ZONE %s)::date AS d,
                       SUM(CASE WHEN src.usage = 'production'
                                THEN -m.quantity ELSE m.quantity END) AS qty,
                       0 AS amount,
                       COUNT(*) AS nb
                  FROM stock_move m
                  JOIN stock_location src ON src.id = m.location_id
                  JOIN stock_location dst ON dst.id = m.location_dest_id
                 WHERE m.company_id = %s
                   AND m.state = 'done'
                   AND m.date >= %s AND m.date < %s
                   AND (
                        (src.parent_path LIKE %s AND dst.parent_path NOT LIKE %s
                         AND dst.usage IN ('production', 'internal', 'customer'))
                     OR (dst.parent_path LIKE %s AND src.parent_path NOT LIKE %s
                         AND src.usage = 'production')
                   )
                 GROUP BY m.product_id, d
            """
            params.extend([prefix, prefix, prefix, prefix])
        else:
            prefix = (warehouse.view_location_id.parent_path or '') + '%'
            query = """
                SELECT m.product_id AS pid,
                       (m.date AT TIME ZONE 'UTC' AT TIME ZONE %s)::date AS d,
                       SUM(CASE WHEN dst.usage = 'customer'
                                THEN m.quantity ELSE -m.quantity END) AS qty,
                       0 AS amount,
                       COUNT(*) AS nb
                  FROM stock_move m
                  JOIN stock_location src ON src.id = m.location_id
                  JOIN stock_location dst ON dst.id = m.location_dest_id
                 WHERE m.company_id = %s
                   AND m.state = 'done'
                   AND m.date >= %s AND m.date < %s
                   AND ((src.usage = 'internal' AND dst.usage = 'customer')
                     OR (src.usage = 'customer' AND dst.usage = 'internal'))
                   AND (src.parent_path LIKE %s OR dst.parent_path LIKE %s)
                 GROUP BY m.product_id, d
            """
            params.extend([prefix, prefix])

        self.env.cr.execute(query, params)
        demand = {}
        for row in self.env.cr.dictfetchall():
            demand.setdefault(row['pid'], {})[row['d']] = (
                row['qty'] or 0.0, row['amount'] or 0.0, row['nb'] or 0)
        return demand

    def _fetch_daily_delta(self, company, warehouse, date_from, date_to):
        """Variation nette de stock par produit et par jour dans l'entrepot.

        Sert a reconstituer le stock de fin de journee en remontant le temps
        depuis le stock actuel, pour savoir quels jours l'article etait en
        rupture. Tous les mouvements comptent, entrees comme sorties.
        """
        tz = self.env.user.tz or 'UTC'
        prefix = (warehouse.view_location_id.parent_path or '') + '%'
        # On remonte depuis le stock d'aujourd'hui : la fenetre doit donc
        # couvrir aussi les jours posterieurs a la periode analysee.
        last_day = max(date_to, fields.Date.context_today(self))
        dt_from = datetime.combine(date_from - timedelta(days=1), time.min)
        dt_to = datetime.combine(last_day + timedelta(days=2), time.min)
        self.env.cr.execute("""
            SELECT m.product_id AS pid,
                   (m.date AT TIME ZONE 'UTC' AT TIME ZONE %s)::date AS d,
                   SUM(CASE WHEN dst.parent_path LIKE %s
                            THEN m.quantity ELSE -m.quantity END) AS delta
              FROM stock_move m
              JOIN stock_location src ON src.id = m.location_id
              JOIN stock_location dst ON dst.id = m.location_dest_id
             WHERE m.company_id = %s
               AND m.state = 'done'
               AND m.date >= %s AND m.date < %s
               AND ((src.parent_path LIKE %s) <> (dst.parent_path LIKE %s))
             GROUP BY m.product_id, d
        """, [tz, prefix, company.id, dt_from, dt_to, prefix, prefix])
        deltas = {}
        for row in self.env.cr.dictfetchall():
            deltas.setdefault(row['pid'], {})[row['d']] = row['delta'] or 0.0
        return deltas

    @staticmethod
    def _stockout_flags(all_days, deltas, stock_now, today):
        """Jours ou l'article etait a zero, reconstitues a rebours.

        On part du stock d'aujourd'hui et on remonte jour par jour : le stock
        de cloture de la veille vaut celui du jour moins la variation du
        jour. Le but n'est pas de refaire la comptabilite matiere mais de
        reperer les journees sans marchandise, ou le zero de ventes ne
        traduit pas une absence de demande.
        """
        if not all_days:
            return []
        end_of_day = {}
        stock = stock_now
        cursor = max(all_days[-1], today)
        first = all_days[0]
        while cursor >= first:
            end_of_day[cursor] = stock
            stock -= deltas.get(cursor, 0.0)
            cursor -= timedelta(days=1)
        return [end_of_day.get(day, 0.0) <= 0 for day in all_days]

    # ==================================================================
    # Statistiques
    # ==================================================================
    @staticmethod
    def _series_stats(series, period_days, recent_days, stockout=None):
        """series : liste des quantites jour par jour, zeros inclus.

        `stockout` : liste de booleens de meme longueur marquant les jours
        sans marchandise. Ces jours sont retires des moyennes : leur zero ne
        traduit pas une absence de demande mais une demande empechee, et le
        compter reviendrait a apprendre a sous-doter ce qui manque le plus.
        """
        stockout = stockout or [False] * len(series)
        available = [q for q, out in zip(series, stockout) if not out]
        # Si tout etait en rupture, on ne peut rien deduire : on retombe sur
        # la serie brute plutot que de diviser par zero.
        if not available:
            available = list(series)
        avail_days = len(available) or 1

        total = sum(series)
        positives = [q for q in series if q > 0]
        days_with_sale = len(positives)
        avg = sum(available) / avail_days

        variance = sum((q - avg) ** 2 for q in available) / avail_days
        stddev = math.sqrt(variance)

        window = min(recent_days, period_days) or 1
        recent_pairs = list(zip(series, stockout))[-window:]
        recent_available = [q for q, out in recent_pairs if not out]
        avg_recent = (sum(recent_available) / len(recent_available)
                      if recent_available else avg)

        if positives:
            mean_pos = sum(positives) / days_with_sale
            var_pos = sum((q - mean_pos) ** 2 for q in positives) / days_with_sale
            cv2 = (var_pos / (mean_pos ** 2)) if mean_pos else 0.0
        else:
            mean_pos = 0.0
            cv2 = 0.0

        adi = (period_days / days_with_sale) if days_with_sale else float(period_days)

        since = period_days
        for idx in range(period_days - 1, -1, -1):
            if series[idx] > 0:
                since = period_days - 1 - idx
                break

        return {
            'qty_sold': total,
            'days_with_sale': days_with_sale,
            'presence_rate': days_with_sale / period_days if period_days else 0.0,
            'avg_daily': avg,
            'stddev_daily': stddev,
            'avg_daily_recent': avg_recent,
            'trend': (avg_recent / avg) if avg else 0.0,
            'max_daily': max(series) if series else 0.0,
            'adi': adi,
            'cv2': cv2,
            'days_since_last_sale': since,
            'stockout_days': sum(1 for out in stockout if out),
        }

    @staticmethod
    def _dow_profile(series, all_days, stockout=None):
        """Coefficient par jour de semaine : demande moyenne du jour rapportee
        a la demande moyenne generale. Renvoie sept coefficients, lundi en
        tete. Les jours de rupture sont ecartes, sinon le profil hériterait
        des trous d'approvisionnement."""
        stockout = stockout or [False] * len(series)
        buckets = {i: [] for i in range(7)}
        for qty, day, out in zip(series, all_days, stockout):
            if not out:
                buckets[day.weekday()].append(qty)
        overall = [q for values in buckets.values() for q in values]
        mean = (sum(overall) / len(overall)) if overall else 0.0
        if mean <= 0:
            return [1.0] * 7
        profile = []
        for i in range(7):
            values = buckets[i]
            profile.append((sum(values) / len(values) / mean) if values else 1.0)
        return profile

    @staticmethod
    def _expected_demand(avg_daily, profile, start_date, nb_days):
        """Demande attendue sur les `nb_days` a venir, jour de semaine par
        jour de semaine. Une moyenne plate sous-dote les veilles de pic."""
        if nb_days <= 0:
            return 0.0
        if not profile:
            return avg_daily * nb_days
        total = 0.0
        for offset in range(nb_days):
            day = start_date + timedelta(days=offset)
            total += avg_daily * profile[day.weekday()]
        return total

    @staticmethod
    def _demand_profile(stats, adi_max, cv2_max):
        if stats['days_with_sale'] == 0:
            return 'none'
        if stats['adi'] < adi_max:
            return 'regular' if stats['cv2'] < cv2_max else 'erratic'
        return 'intermittent' if stats['cv2'] < cv2_max else 'lumpy'

    @staticmethod
    def _source_words(source):
        """Vocabulaire de la source analysee.

        Un entrepot de matieres premieres ne vend rien : lui annoncer
        « aucune vente sur la periode » est faux et fait douter de tout le
        reste du document. Les messages parlent de ce qui se passe vraiment
        dans cet entrepot.
        """
        return {
            'pos': {
                'nom': "vente", 'pluriel': "ventes", 'participe': "Vendue"},
            'stock': {
                'nom': "sortie", 'pluriel': "sorties", 'participe': "Sortie"},
            'consumption': {
                'nom': "consommation", 'pluriel': "consommations",
                'participe': "Consommee"},
        }.get(source, {
            'nom': "sortie", 'pluriel': "sorties", 'participe': "Sortie"})

    @staticmethod
    def _alert_for(stats, company, source='stock'):
        """Ordre volontaire : la rupture prime sur tout le reste."""
        mots = ReapproAnalysis._source_words(source)
        if stats['qty_sold'] <= 0:
            return 'no_sale', ("Aucune %s sur la periode analysee"
                               % mots['nom'])
        since = stats['days_since_last_sale']
        if (stats['presence_rate'] >= company.reappro_presence_min
                and company.reappro_rupture_days <= since < company.reappro_dormant_days):
            return 'rupture', (
                "%s %d%% des jours, plus aucune %s depuis %d jours : "
                "coupure anormale sur une reference reguliere"
                % (mots['participe'], round(stats['presence_rate'] * 100),
                   mots['nom'], since))
        if since >= company.reappro_dormant_days:
            return 'dormant', ("Aucune %s depuis %d jours"
                               % (mots['nom'], since))
        if stats['days_with_sale'] < company.reappro_low_rotation_days:
            return 'low_rotation', (
                "Seulement %d jour(s) de %s sur la periode"
                % (stats['days_with_sale'], mots['nom']))
        if stats['trend'] >= company.reappro_trend_up:
            return 'trend_up', (
                "La demande recente vaut %.1f fois la moyenne de la periode"
                % stats['trend'])
        if stats['trend'] <= company.reappro_trend_down and stats['trend'] > 0:
            return 'trend_down', (
                "La demande recente ne vaut que %.0f%% de la moyenne de la periode"
                % (stats['trend'] * 100))
        return False, False

    # ==================================================================
    # Delais fournisseurs
    # ==================================================================
    def _supplier_info(self, products, company):
        """Fournisseur principal, delai et prix par produit.

        Le fournisseur principal est le premier de la liste au sens d'Odoo,
        c'est-a-dire le mieux classe par sequence. Le delai retenu est en
        revanche le plus court parmi tous les fournisseurs referencies : c'est
        celui qu'on peut esperer en cas de tension.

        Prix et minimum de commande sont ramenes a l'unite de l'article, et le
        prix a la devise de la societe : un fournisseur peut coter au carton
        ou en dollars, alors que toute l'analyse compte en unites de stock et
        en monnaie de la societe.
        """
        result = {}
        if not products:
            return result
        sellers = self.env['product.supplierinfo'].sudo().search([
            ('product_tmpl_id', 'in', products.product_tmpl_id.ids),
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ], order='sequence, id')
        today = fields.Date.context_today(self)
        by_tmpl = {}
        for seller in sellers:
            tmpl = seller.product_tmpl_id
            entry = by_tmpl.get(tmpl.id)
            if entry is None:
                entry = by_tmpl[tmpl.id] = {
                    'partner': seller.partner_id,
                    # price_discounted est deja dans l'unite de l'article,
                    # remise fournisseur deduite.
                    'price': seller.currency_id._convert(
                        seller.price_discounted, company.currency_id,
                        company, today, round=False),
                    'delay': None,
                    'min_qty': seller.product_uom_id._compute_quantity(
                        seller.min_qty or 0.0, tmpl.uom_id),
                }
            if seller.delay and (entry['delay'] is None or seller.delay < entry['delay']):
                entry['delay'] = int(seller.delay)
        for product in products:
            entry = by_tmpl.get(product.product_tmpl_id.id)
            if entry:
                result[product.id] = entry
        return result

    # ==================================================================
    # Moteur principal
    # ==================================================================
    @api.model
    @api.model
    def source_diagnostic(self, company, warehouse, date_from, date_to,
                          source=None):
        """Message d'avertissement quand la source retenue ne voit rien.

        Un entrepot de matieres premieres pilote sur les ventes ne remonte
        aucune demande : tous ses articles paraissent dormants et rien n'est
        jamais propose a la commande. L'analyse aboutit sans erreur, ce qui
        rend la mauvaise configuration invisible. On la nomme.
        """
        source = source or warehouse._reappro_source()
        labels = dict(warehouse._fields['reappro_source'].selection)
        alternatives = []
        for autre in ('pos', 'stock', 'consumption'):
            if autre == source:
                continue
            demande = self._fetch_daily_demand(
                company, warehouse, date_from, date_to, autre)
            if demande:
                alternatives.append((labels.get(autre, autre), len(demande)))
        if not alternatives:
            return False
        detail = ", ".join(
            _("%(s)s (%(n)s article(s))", s=nom, n=nombre)
            for nom, nombre in alternatives)
        return _(
            "%(w)s : aucune demande trouvee avec la source « %(s)s », alors "
            "que %(d)s en voit. Corrigez la source sur la fiche entrepot "
            "(Inventaire > Configuration > Entrepots), sinon cet entrepot "
            "restera vide a chaque calcul.",
            w=warehouse.display_name, s=labels.get(source, source), d=detail)

    def run_analysis(self, company, warehouse, date_from, date_to, source=None):
        """Recalcule l'analyse pour une societe et un entrepot. Renvoie le recordset."""
        company = company or self.env.company
        # La source se decide au niveau de l'entrepot : la superette se pilote
        # sur la caisse, le magasin de matieres premieres sur la consommation.
        source = source or warehouse._reappro_source()
        if date_from > date_to:
            raise UserError(_("La date de debut doit preceder la date de fin."))
        period_days = (date_to - date_from).days + 1
        if period_days < 14:
            raise UserError(_(
                "La periode analysee doit couvrir au moins 14 jours pour que les "
                "calculs aient un sens. Periode demandee : %s jours.") % period_days)

        demand = self._fetch_daily_demand(company, warehouse, date_from, date_to, source)
        products = self.env['product.product'].browse(list(demand.keys())).exists()
        products = products.filtered('is_storable')

        # Categories mises de cote : produits finis fabriques sur place, dont le
        # reapprovisionnement se joue sur les matieres premieres.
        excluded = (company.reappro_excluded_categ_ids
                    | warehouse.reappro_excluded_categ_ids)
        banned_ids = []
        if excluded:
            banned_ids = self.env['product.category'].search(
                [('id', 'child_of', excluded.ids)]).ids
            banned = set(banned_ids)
            products = products.filtered(lambda p: p.categ_id.id not in banned)

        # Filtre positif : un entrepot peut ne suivre que certaines familles.
        if warehouse.reappro_categ_ids:
            kept = set(self.env['product.category'].search(
                [('id', 'child_of', warehouse.reappro_categ_ids.ids)]).ids)
            products = products.filtered(lambda p: p.categ_id.id in kept)

        # Les produits finis fabriques sur place n'ont pas de fournisseur :
        # leur reapprovisionnement se joue sur les matieres premieres.
        if company.reappro_purchased_only:
            products = products.filtered(lambda p: p.seller_ids)

        suppliers = self._supplier_info(products, company)

        all_days = [date_from + timedelta(days=i) for i in range(period_days)]
        z = company.reappro_service_z
        cover = company.reappro_cover_days
        recent = company.reappro_recent_days
        default_delay = max(company.reappro_lead_days, 1)

        stock_by_product = self._available_quantities(products, warehouse)
        incoming_by_product = ({}
                               if not company.reappro_deduct_incoming
                               else self._incoming_quantities(products, warehouse))
        deltas = ({} if not company.reappro_ignore_stockout_days
                  else self._fetch_daily_delta(company, warehouse,
                                               date_from, date_to))
        seller_tmpls = set(products.filtered(lambda p: p.seller_ids).product_tmpl_id.ids)
        today = fields.Date.context_today(self)

        # Profil hebdomadaire de reference : sert de repli pour les articles
        # dont l'historique est trop maigre pour en tirer un profil propre.
        house_series = [0.0] * period_days
        for per_day in demand.values():
            for idx, day in enumerate(all_days):
                house_series[idx] += per_day.get(day, (0.0, 0.0, 0))[0]
        house_profile = (self._dow_profile(house_series, all_days)
                         if company.reappro_use_dow_profile else None)

        rows = []
        for product in products:
            per_day = demand.get(product.id, {})
            series = [per_day.get(day, (0.0, 0.0, 0))[0] for day in all_days]
            series = [q if q > 0 else 0.0 for q in series]
            stock_now = stock_by_product.get(product.id, 0.0)
            stockout = (self._stockout_flags(all_days,
                                             deltas.get(product.id, {}),
                                             stock_now, today)
                        if company.reappro_ignore_stockout_days else None)
            stats = self._series_stats(series, period_days, recent, stockout)
            amount = sum(per_day.get(day, (0.0, 0.0, 0))[1] for day in all_days)
            nb_lines = sum(per_day.get(day, (0.0, 0.0, 0))[2] for day in all_days)
            if source in ('stock', 'consumption'):
                amount = stats['qty_sold'] * (product.lst_price or 0.0)

            supplier = suppliers.get(product.id) or {}
            lead = default_delay
            if company.reappro_use_supplier_delay and supplier.get('delay'):
                lead = supplier['delay']
            consumption = max(stats['avg_daily'], stats['avg_daily_recent'])

            # Couverture ramenee a la duree de vie : couvrir plus longtemps
            # qu'un produit ne se conserve fabrique de l'invendu.
            shelf_life = self._shelf_life(product)
            cover_used = cover
            if company.reappro_cap_cover_by_shelf_life and shelf_life:
                cover_used = min(cover, shelf_life)

            profile = None
            if company.reappro_use_dow_profile:
                profile = (self._dow_profile(series, all_days, stockout)
                           if stats['days_with_sale']
                           >= company.reappro_dow_min_days
                           else house_profile)
            need_lead = self._expected_demand(consumption, profile, today, lead)
            need_total = self._expected_demand(
                consumption, profile, today, lead + cover_used)
            flat_lead = consumption * lead

            safety = math.ceil(z * stats['stddev_daily'] * math.sqrt(lead))
            reorder = math.ceil(need_lead + safety)
            target = math.ceil(need_total + safety)
            alert, note = self._alert_for(stats, company, source)

            vals = dict(stats)
            vals.update({
                'product_id': product.id,
                'company_id': company.id,
                'warehouse_id': warehouse.id,
                'is_purchased': product.product_tmpl_id.id in seller_tmpls,
                'date_from': date_from,
                'date_to': date_to,
                'period_days': period_days,
                'source': source,
                'compute_date': fields.Datetime.now(),
                'amount_sold': amount,
                'nb_lines': nb_lines,
                'demand_profile': self._demand_profile(
                    stats, company.reappro_adi_max, company.reappro_cv2_max),
                'lead_days_used': lead,
                'consumption': consumption,
                'safety_stock': safety,
                'reorder_point': reorder,
                'target_qty': target,
                'qty_available': stock_now,
                'qty_incoming': incoming_by_product.get(product.id, 0.0),
                'dow_factor': (need_lead / flat_lead) if flat_lead > 0 else 1.0,
                'shelf_life_days': shelf_life,
                'moq_qty': supplier.get('min_qty', 0.0),
                'pack_qty': self._packaging_qty(product),
                'seller_id': supplier.get('partner').id if supplier.get('partner') else False,
                'seller_price': supplier.get('price', 0.0),
                'alert': alert,
                'alert_note': note,
            })
            rows.append(vals)

        self._assign_abc(rows)

        # Les lignes d'une categorie devenue exclue sont supprimees, pas remises a
        # zero : les garder laisserait croire que la reference ne se vend plus.
        if banned_ids:
            self.search([
                ('company_id', '=', company.id),
                ('warehouse_id', '=', warehouse.id),
                ('categ_id', 'in', banned_ids),
            ]).unlink()

        records = self._upsert(company, warehouse, rows)

        if company.reappro_auto_orderpoint:
            records.filtered(lambda r: not r.excluded)._sync_orderpoint()

        _logger.info(
            "reappro_pos : %s references analysees pour %s / %s (%s jours, source %s)",
            len(records), company.name, warehouse.name, period_days, source)
        return records

    @staticmethod
    def _assign_abc(rows):
        total = sum(r['amount_sold'] for r in rows) or 0.0
        if total <= 0:
            for row in rows:
                row['abc_class'] = 'c'
            return
        cumulated = 0.0
        for row in sorted(rows, key=lambda r: -r['amount_sold']):
            cumulated += row['amount_sold']
            share = cumulated / total
            row['abc_class'] = 'a' if share <= 0.80 else ('b' if share <= 0.95 else 'c')

    def _available_quantities(self, products, warehouse):
        """Stock disponible par produit dans l'entrepot.

        Lecture directe des quants plutot que du champ qty_available : la cle de
        contexte qui filtre par entrepot a change de nom d'une version a l'autre,
        et la societe compte plusieurs entrepots. Le domaine ci-dessous est
        explicite et donne le meme resultat que qty_available restreint a
        l'entrepot.
        """
        if not products:
            return {}
        groups = self.env['stock.quant'].sudo()._read_group(
            [('product_id', 'in', products.ids),
             ('location_id', 'child_of', warehouse.view_location_id.id),
             ('location_id.usage', 'in', ('internal', 'transit'))],
            ['product_id'], ['quantity:sum'])
        return {product.id: quantity for product, quantity in groups}

    def _incoming_quantities(self, products, warehouse):
        """Quantites attendues sur les receptions non encore validees.

        On lit les mouvements plutot que le champ `incoming_qty` du produit :
        ce dernier ne se restreint pas a un entrepot, et la societe en compte
        plusieurs.
        """
        if not products:
            return {}
        groups = self.env['stock.move'].sudo()._read_group(
            [('product_id', 'in', products.ids),
             ('state', 'not in', ('done', 'cancel', 'draft')),
             ('location_dest_id', 'child_of', warehouse.view_location_id.id),
             ('location_id.usage', 'not in', ('internal', 'transit'))],
            ['product_id'], ['product_uom_qty:sum'])
        return {product.id: qty for product, qty in groups}

    @staticmethod
    def _shelf_life(product):
        """Duree de conservation, quand le module de peremption est actif."""
        tmpl = product.product_tmpl_id
        for field_name in ('expiration_time', 'use_time', 'life_time'):
            if field_name in tmpl._fields:
                value = tmpl[field_name]
                if value:
                    return int(value)
        return 0

    @staticmethod
    def _packaging_qty(product):
        """Quantite par colis, si des conditionnements sont definis."""
        if 'packaging_ids' not in product._fields:
            return 0.0
        packs = product.packaging_ids.filtered(lambda p: p.qty > 0)
        return min(packs.mapped('qty')) if packs else 0.0

    def _upsert(self, company, warehouse, rows):
        existing = self.with_context(active_test=False).search([
            ('company_id', '=', company.id),
            ('warehouse_id', '=', warehouse.id),
        ])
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

        # Les references qui n'ont plus aucune vente sur la periode restent
        # visibles, remises a zero : leur disparition est une information.
        if by_product:
            stale = self.browse([rec.id for rec in by_product.values()])
            mots = self._source_words(
                rows[0]['source'] if rows else warehouse._reappro_source())
            stale.write({
                'date_from': rows[0]['date_from'] if rows else False,
                'date_to': rows[0]['date_to'] if rows else False,
                'period_days': rows[0]['period_days'] if rows else 0,
                'compute_date': fields.Datetime.now(),
                'qty_sold': 0.0, 'amount_sold': 0.0, 'nb_lines': 0,
                'days_with_sale': 0, 'presence_rate': 0.0,
                'avg_daily': 0.0, 'stddev_daily': 0.0, 'avg_daily_recent': 0.0,
                'trend': 0.0, 'max_daily': 0.0, 'cv2': 0.0,
                'adi': rows[0]['period_days'] if rows else 0,
                'demand_profile': 'none',
                'days_since_last_sale': rows[0]['period_days'] if rows else 0,
                'consumption': 0.0, 'safety_stock': 0.0,
                'reorder_point': 0.0, 'target_qty': 0.0,
                'stockout_days': 0, 'dow_factor': 1.0,
                'abc_class': 'c',
                'alert': 'no_sale',
                'alert_note': ("Aucune %s sur la periode analysee"
                               % mots['nom']),
            })
            touched |= stale
        return touched

    # ==================================================================
    # Regles de reapprovisionnement natives
    # ==================================================================
    def _sync_orderpoint(self):
        """Cree ou met a jour la regle de reappro Odoo avec les valeurs calculees."""
        Orderpoint = self.env['stock.warehouse.orderpoint']
        for rec in self:
            if rec.excluded or not rec.product_id.is_storable:
                continue
            orderpoint = rec.orderpoint_id
            if not orderpoint:
                orderpoint = Orderpoint.search([
                    ('product_id', '=', rec.product_id.id),
                    ('warehouse_id', '=', rec.warehouse_id.id),
                    ('company_id', '=', rec.company_id.id),
                ], limit=1)
            if orderpoint:
                orderpoint.write({
                    'product_min_qty': rec.reorder_point,
                    'product_max_qty': rec.target_qty,
                })
            else:
                orderpoint = Orderpoint.create({
                    'product_id': rec.product_id.id,
                    'warehouse_id': rec.warehouse_id.id,
                    'location_id': rec.warehouse_id.lot_stock_id.id,
                    'company_id': rec.company_id.id,
                    'product_min_qty': rec.reorder_point,
                    'product_max_qty': rec.target_qty,
                    'trigger': 'manual',
                })
            rec.orderpoint_id = orderpoint

    def action_sync_orderpoint(self):
        blocked = self.filtered('excluded')
        if blocked:
            raise UserError(_(
                "Ces references sont exclues du pilotage, retirez d'abord la case "
                "Exclue du pilotage :\n%s") % "\n".join(
                    blocked.mapped('product_id.display_name')[:10]))
        self._sync_orderpoint()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Regles mises a jour"),
                'message': _("%s regle(s) de reapprovisionnement synchronisee(s).") % len(self),
                'type': 'success',
                'sticky': False,
            },
        }

    def action_refresh_stock(self):
        """Rafraichit la photographie du stock et des commandes en cours,
        sans relancer l'analyse.

        Appelee toutes les cinq minutes : on n'ecrit que ce qui a change.
        Reecrire une valeur identique declencherait pour rien le recalcul du
        statut, de la couverture et de l'urgence sur toute la base.
        """
        modifiees = 0
        for warehouse in self.mapped('warehouse_id'):
            records = self.filtered(lambda r: r.warehouse_id == warehouse)
            products = records.mapped('product_id')
            quantities = self._available_quantities(products, warehouse)
            incoming = {}
            if warehouse.company_id.reappro_deduct_incoming:
                incoming = self._incoming_quantities(products, warehouse)
            arrondi = warehouse.company_id.currency_id.rounding or 0.01
            for rec in records:
                stock = quantities.get(rec.product_id.id, 0.0)
                attendu = incoming.get(rec.product_id.id, 0.0)
                vals = {}
                if float_compare(stock, rec.qty_available,
                                 precision_rounding=arrondi) != 0:
                    vals['qty_available'] = stock
                if float_compare(attendu, rec.qty_incoming,
                                 precision_rounding=arrondi) != 0:
                    vals['qty_incoming'] = attendu
                if vals:
                    rec.write(vals)
                    modifiees += 1
        return modifiees

    @api.model
    def action_recompute_all(self):
        """Relance l'analyse complete sur tous les entrepots de la societe,
        avec la periode habituelle, sans repasser par l'assistant."""
        company = self.env.company
        warehouses = self.env['stock.warehouse'].search(
            [('company_id', '=', company.id)])
        if not warehouses:
            raise UserError(_(
                "Aucun entrepot n'est defini pour %s.") % company.name)
        today = fields.Date.context_today(self)
        date_from = today - timedelta(
            days=max(company.reappro_period_days, 14))
        lignes = self.browse()
        muets = []
        for warehouse in warehouses:
            resultat = self.with_company(company).run_analysis(
                company, warehouse, date_from, today)
            lignes |= resultat
            if not resultat:
                message = self.source_diagnostic(
                    company, warehouse, date_from, today)
                if message:
                    muets.append(message)
        if company.reappro_auto_orderpoint:
            lignes.filtered(lambda r: not r.excluded)._sync_orderpoint()

        if muets:
            texte = "\n\n".join(muets)
            genre = 'warning'
        else:
            texte = _(
                "%(l)s ligne(s) recalculee(s) sur %(w)s entrepot(s), "
                "periode du %(a)s au %(b)s.",
                l=len(lignes), w=len(warehouses),
                a=date_from.strftime('%d/%m/%Y'), b=today.strftime('%d/%m/%Y'))
            genre = 'success'
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Analyse recalculee"),
                'message': texte,
                'type': genre,
                'sticky': genre == 'warning',
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def action_view_orderpoint(self):
        self.ensure_one()
        if not self.orderpoint_id:
            raise UserError(_("Aucune regle de reapprovisionnement liee a cette ligne."))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'stock.warehouse.orderpoint',
            'res_id': self.orderpoint_id.id,
            'view_mode': 'form',
            'views': [[False, 'form']],
            'target': 'current',
        }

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

    # ==================================================================
    # Commande fournisseur
    # ==================================================================
    def action_create_purchase_orders(self):
        """Cree une demande de prix en brouillon par fournisseur et par entrepot.

        Rien n'est confirme : l'acheteur relit les quantites et les prix, puis
        valide lui-meme. Les references sans fournisseur sur la fiche produit
        sont laissees de cote et signalees, plutot que de bloquer tout le lot.
        """
        candidates = self.filtered(lambda r: not r.excluded and r.qty_to_order > 0)
        if not candidates:
            raise UserError(_(
                "Aucune des lignes selectionnees n'a de quantite a commander.\n\n"
                "Verifiez que le stock disponible est a jour : le bouton "
                "Actualiser le stock le rafraichit sans relancer l'analyse."))

        orphans = candidates.filtered(lambda r: not r.seller_id)
        to_order = candidates - orphans

        # Une reference deja portee par une demande de prix ouverte n'est pas
        # recommandee : sans ce garde-fou, un second clic double la commande.
        pending = set()
        if to_order:
            for line in self.env['purchase.order.line'].search([
                ('product_id', 'in', to_order.product_id.ids),
                ('order_id.state', 'in', ('draft', 'sent', 'to approve')),
                ('order_id.partner_id', 'in', to_order.seller_id.ids),
            ]):
                pending.add((line.order_id.partner_id.id, line.product_id.id))
        already = to_order.filtered(
            lambda r: (r.seller_id.id, r.product_id.id) in pending)
        to_order -= already

        if not to_order and already:
            raise UserError(_(
                "Toutes les references selectionnees figurent deja sur une demande "
                "de prix en brouillon, envoyee ou en attente d'approbation, chez "
                "le meme fournisseur.\n\n"
                "Consultez Achats > Demandes de prix : elles y sont sans doute "
                "deja, notamment si un clic precedent s'est termine par une erreur "
                "d'affichage."))
        if not to_order:
            raise UserError(_(
                "Aucun fournisseur n'est renseigne sur les fiches produit "
                "selectionnees. Completez l'onglet Achat de la fiche produit, "
                "puis relancez.\n\n%s") % "\n".join(
                    orphans.mapped('product_id.display_name')[:15]))

        grouped = {}
        for rec in to_order:
            grouped.setdefault(
                (rec.seller_id, rec.warehouse_id, rec.company_id), []).append(rec)

        Purchase = self.env['purchase.order']
        orders = Purchase.browse()
        now = fields.Datetime.now()
        origin = _("Reapprovisionnement du %s") % fields.Date.context_today(self)

        for (partner, warehouse, company), records in grouped.items():
            if not warehouse.in_type_id:
                raise UserError(_(
                    "L'entrepot %s n'a pas de type d'operation de reception. "
                    "Impossible d'y rattacher une commande d'achat.") % warehouse.name)
            # La commande est libellee dans la devise d'achat du fournisseur,
            # alors que les prix de l'analyse sont en monnaie de la societe.
            currency = (partner.with_company(company).property_purchase_currency_id
                        or company.currency_id)
            price_digits = max(
                currency.decimal_places,
                self.env['decimal.precision'].precision_get('Product Price'))
            lines = []
            for rec in records:
                product = rec.product_id
                price = company.currency_id._convert(
                    rec.seller_price
                    or product.with_company(company).standard_price,
                    currency, company, fields.Date.context_today(self),
                    round=False)
                lines.append((0, 0, {
                    'product_id': product.id,
                    'name': product.display_name,
                    'product_qty': rec.qty_to_order,
                    'product_uom_id': product.uom_id.id,
                    'price_unit': float_round(
                        price, precision_digits=price_digits),
                    'date_planned': now + timedelta(days=max(rec.lead_days_used, 1)),
                }))
            orders |= Purchase.with_company(company).create({
                'partner_id': partner.id,
                'company_id': company.id,
                'currency_id': currency.id,
                'picking_type_id': warehouse.in_type_id.id,
                'origin': origin,
                'order_line': lines,
            })

        message = _("%(orders)s demande(s) de prix creee(s) pour %(lines)s reference(s).") % {
            'orders': len(orders), 'lines': len(to_order)}
        if orphans:
            message += _(
                "\n%s reference(s) laissee(s) de cote : aucun fournisseur sur la "
                "fiche produit.") % len(orphans)
        if already:
            message += _(
                "\n%s reference(s) ignoree(s) : deja sur une demande de prix "
                "ouverte chez le meme fournisseur.") % len(already)

        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _("Demandes de prix creees"),
                'message': message,
                'type': 'warning' if orphans else 'success',
                'sticky': bool(orphans),
                # views est obligatoire : cette action n'est pas construite par le
                # serveur, le client web la consomme telle quelle et lit views
                # sans repli sur view_mode.
                'next': {
                    'type': 'ir.actions.act_window',
                    'name': _("Demandes de prix generees"),
                    'res_model': 'purchase.order',
                    'view_mode': 'list,form',
                    'views': [[False, 'list'], [False, 'form']],
                    'domain': [('id', 'in', orders.ids)],
                    'target': 'current',
                },
            },
        }

    # ==================================================================
    # Planification
    # ==================================================================
    @api.model
    def cron_refresh_stock(self):
        """Rafraichit la photographie du stock, sans relancer les statistiques.

        Les consommations bougent lentement, le stock bouge en permanence.
        Cette tache tourne toutes les cinq minutes : elle garde le statut
        « A commander », la couverture et l'urgence justes entre deux
        recalculs complets, sans le cout d'une reanalyse.

        Elle ne depend pas du recalcul hebdomadaire : des qu'un premier
        calcul a produit des lignes, elles sont tenues a jour.
        """
        records = self.search([])
        if not records:
            return True
        modifiees = records.action_refresh_stock()
        if modifiees:
            _logger.info(
                "reappro_pos : stock rafraichi, %s ligne(s) modifiee(s) "
                "sur %s", modifiees, len(records))
        return True

    # ==================================================================
    # Rapport periodique
    # ==================================================================
    @staticmethod
    def _format_amount(amount):
        return '{:,.0f}'.format(amount or 0).replace(',', ' ')

    @api.model
    def _report_blocks(self, company):
        """Prepare le recapitulatif ecrit, un paragraphe par entrepot.

        Le courriel ne reproduit plus le detail : il dit, en toutes lettres,
        combien il faudra engager et sur quoi porte le risque. Le destinataire
        sait a quoi s'attendre avant meme d'ouvrir le classeur.
        """
        records = self.sudo().search([
            ('company_id', '=', company.id),
            ('excluded', '=', False),
        ], order='warehouse_id, amount_sold desc')
        blocks = []
        for warehouse in records.mapped('warehouse_id'):
            lines = records.filtered(lambda r: r.warehouse_id == warehouse)
            to_order = lines.filtered(
                lambda r: r.status == 'to_order' and r.qty_to_order > 0)
            if not to_order:
                continue
            urgentes = to_order.filtered(
                lambda r: r.urgency in ('critical', 'high')).sorted(
                    key=lambda r: -r.urgency_score)
            vide = self.env['reappro.analysis']
            if company.reappro_report_include_alerts:
                # Deja a zero : la rupture n'est plus une prevision.
                rompues = lines.filtered(lambda r: r.qty_available <= 0
                                         and r.consumption > 0)
                # Celles qui ont le plus manque sur la periode : le
                # dimensionnement en place ne leur a jamais suffi.
                recidivistes = lines.filtered(
                    lambda r: r.stockout_days > 0).sorted(
                        key=lambda r: -r.stockout_days)
            else:
                rompues = recidivistes = vide
            source = to_order[:1].source or warehouse._reappro_source()
            blocks.append({
                'warehouse': warehouse.display_name,
                'mot': self._source_words(source)['nom'],
                # Manquer n'a pas la meme consequence partout : en boutique
                # c'est une vente perdue, a l'entrepot c'est un atelier a
                # l'arret.
                'consequence': (
                    "la production s'arrete chaque jour ou elles manquent"
                    if source == 'consumption'
                    else "la vente y est perdue chaque jour ou elles manquent"),
                'amount': self._format_amount(sum(
                    rec.qty_to_order * (rec.seller_price or 0.0)
                    for rec in to_order)),
                'raw_amount': sum(rec.qty_to_order * (rec.seller_price or 0.0)
                                  for rec in to_order),
                'count': len(to_order),
                'urgent_count': len(urgentes),
                'urgent_names': ", ".join(
                    urgentes[:4].mapped('product_id.display_name')),
                'urgent_amount': self._format_amount(sum(
                    rec.qty_to_order * (rec.seller_price or 0.0)
                    for rec in urgentes)),
                'broken_count': len(rompues),
                'broken_names': ", ".join(
                    rompues.sorted(key=lambda r: -r.consumption)[:4]
                    .mapped('product_id.display_name')),
                'repeat_count': len(recidivistes),
                'repeat_names': ", ".join(
                    "%s (%s j)" % (rec.product_id.display_name,
                                   rec.stockout_days)
                    for rec in recidivistes[:3]),
                'no_seller': len(to_order.filtered(lambda r: not r.seller_id)),
            })
        return blocks

    @api.model
    def send_report(self, company):
        """Construit et envoie le rapport pour une societe. Renvoie le
        courriel cree, ou un recordset vide si rien n'a ete envoye."""
        Mail = self.env['mail.mail'].sudo()
        partners = company.reappro_report_partner_ids.filtered('email')
        if not partners:
            _logger.info(
                "reappro_pos : rapport non envoye pour %s, aucun destinataire "
                "avec adresse courriel", company.name)
            return Mail
        blocks = self._report_blocks(company)
        if not blocks and company.reappro_report_skip_if_empty:
            return Mail
        # Le detail complet part en classeur : une feuille par magasin plus
        # une feuille d'analyse. Le corps du courriel n'en garde que la
        # synthese, pour rester lisible sur telephone.
        attachment = self.report_attachment(company)
        body = self.env['ir.qweb']._render(
            'reappro_pos.reappro_report_email', {
                'company': company,
                'report_date': format_date(
                    self.env, fields.Date.context_today(self)),
                'blocks': blocks,
                'total_amount': self._format_amount(
                    sum(block['raw_amount'] for block in blocks)),
                'has_attachment': bool(attachment),
            })
        count = sum(block['count'] for block in blocks)
        subject = _("Reapprovisionnement %(c)s : %(n)s reference(s) a commander",
                    c=company.name, n=count)
        mail = Mail.create({
            'subject': subject,
            'body_html': body,
            'email_from': (company.email
                           or self.env.user.email_formatted or ''),
            'recipient_ids': [(6, 0, partners.ids)],
            'attachment_ids': [(6, 0, attachment.ids)],
            'auto_delete': False,
        })
        mail.send()
        _logger.info("reappro_pos : rapport envoye a %s pour %s",
                     ", ".join(partners.mapped('email')), company.name)
        return mail

    @api.model
    def cron_send_report(self):
        companies = self.env['res.company'].search(
            [('reappro_report_active', '=', True)])
        for company in companies:
            try:
                self.with_company(company).send_report(company)
            except Exception:
                _logger.exception(
                    "reappro_pos : echec de l'envoi du rapport pour %s",
                    company.name)
        return True

    @api.model
    def cron_run_analysis(self):
        companies = self.env['res.company'].search([('reappro_cron_active', '=', True)])
        today = fields.Date.context_today(self)
        for company in companies:
            warehouses = self.env['stock.warehouse'].search([
                ('company_id', '=', company.id)])
            date_from = today - timedelta(days=max(company.reappro_period_days, 14))
            for warehouse in warehouses:
                try:
                    self.with_company(company).run_analysis(
                        company, warehouse, date_from, today)
                except Exception:
                    _logger.exception(
                        "reappro_pos : echec du calcul pour %s / %s",
                        company.name, warehouse.name)
        return True
