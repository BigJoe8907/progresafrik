# -*- coding: utf-8 -*-
"""Bulletins repris de l'ancien logiciel de paie : aucune écriture comptable.

Un bulletin historique a déjà été payé, et comptabilisé, par l'ancien
système. Le valider dans Odoo ne sert qu'à le figer. En tirer une écriture
comptabiliserait la paie une seconde fois : celle qu'Odoo passe à la
validation de chaque bulletin, et celle que ce module consolide par lot.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    bj_historique = fields.Boolean(
        string="Reprise d'historique", tracking=True, copy=False,
        help="Bulletins repris de l'ancien logiciel de paie, déjà payés et "
             "comptabilisés. Leur validation ne crée aucune écriture "
             "comptable et ne touche pas aux échéances des prêts au "
             "personnel. À cocher avant de valider les bulletins.")

    def action_generate_accounting_entry(self):
        if any(run.bj_historique for run in self):
            raise UserError(_(
                "Ce lot est une reprise d'historique : sa paie a déjà été "
                "comptabilisée par l'ancien logiciel. Aucune écriture n'est "
                "passée, pour ne pas la comptabiliser deux fois."))
        return super().action_generate_accounting_entry()


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    # Repris du lot, pour que tous ses bulletins suivent la même règle ; un
    # bulletin isolé, hors lot, se coche à la main.
    bj_historique = fields.Boolean(
        string="Reprise d'historique", compute='_compute_bj_historique',
        store=True, readonly=False, copy=False,
        help="Bulletin repris de l'ancien logiciel de paie : sa validation "
             "ne crée aucune écriture comptable.")

    @api.depends('payslip_run_id.bj_historique')
    def _compute_bj_historique(self):
        for slip in self:
            if slip.payslip_run_id:
                slip.bj_historique = slip.payslip_run_id.bj_historique
            else:
                slip.bj_historique = slip.bj_historique

    def _action_create_account_move(self):
        """Écarte les bulletins historiques avant qu'Odoo ne les comptabilise."""
        a_comptabiliser = self.filtered(lambda slip: not slip.bj_historique)
        if not a_comptabiliser:
            return True
        return super(HrPayslip, a_comptabiliser)._action_create_account_move()

    def compute_sheet(self):
        """Écarte les bulletins historiques du recalcul.

        Un bulletin repris porte ses montants dans ses LIGNES ; les champs
        du bulletin — avance sur salaire, crédit au personnel — sont restés
        vides à l'import. Recalculer reconstruit les lignes à partir de ces
        champs vides : les retenues disparaissent et le net gonfle
        d'autant, sans que rien ne le signale. Une reprise est déjà payée :
        elle n'a plus rien à recalculer.

        On écarte au lieu de refuser : un recalcul de masse portant sur un
        lot mixte doit aboutir pour les bulletins qu'il peut traiter. Le
        bulletin écarté le dit dans son fil de discussion.
        """
        historiques = self.filtered('bj_historique')
        for slip in historiques:
            slip.message_post(body=_(
                "Recalcul écarté : ce bulletin est une reprise de l'ancien "
                "logiciel de paie. Ses montants sont portés par ses lignes ; "
                "les recalculer les remettrait à zéro."))
        a_calculer = self - historiques
        if not a_calculer:
            return True
        return super(HrPayslip, a_calculer).compute_sheet()
