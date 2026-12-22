# -*- coding: utf-8 -*-
"""Barème progressif de l'ITS (Impôt sur les Traitements et Salaires) du Bénin.

Le barème était auparavant codé en dur dans ``hr_payslip._calculate_its_from_amount``.
Toute évolution de la loi de finances imposait alors une modification du code source.
Il est désormais stocké en base et modifiable depuis Configuration > Paie.
"""
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class BjItsBracket(models.Model):
    _name = 'bj.its.bracket'
    _description = "Tranche du barème ITS (Bénin)"
    _order = 'company_id, upper_bound asc'

    company_id = fields.Many2one(
        'res.company', string="Société", required=True, index=True,
        default=lambda self: self.env.company, ondelete='cascade')

    upper_bound = fields.Monetary(
        string="Limite supérieure", required=True,
        help="Borne haute de la tranche, incluse. Laisser vide (0) sur la dernière "
             "tranche pour signifier « et au-delà ».")

    rate = fields.Float(
        string="Taux (%)", required=True, digits=(5, 2),
        help="Taux applicable à la fraction du revenu comprise dans cette tranche.")

    is_last = fields.Boolean(
        string="Tranche supérieure",
        help="Cochée, la tranche s'applique à tout revenu au-delà de la tranche "
             "précédente, sans limite haute.")

    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id', readonly=True)

    name = fields.Char(string="Tranche", compute='_compute_name')

    @api.depends('upper_bound', 'rate', 'is_last')
    def _compute_name(self):
        for bracket in self:
            if bracket.is_last:
                bracket.name = "Au-delà — %.2f %%" % bracket.rate
            else:
                bracket.name = "Jusqu'à %s — %.2f %%" % (
                    "{:,.0f}".format(bracket.upper_bound or 0).replace(",", " "),
                    bracket.rate,
                )

    @api.constrains('rate')
    def _check_rate(self):
        for bracket in self:
            if not 0.0 <= bracket.rate <= 100.0:
                raise ValidationError(
                    "Le taux d'une tranche ITS doit être compris entre 0 et 100 %% "
                    "(valeur reçue : %s)." % bracket.rate)

    @api.constrains('upper_bound', 'is_last')
    def _check_bounds(self):
        for bracket in self:
            if not bracket.is_last and bracket.upper_bound <= 0:
                raise ValidationError(
                    "Une tranche ITS non terminale doit avoir une limite supérieure "
                    "strictement positive.")

    @api.constrains('company_id', 'is_last')
    def _check_single_last(self):
        """Exactement une tranche terminale par société : sans elle, les revenus
        au-delà de la dernière borne ne seraient pas imposés du tout."""
        for company in self.mapped('company_id'):
            last_count = self.search_count([
                ('company_id', '=', company.id), ('is_last', '=', True)])
            if last_count > 1:
                raise ValidationError(
                    "Le barème ITS de « %s » comporte %d tranches supérieures. "
                    "Il ne peut y en avoir qu'une." % (company.name, last_count))
