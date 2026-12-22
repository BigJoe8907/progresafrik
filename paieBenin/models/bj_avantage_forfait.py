# -*- coding: utf-8 -*-
"""Évaluation forfaitaire des avantages en nature — CGI 2025, article 123-3.

Le barème est stocké par société et modifiable depuis Configuration >
Paie Bénin, comme le barème de l'ITS : une loi de finances se traduit par
une saisie, non par une modification de code.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


# (code, libellé, en pourcentage, taux, montant cadre, montant employé)
BJ_DEFAULT_FORFAITS = [
    ('logement',    "Logement",            True,  15.0,     0.0,     0.0),
    ('domesticite', "Domesticité",         True,  15.0,     0.0,     0.0),
    ('electricite', "Électricité",         False,  0.0, 50000.0, 20000.0),
    ('eau',         "Eau",                 False,  0.0, 10000.0,  5000.0),
    ('telephone',   "Téléphone",           False,  0.0, 15000.0,  5000.0),
    ('nourriture',  "Nourriture",          False,  0.0, 50000.0, 30000.0),
    ('vehicule4',   "Véhicule à 4 roues",  False,  0.0, 30000.0, 15000.0),
    ('vehicule2',   "Véhicule à 2 roues",  False,  0.0, 10000.0,  5000.0),
]

BJ_FORFAIT_CODES = [(c, l) for c, l, _p, _r, _c, _e in BJ_DEFAULT_FORFAITS]


class BjAvantageForfait(models.Model):
    _name = 'bj.avantage.forfait'
    _description = "Forfait d'avantage en nature (Bénin)"
    _order = 'company_id, sequence, id'

    company_id = fields.Many2one(
        'res.company', string="Société", required=True, index=True,
        default=lambda self: self.env.company, ondelete='cascade')

    code = fields.Selection(
        BJ_FORFAIT_CODES, string="Avantage", required=True)
    name = fields.Char(string="Libellé", required=True)
    sequence = fields.Integer(default=10)

    is_percent = fields.Boolean(
        string="En pourcentage du salaire de base",
        help="Logement et domesticité s'évaluent à 15 % du salaire de base, "
             "quelle que soit la catégorie du salarié.")
    percent_rate = fields.Float(
        string="Taux (%)", digits=(5, 2), default=15.0)

    amount_cadre = fields.Monetary(
        string="Dirigeants et cadres supérieurs")
    amount_employe = fields.Monetary(string="Employés")

    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id', readonly=True)

    @api.constrains('percent_rate')
    def _check_rate(self):
        for forfait in self:
            if not 0.0 <= forfait.percent_rate <= 100.0:
                raise ValidationError(
                    "Le taux d'un forfait doit être compris entre 0 et 100 %% "
                    "(valeur reçue : %s)." % forfait.percent_rate)

    def _bj_amount(self, base_salary, categorie):
        """Forfait mensuel pour un salarié de cette catégorie.

        Article 123-4 : pour le personnel de maison, les tarifs du
        paragraphe 3 sont divisés par deux.
        """
        self.ensure_one()
        if self.is_percent:
            amount = (base_salary or 0.0) * (self.percent_rate or 0.0) / 100.0
        elif categorie == 'cadre':
            amount = self.amount_cadre or 0.0
        else:
            amount = self.amount_employe or 0.0
        if categorie == 'maison':
            amount /= 2.0
        return max(0.0, amount)
