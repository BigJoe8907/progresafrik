# -*- coding: utf-8 -*-
"""Saisie groupée des heures supplémentaires (Bénin).

L'assistant ne stocke rien de son côté : il crée de vraies prestations
(``hr.work.entry``), qui sont le mécanisme natif d'Odoo. Les heures
remontent ensuite d'elles-mêmes sur le bulletin en lignes de jours
travaillés, et les règles de salaire les valorisent.

Saisir ces prestations une par une depuis Paie > Prestations reste
possible et donne exactement le même résultat ; cet écran ne fait que
rendre la saisie mensuelle supportable quand plusieurs salariés sont
concernés.
"""
from odoo import models, fields, api, _
from odoo.exceptions import UserError


class BeninOvertimeEntryWizard(models.TransientModel):
    _name = 'benin.overtime.entry.wizard'
    _description = "Saisie des heures supplémentaires (Bénin)"

    # L'assistant n'expose volontairement aucune période.
    #
    # La saisie courante est quotidienne : « cet employé a fait 2 h
    # aujourd'hui ». Une période à renseigner en tête d'écran n'apportait
    # rien — le contrôle de cohérence lit les dates du lot, et le seul autre
    # usage était de préremplir la ligne, ce qu'elle faisait mal en proposant
    # le 1er du mois plutôt que le jour même.
    payslip_run_id = fields.Many2one(
        'hr.payslip.run', string="Lot de Paie",
        help="Facultatif. Renseigné, les bulletins en brouillon du lot sont "
             "recalculés immédiatement et les dates saisies doivent tomber "
             "dans sa période. Laissé vide — le cas courant — les prestations "
             "sont créées et reprises au calcul du bulletin qui couvre leur "
             "date, même s'il n'existe pas encore.")
    line_ids = fields.One2many(
        'benin.overtime.entry.line', 'wizard_id', string="Heures à saisir")

    def action_apply(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_("Ajoutez au moins une ligne d'heures supplémentaires."))

        WorkEntry = self.env['hr.work.entry']
        created = WorkEntry
        for line in self.line_ids:
            if line.hours <= 0:
                raise UserError(_(
                    "%s : le nombre d'heures doit être strictement positif.")
                    % line.employee_id.name)
            # Le contrôle de période n'a de sens qu'avec un lot : une
            # prestation datée hors de SA période n'apparaîtrait sur aucun de
            # ses bulletins. Sans lot, la date est libre — la prestation sera
            # reprise par le bulletin qui couvre ce jour-là, quel qu'il soit.
            run = self.payslip_run_id
            if run and not (run.date_start <= line.date <= run.date_end):
                raise UserError(_(
                    "%(employee)s : la date du %(date)s est hors de la période "
                    "du lot « %(run)s » (%(start)s – %(end)s).\n"
                    "Une prestation datée hors période n'apparaîtrait sur aucun "
                    "bulletin de ce lot.",
                    employee=line.employee_id.name, date=line.date,
                    run=run.name, start=run.date_start, end=run.date_end))
            created |= WorkEntry.create(line._bj_work_entry_values())

        message = _("%s prestation(s) d'heures supplémentaires créée(s).") % len(created)

        # Recalcul : sans lui, les heures existent en base mais le bulletin
        # affiche encore les montants d'avant la saisie.
        if self.payslip_run_id:
            slips = self.payslip_run_id.slip_ids.filtered(lambda s: s.state == 'draft')
            if slips:
                slips.compute_sheet()
                message += _(" %s bulletin(s) recalculé(s).") % len(slips)
            locked = self.payslip_run_id.slip_ids - slips
            if locked:
                message += _(
                    " Attention : %s bulletin(s) déjà validé(s) n'ont pas été "
                    "recalculés.") % len(locked)
        else:
            message += _(
                " Elles seront reprises au calcul des bulletins couvrant "
                "leurs dates.")

        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': _("Heures supplémentaires"),
                'message': message,
                'type': 'success',
                'sticky': False,
            }
        }


class BeninOvertimeEntryLine(models.TransientModel):
    _name = 'benin.overtime.entry.line'
    _description = "Ligne de saisie d'heures supplémentaires (Bénin)"

    wizard_id = fields.Many2one(
        'benin.overtime.entry.wizard', required=True, ondelete='cascade')
    employee_id = fields.Many2one('hr.employee', string="Employé", required=True)
    date = fields.Date(string="Date", required=True,
                       default=lambda self: fields.Date.context_today(self))
    work_entry_type_id = fields.Many2one(
        'hr.work.entry.type', string="Tranche", required=True,
        domain=[('is_extra_hours', '=', True)],
        help="La majoration appliquée est celle du type de prestation choisi.")
    hours = fields.Float(string="Heures", required=True)
    amount_rate = fields.Float(
        related='work_entry_type_id.amount_rate', string="Majoration", readonly=True)

    def _bj_version(self):
        """Version (contrat) de l'employé à la date de la prestation.

        ``hr.work.entry.version_id`` est obligatoire. Odoo expose un accesseur
        par date sur l'employé selon les versions ; on retombe sur la version
        courante lorsqu'il est absent plutôt que d'échouer.
        """
        self.ensure_one()
        employee = self.employee_id
        getter = getattr(employee, '_get_version', None)
        if getter:
            try:
                version = getter(self.date)
                if version:
                    return version
            except Exception:
                pass
        return employee.version_id

    def _bj_work_entry_values(self):
        self.ensure_one()
        version = self._bj_version()
        if not version:
            raise UserError(_(
                "%s n'a aucun contrat/version : impossible de lui rattacher une "
                "prestation.") % self.employee_id.name)
        return {
            'name': "%s : %s" % (self.work_entry_type_id.name, self.employee_id.name),
            'employee_id': self.employee_id.id,
            'version_id': version.id,
            'date': self.date,
            'duration': self.hours,
            'work_entry_type_id': self.work_entry_type_id.id,
            'company_id': self.employee_id.company_id.id or self.env.company.id,
        }
