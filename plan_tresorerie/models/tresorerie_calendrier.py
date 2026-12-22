# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class TresorerieJourSpecial(models.Model):
    """Fermetures prevues et dates atypiques du calendrier des ventes."""
    _name = 'tresorerie.jour.special'
    _description = "Jour special du calendrier des ventes"
    _inherit = ['tresorerie.societe.mixin']
    _order = 'date desc'

    date = fields.Date(string="Date", required=True)
    type = fields.Selection(
        [('fermeture', "Fermeture prevue"),
         ('atypique', "Date atypique")],
        string="Type", required=True, default='atypique',
        help="Fermeture prevue : la prevision de ventes du jour vaut zero, "
             "et la date est ecartee de l'historique.\n"
             "Date atypique (fete, greve, inventaire...) : la date est "
             "seulement ecartee des observations comparables.")
    name = fields.Char(string="Motif", required=True)
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company)

    _date_unique = models.Constraint(
        'UNIQUE(date, company_id)', "Cette date est deja declaree.")


class TresorerieCoefSaisonnier(models.Model):
    """Coefficient applique a la moyenne des ventes sur une periode."""
    _name = 'tresorerie.coef.saisonnier'
    _description = "Coefficient saisonnier des ventes"
    _inherit = ['tresorerie.societe.mixin']
    _order = 'date_debut desc'

    name = fields.Char(string="Libelle", required=True)
    date_debut = fields.Date(string="Du", required=True)
    date_fin = fields.Date(string="Au", required=True)
    coefficient = fields.Float(string="Coefficient", digits=(6, 3),
                               default=1.0, required=True,
                               help="1,20 = ventes attendues a +20 %.")
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company)

    _dates = models.Constraint('CHECK (date_fin >= date_debut)',
                               "La fin precede le debut.")
    _coef_positif = models.Constraint('CHECK (coefficient > 0)',
                                      "Le coefficient doit etre positif.")

    @api.model
    def _coefficients(self, company, date_debut, date_fin):
        """Fonction ``jour -> (coefficient, libelle)``. La periode la plus
        courte qui couvre le jour l'emporte (la plus precise)."""
        periodes = self.search([
            ('company_id', '=', company.id),
            ('date_debut', '<=', date_fin),
            ('date_fin', '>=', date_debut),
        ])
        periodes = periodes.sorted(
            lambda p: ((p.date_fin - p.date_debut).days, -p.id))

        def coefficient(jour):
            for periode in periodes:
                if periode.date_debut <= jour <= periode.date_fin:
                    return periode.coefficient, periode.name
            return 1.0, False
        return coefficient

    @api.constrains('date_debut', 'date_fin', 'company_id')
    def _check_chevauchement_identique(self):
        for periode in self:
            doublon = self.search_count([
                ('id', '!=', periode.id),
                ('company_id', '=', periode.company_id.id),
                ('date_debut', '=', periode.date_debut),
                ('date_fin', '=', periode.date_fin),
            ])
            if doublon:
                raise ValidationError(_(
                    "Une periode identique existe deja : modifier son "
                    "coefficient plutot que d'en creer une seconde."))
