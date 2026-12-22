# -*- coding: utf-8 -*-
"""Le verdict d'achat : croiser ce qui va manquer et ce qui rapporte.

Le reapprovisionnement dit *ce qui va manquer*, la marge dit *ce qui
rapporte*. Ni l'un ni l'autre ne repond a la question de l'acheteur : faut-il
engager cette tresorerie ? C'est ce que tranche ce fichier.
"""
from odoo import _, api, fields, models

# Classes qui pesent assez pour qu'on ne coupe pas la reference sur sa seule
# marge : un gros volume a faible marge est souvent un produit d'appel, il
# fait entrer le client qui achete le reste.
POIDS_LOURD = ('a', 'b')


class ReapproAnalysis(models.Model):
    _inherit = 'reappro.analysis'

    # ------------------------------------------------------------------
    # Lien vers l'analyse des marges
    # ------------------------------------------------------------------
    marge_id = fields.Many2one(
        'marge.analysis', string="Analyse de marge",
        compute='_compute_marge_id', store=True, ondelete='set null',
        help="La ligne de l'analyse des marges portant le meme article. "
             "L'analyse des marges raisonne par societe, le "
             "reapprovisionnement par entrepot : le lien se fait sur "
             "l'article.")
    markup_rate = fields.Float(
        related='marge_id.markup_rate', string="Taux de marque (%)",
        store=True, readonly=True)
    markup_status = fields.Selection(
        related='marge_id.markup_status', string="Situation de marge",
        store=True, readonly=True, index=True)
    margin_unit = fields.Float(
        related='marge_id.margin_unit', string="Marge unitaire",
        store=True, readonly=True)
    cost_unit = fields.Float(
        related='marge_id.cost_unit', string="Cout unitaire",
        store=True, readonly=True)
    marge_anomaly = fields.Selection(
        related='marge_id.anomaly', string="Anomalie de marge",
        store=True, readonly=True)
    cost_over_price = fields.Boolean(
        related='marge_id.cost_over_price', string="Vendu a perte",
        store=True, readonly=True)

    # ------------------------------------------------------------------
    # Ce que la decision met en jeu
    # ------------------------------------------------------------------
    margin_at_risk_daily = fields.Float(
        string="Marge perdue/jour de rupture",
        compute='_compute_margin_figures', store=True,
        help="Consommation journaliere multipliee par la marge unitaire. "
             "C'est le seul chiffre qui permette de comparer deux urgences "
             "entre elles : une rupture a 12 000 F par jour passe avant une "
             "rupture a 400 F par jour, quelle que soit la quantite "
             "manquante.")
    margin_expected = fields.Float(
        string="Marge attendue", compute='_compute_margin_figures', store=True,
        help="Marge que degagera la quantite conseillee, une fois ecoulee.")
    cash_to_engage = fields.Float(
        string="Tresorerie a engager", compute='_compute_margin_figures',
        store=True, help="Quantite conseillee au prix d'achat.")
    cash_saved = fields.Float(
        string="Tresorerie liberee", compute='_compute_margin_figures',
        store=True,
        help="Ce qu'on n'engage pas en suivant le verdict, par rapport a la "
             "quantite que le calcul de reapprovisionnement proposait seul.")
    qty_advised = fields.Float(
        string="Qte conseillee", compute='_compute_margin_figures',
        store=True, digits='Product Unit',
        help="La quantite a commander apres arbitrage sur la marge. Elle vaut "
             "zero sur une reference qu'il vaut mieux cesser de "
             "reapprovisionner.")

    verdict = fields.Selection([
        ('order', "Commander"),
        ('order_flag', "Commander, marge a renegocier"),
        ('stop', "Ne pas reapprovisionner"),
        ('fix', "Corriger la fiche avant de commander"),
        ('none', "Rien a decider"),
    ], string="Verdict", compute='_compute_verdict', store=True, index=True,
        default='none',
        help="Ce qu'il faut faire de cette ligne, une fois la marge prise en "
             "compte.")
    verdict_note = fields.Char(
        string="Motif du verdict", compute='_compute_verdict', store=True)

    # ==================================================================
    @api.depends('product_id', 'company_id')
    def _compute_marge_id(self):
        # Une recherche par ligne ferait un millier de requetes a chaque
        # calcul : on charge tout d'un coup et on apparie en memoire.
        marges = self.env['marge.analysis'].sudo().search([
            ('product_id', 'in', self.product_id.ids),
            ('company_id', 'in', self.company_id.ids),
        ])
        par_cle = {(m.product_id.id, m.company_id.id): m.id for m in marges}
        for rec in self:
            rec.marge_id = par_cle.get(
                (rec.product_id.id, rec.company_id.id), False)

    @api.depends('qty_to_order', 'markup_status', 'markup_rate', 'abc_class',
                 'cost_over_price', 'marge_anomaly', 'marge_id')
    def _compute_verdict(self):
        for rec in self:
            rec.verdict, rec.verdict_note = rec._verdict_for()

    def _verdict_for(self):
        """Rend le couple (verdict, motif) d'une ligne."""
        self.ensure_one()
        if self.qty_to_order <= 0:
            return 'none', False
        seuil = self.company_id.marge_target_rate

        # Sans analyse de marge du tout, on ne bloque pas l'achat : on dit
        # simplement que l'arbitrage n'a pas pu etre fait.
        if not self.marge_id:
            return 'order', _(
                "Marge inconnue : lancez l'analyse des marges pour arbitrer "
                "cette commande.")

        # Un cout absent ou incoherent ne se discute pas : sans lui, aucun
        # calcul de rentabilite n'a de sens. Ce n'est pas une reference a
        # arbitrer, c'est une fiche a reparer.
        if self.markup_status == 'unknown' or self.marge_anomaly in (
                'no_cost', 'negative_stock'):
            return 'fix', _(
                "Cout d'achat absent ou incoherent : la rentabilite de cette "
                "reference ne peut pas etre etablie. Corrigez la fiche "
                "article avant d'engager la commande.")

        lourd = self.abc_class in POIDS_LOURD
        if self.cost_over_price:
            if lourd:
                return 'order_flag', _(
                    "Vendu a perte (cout %(c)s pour un prix de vente "
                    "inferieur) mais classe %(a)s : chaque vente creuse la "
                    "perte. Commander pour ne pas casser le trafic, et "
                    "remonter le prix de vente sans attendre.",
                    c=round(self.cost_unit), a=(self.abc_class or '').upper())
            return 'stop', _(
                "Vendu a perte et faible poids economique : chaque unite "
                "ecoulee coute de l'argent. Cesser de reapprovisionner.")

        if self.markup_status == 'insufficient':
            if lourd:
                return 'order_flag', _(
                    "Marge de %(m)s%% sous le seuil de %(s)s%%, mais classe "
                    "%(a)s : la reference fait venir le client. Commander, et "
                    "renegocier le prix d'achat ou revoir le prix de vente.",
                    m=round(self.markup_rate, 1), s=round(seuil, 1),
                    a=(self.abc_class or '').upper())
            return 'stop', _(
                "Marge de %(m)s%% sous le seuil de %(s)s%% et faible poids "
                "economique : cette reference occupe de la tresorerie sans "
                "rien rapporter. Cesser de reapprovisionner libere %(c)s.",
                m=round(self.markup_rate, 1), s=round(seuil, 1),
                c=self._format_amount(
                    self.qty_to_order * (self.seller_price or 0.0)))

        if self.markup_status == 'vigilance':
            return 'order', _(
                "Marge de %(m)s%%, juste au-dessus du seuil : commander, mais "
                "la reference merite d'etre surveillee.",
                m=round(self.markup_rate, 1))

        return 'order', _(
            "Marge de %(m)s%%, au-dessus du seuil de %(s)s%%.",
            m=round(self.markup_rate, 1), s=round(seuil, 1))

    @api.depends('verdict', 'qty_to_order', 'margin_unit', 'seller_price',
                 'consumption')
    def _compute_margin_figures(self):
        for rec in self:
            rec.qty_advised = 0.0 if rec.verdict == 'stop' else rec.qty_to_order
            prix = rec.seller_price or 0.0
            marge = rec.margin_unit or 0.0
            rec.cash_to_engage = rec.qty_advised * prix
            rec.cash_saved = (rec.qty_to_order - rec.qty_advised) * prix
            rec.margin_expected = rec.qty_advised * marge
            rec.margin_at_risk_daily = rec.consumption * marge

    # ==================================================================
    # Le verdict pese sur la commande
    # ==================================================================
    def action_create_purchase_orders(self):
        """Previent quand la selection contient des references qu'il vaut
        mieux ne plus commander, sans jamais decider a la place de
        l'acheteur."""
        ecartees = self.filtered(lambda r: r.verdict == 'stop')
        resultat = super().action_create_purchase_orders()
        if not ecartees or not isinstance(resultat, dict):
            return resultat
        params = resultat.get('params')
        if not isinstance(params, dict) or not params.get('message'):
            return resultat
        params['message'] += _(
            "\n\nAttention : %(n)s reference(s) de la selection sont sous le "
            "seuil de marge avec un faible poids economique. Ne pas les "
            "reapprovisionner libererait %(c)s.",
            n=len(ecartees),
            c=self._format_amount(sum(ecartees.mapped('cash_saved'))))
        params['type'] = 'warning'
        params['sticky'] = True
        return resultat

    # ==================================================================
    # Recapitulatif du courriel
    # ==================================================================
    @api.model
    def _report_blocks(self, company):
        """Ajoute au resume la part du montant qui porte sur des articles
        dont la marge ne suit pas."""
        blocks = super()._report_blocks(company)
        records = self.sudo().search([
            ('company_id', '=', company.id),
            ('excluded', '=', False),
            ('qty_to_order', '>', 0),
        ])
        par_entrepot = {}
        for rec in records:
            par_entrepot.setdefault(rec.warehouse_id.display_name,
                                    self.browse())
            par_entrepot[rec.warehouse_id.display_name] |= rec
        for block in blocks:
            lignes = par_entrepot.get(block['warehouse'], self.browse())
            stop = lignes.filtered(lambda r: r.verdict == 'stop')
            flag = lignes.filtered(lambda r: r.verdict == 'order_flag')
            fix = lignes.filtered(lambda r: r.verdict == 'fix')
            block.update({
                'stop_count': len(stop),
                'stop_amount': self._format_amount(
                    sum(stop.mapped('cash_saved'))),
                'stop_names': ", ".join(
                    stop.sorted(key=lambda r: -r.cash_saved)[:4]
                    .mapped('product_id.display_name')),
                'flag_count': len(flag),
                'flag_amount': self._format_amount(
                    sum(flag.mapped('cash_to_engage'))),
                'fix_count': len(fix),
                'margin_expected': self._format_amount(
                    sum(lignes.mapped('margin_expected'))),
                'risk_daily': self._format_amount(
                    sum(lignes.filtered(
                        lambda r: r.urgency in ('critical', 'high'))
                        .mapped('margin_at_risk_daily'))),
            })
        return blocks


class MargeAnalysis(models.Model):
    _inherit = 'marge.analysis'

    @api.model_create_multi
    def create(self, vals_list):
        """Rattache les lignes de reapprovisionnement deja existantes.

        Sans cela, une analyse de marge lancee apres l'analyse de
        reapprovisionnement ne serait vue qu'au recalcul suivant : le lien
        se calcule sur l'article, qui n'a pas change.
        """
        records = super().create(vals_list)
        records._link_reappro()
        return records

    def _link_reappro(self):
        lignes = self.env['reappro.analysis'].sudo().search([
            ('product_id', 'in', self.product_id.ids),
            ('company_id', 'in', self.company_id.ids),
            ('marge_id', '=', False),
        ])
        if lignes:
            self.env.add_to_compute(
                self.env['reappro.analysis']._fields['marge_id'], lignes)
