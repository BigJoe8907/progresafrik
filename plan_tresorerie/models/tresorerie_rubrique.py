# -*- coding: utf-8 -*-
from odoo import api, fields, models

PRIORITES = [
    ('p1', "P1 - Incompressible"),
    ('p2', "P2 - Exploitation"),
    ('p3', "P3 - Differable"),
]

SOURCES = [
    ('ventes_pos', "Ventes boutiques (prevision)"),
    ('creances', "Creances clients"),
    ('fournisseurs', "Factures fournisseurs"),
    ('commandes', "Commandes fournisseurs"),
    ('achats_directs', "Achats directs"),
    ('recurrent', "Depenses recurrentes"),
    ('manuel', "Saisies"),
    ('autre', "Autre"),
]


class TresorerieRubrique(models.Model):
    _name = 'tresorerie.rubrique'
    _description = "Rubrique du plan de tresorerie"
    _inherit = ['tresorerie.societe.mixin']
    _order = 'sequence, id'

    name = fields.Char(string="Rubrique", required=True, translate=True)
    code = fields.Char(string="Code", required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string="Societe",
        help="Vide : rubrique commune a toutes les societes.")
    sens = fields.Selection(
        [('entree', "Encaissement"), ('sortie', "Decaissement"),
         ('les_deux', "Les deux")],
        string="Sens", required=True, default='sortie')
    source = fields.Selection(SOURCES, string="Alimentation", required=True,
                              default='manuel')
    priorite = fields.Selection(
        PRIORITES, string="Priorite par defaut", default='p2',
        help="Priorite retenue quand ni la ligne ni le fournisseur n'en "
             "portent une.")
    prefixes = fields.Char(
        string="Comptes de contrepartie",
        help="Prefixes de comptes separes par des virgules (ex. 401,408). "
             "Servent a classer les mouvements deja passes en banque ou en "
             "caisse : le prefixe le plus long qui correspond l'emporte.")
    note = fields.Text(string="Notes")

    _code_unique = models.Constraint(
        'UNIQUE(code, company_id)', "Ce code de rubrique existe deja.")

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rubrique in self:
            rubrique.display_name = rubrique.name or rubrique.code

    def _liste_prefixes(self):
        self.ensure_one()
        return [p.strip() for p in (self.prefixes or '').split(',')
                if p.strip()]

    @api.model
    def _par_code(self, code, company):
        return self.search([
            ('code', '=', code),
            ('company_id', 'in', [False, company.id]),
        ], order='company_id desc', limit=1)

    @api.model
    def _par_source(self, source, company, sens=None):
        domain = [('source', '=', source),
                  ('company_id', 'in', [False, company.id])]
        if sens:
            domain.append(('sens', 'in', [sens, 'les_deux']))
        return self.search(domain, order='company_id desc, sequence',
                           limit=1)

    @api.model
    def _classeur(self, company):
        """Fonction ``(code_compte, sens) -> rubrique`` pour les mouvements
        passes, d'apres les prefixes (le plus long gagne)."""
        rubriques = self.search([('company_id', 'in', [False, company.id])])
        table = []
        for rubrique in rubriques:
            for prefixe in rubrique._liste_prefixes():
                table.append((prefixe, rubrique))
        table.sort(key=lambda t: -len(t[0]))
        autre = {
            'entree': self._par_code('ENC-AUT', company),
            'sortie': self._par_code('DEC-AUT', company),
        }

        def classer(code, sens):
            for prefixe, rubrique in table:
                if code.startswith(prefixe) and rubrique.sens in (
                        sens, 'les_deux'):
                    return rubrique
            return autre[sens]
        return classer
