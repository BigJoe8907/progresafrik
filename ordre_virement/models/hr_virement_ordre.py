# -*- coding: utf-8 -*-
"""L'ordre de virement, quelle qu'en soit l'origine.

Le modèle ne connaissait qu'une source : le lot de paie. Il en existe une
seconde — la prime de résultat — et il en viendra peut-être d'autres. Plutôt
que d'écrire un deuxième ordre de virement, avec son deuxième document et sa
deuxième façon de compter, l'origine devient une simple mention portée par
l'ordre.

Ce qui change pour la paie : rien. `run_id` reste, et l'origine est
renseignée avec le nom du lot.
"""
from odoo import api, fields, models


class HrVirementOrdre(models.Model):
    _name = 'hr.virement.ordre'
    _description = 'Ordre de Virement par Banque'
    _order = 'name desc'

    name = fields.Char(string='Identifiant', required=True, copy=False,
                       readonly=True, default='Nouveau')
    run_id = fields.Many2one('hr.payslip.run', string='Lot de paie',
                             ondelete='cascade')

    # L'origine s'imprime sur le document, à la place du lot de paie. Elle
    # est écrite par celui qui crée l'ordre : il est le seul à savoir d'où
    # vient l'argent.
    origine = fields.Char(
        string="Origine",
        help="Ce qui a produit ce virement : un lot de paie, une campagne de "
             "prime. S'imprime sur l'ordre et sur la fiche de distribution.")
    objet = fields.Char(
        string="Objet", default="salaires nets",
        help="Complète la phrase « Virement de fonds pour … » en tête du "
             "document.")

    company_id = fields.Many2one(
        'res.company', string="Société", required=True,
        default=lambda self: self.env.company)
    # La devise se lisait sur le lot de paie : un ordre sans lot s'imprimait
    # donc sans devise, montants nus.
    currency_id = fields.Many2one(related='company_id.currency_id',
                                  readonly=True)

    source_bank_id = fields.Many2one('res.bank', string='Banque Source')
    target_bank_id = fields.Many2one('res.bank', string='Banque Destination')
    amount = fields.Float(string='Montant Total (Net)')
    line_ids = fields.One2many('hr.virement.ordre.line', 'ordre_id',
                               string='Lignes de distribution')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', 'Nouveau') == 'Nouveau':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'hr.virement.ordre') or 'Nouveau'
            # Un ordre créé depuis un lot sans origine explicite garde le nom
            # du lot : les ordres anciens et les nouveaux s'impriment pareil.
            if not vals.get('origine') and vals.get('run_id'):
                lot = self.env['hr.payslip.run'].browse(vals['run_id'])
                vals['origine'] = lot.name
        return super().create(vals_list)


class HrVirementOrdreLine(models.Model):
    _name = 'hr.virement.ordre.line'
    _description = 'Ligne de Distribution de Virement'

    ordre_id = fields.Many2one('hr.virement.ordre',
                               string='Ordre de Virement', ondelete='cascade')
    employee_id = fields.Many2one('hr.employee', string='Employé',
                                  required=True)
    account_number = fields.Char(string='Numéro de compte')
    amount = fields.Float(string='Montant Net')
