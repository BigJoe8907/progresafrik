# -*- coding: utf-8 -*-
from odoo import api, fields, models


class GrilleSalaire(models.Model):
    """Intersection Catégorie × Échelon définissant un salaire de base.
    Chaque case de la grille contient un montant qui se propage automatiquement
    vers tous les contrats rattachés à cette grille.
    """

    _name = 'salary_grid.grille_salaire'
    _description = 'Grille salariale'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    # MIGRATION 17 → 19 : ajout de mail.activity.mixin (bonne pratique Odoo 19)
    _rec_name = 'code'
    _order = 'num_ordre asc'

    name = fields.Char(
        string="Description",
        required=True,
        tracking=True)

    code = fields.Char(
        string="Code",
        required=True,
        tracking=True)

    num_ordre = fields.Integer(
        string="Numéro d'ordre",
        required=True)

    montant = fields.Float(
        string="Salaire de base",
        required=True,
        # MIGRATION 17 → 19 : digits=(16,2) remplacé par digits='Payroll'
        # qui utilise le decimal.precision nommé d'Odoo
        digits='Payroll',
        tracking=True)

    echelle_id = fields.Many2one(
        comodel_name='salary_grid.echelle_salariale',
        string="Échelle",
        ondelete='restrict',
        help="Colonne de la grille : A1, A2, B1…")

    # La catégorie se déduit de l'échelle : la saisir à part, c'était
    # accepter qu'un jour une case porte l'échelle B2 et la catégorie A.
    categ_id = fields.Many2one(
        comodel_name='salary_grid.categorie_salariale',
        string="Catégorie salariale",
        related='echelle_id.categorie_id', store=True, readonly=True,
        ondelete='restrict')

    indice = fields.Integer(
        string="Indice",
        tracking=True,
        help="Indice de traitement de la case. Le salaire brut en découle : "
             "indice × valeur du point.")

    ech_id = fields.Many2one(
        comodel_name='salary_grid.echelon_salariale',
        string="Échelon",
        ondelete='restrict')

    # Sans types de contrat, la case reste utilisable : c'est un barème, pas
    # un contrat. L'exiger empêchait de livrer la grille officielle telle
    # quelle, aucun type de contrat n'existant à l'installation.
    types_contrat = fields.Many2many(
        comodel_name='hr.contract.type',
        relation='model_grille_to_typecontrat',
        string='Types de contrat',
        help="Types de contrat prenant en charge cette grille. À vide, la "
             "grille est proposée sur tous les contrats.")

    # Odoo 19 : les contrats sont des versions de la fiche employé (hr.version).
    # Une version passée reste rattachée à sa case : c'est l'historique.
    contracts = fields.One2many(
        comodel_name='hr.version',
        inverse_name='grille_salaire',
        string='Contrats',
        readonly=True,
        help="Versions de contrat rattachées à cette grille")

    masse = fields.Float(
        string='Masse salariale de la grille',
        # MIGRATION 17 → 19 : compute + store remplace le calcul manuel
        # en @api.constrains — plus fiable et recalcul automatique
        compute='_compute_masse',
        store=True,
        digits='Payroll')

    # ------------------------------------------------------------------
    # CALCULS
    # ------------------------------------------------------------------

    # Une version échue reste rattachée à sa case : c'est l'historique de la
    # position du salarié. Elle ne pèse plus rien dans la masse, et un
    # changement de barème ne doit pas réécrire le salaire qu'elle a servi.
    #
    # Odoo 19 n'a plus d'état de contrat (brouillon, en cours, clos) : une
    # version est « en cours » si le salarié est sous contrat à la date du
    # jour et si c'est la version en vigueur (la suivante ne l'a pas encore
    # remplacée). La version en vigueur est tenue à jour chaque jour par Odoo
    # (current_version_id), ce qui relance le calcul de la masse.
    @api.depends('contracts', 'contracts.wage', 'contracts.date_version',
                 'contracts.contract_date_start', 'contracts.contract_date_end',
                 'contracts.employee_id.version_ids',
                 'contracts.employee_id.current_version_id')
    def _compute_masse(self):
        """Masse salariale = somme des salaires des contrats en cours."""
        aujourdhui = fields.Date.context_today(self)
        for record in self:
            en_cours = record.contracts.filtered(
                lambda v: v._is_in_contract(aujourdhui))
            record.masse = sum(en_cours.mapped('wage'))

    # ------------------------------------------------------------------
    # ONCHANGE
    # ------------------------------------------------------------------

    @api.onchange('categ_id', 'ech_id')
    def _onchange_categ_ech(self):
        """Génère automatiquement le code et le numéro d'ordre."""
        if self.categ_id and self.ech_id:
            self.code = (self.categ_id.code + self.ech_id.code).upper()
            self.num_ordre = self.categ_id.num_ordre * 20 + self.ech_id.num_ordre

    # ------------------------------------------------------------------
    # CRUD — propagation du montant vers les contrats
    # ------------------------------------------------------------------

    def write(self, vals):
        """
        MIGRATION 17 → 19 :
        En v17 la propagation utilisait @api.constrains('montant') comme
        déclencheur de side-effect, ce qui est un mauvais usage de constrains
        (réservé aux validations qui lèvent des erreurs).
        En v19 on surcharge write() pour propager proprement le montant.
        """
        res = super().write(vals)
        if 'montant' in vals:
            self._propagate_wage_to_contracts()
        return res

    def _propagate_wage_to_contracts(self):
        """Propage le montant de la grille vers les contrats en cours ou à venir.

        Une version sans contrat (salarié pas encore embauché) n'est pas un
        contrat ; une version échue garde le salaire qu'elle a servi.
        """
        aujourdhui = fields.Date.context_today(self)
        for record in self:
            actifs = record.contracts.filtered(
                lambda v: v.contract_date_start
                and (not v.date_end or v.date_end >= aujourdhui))
            if actifs:
                actifs.write({'wage': record.montant})
