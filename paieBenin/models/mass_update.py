from odoo import models, fields, api, _
from odoo.exceptions import UserError
import logging

_logger = logging.getLogger(__name__)


class BeninPayrollMassUpdate(models.TransientModel):
    _name = 'benin.payroll.mass.update.wizard'
    _description = "Modification groupée des éléments de paie (Bénin)"

    # --- Cible ---
    target_type = fields.Selection([
        ('all', "Tout le personnel"),
        ('department', "Par département"),
        ('job', "Par poste"),
        ('employees', "Employés sélectionnés"),
    ], string="Appliquer à", default='department', required=True)
    department_ids = fields.Many2many('hr.department', string="Départements")
    job_ids = fields.Many2many('hr.job', string="Postes")
    employee_ids = fields.Many2many('hr.employee', string="Employés")

    # --- Nature de la modification ---
    mode = fields.Selection([
        ('employee', "Champs fixes (sur la fiche employé)"),
        ('batch', "Éléments du mois (sur un lot de paie)"),
    ], string="Type", default='employee', required=True)

    emp_field = fields.Selection([
        ('salaire_base_categoriel', "Salaire de Base Catégoriel"),
        ('sursalaire', "Sursalaire"),
        ('prime_transport', "Prime de Transport"),
        ('prime_logement', "Indemnité de Logement"),
        ('prime_rendement', "Prime de Rendement"),
        ('prime_anciennete', "Prime d'Ancienneté"),
        ('prime_responsabilite', "Prime de Responsabilité"),
        ('prime_caisse', "Prime de Caisse"),
        ('avantage_logement', "Avantage Logement"),
        ('avantage_repas', "Avantage Repas"),
        ('avantage_vehicule', "Avantage Véhicule"),
        ('avantage_moto', "Avantage Moto de Fonction"),
        ('avantage_voiture', "Avantage Voiture de Fonction"),
    ], string="Champ à modifier")

    slip_field = fields.Selection([
        ('montant_heures_sup', "Heures Supplémentaires (Montant)"),
        ('prime_emulation', "Prime d'Émulation"),
        ('avance_salaire', "Avance sur Salaire"),
    ], string="Élément du mois")

    payslip_run_id = fields.Many2one('hr.payslip.run', string="Lot de Paie")

    # Montant fixe OU pourcentage d'une base
    value_type = fields.Selection([
        ('fixed', "Montant fixe"),
        ('percent', "% du salaire de base"),
    ], string="Type de valeur", default='fixed', required=True)
    base_type = fields.Selection([
        ('contractuel', "Salaire contractuel"),
        ('categoriel', "Salaire de base catégoriel"),
    ], string="Base du pourcentage", default='contractuel')
    value = fields.Float(string="Valeur (montant ou %)")

    def _emp_base(self, emp):
        return emp.wage if self.base_type == 'contractuel' else (emp.salaire_base_categoriel or 0.0)

    def _slip_base(self, slip):
        return slip._bj_wage() if self.base_type == 'contractuel' else slip._bj_base_categoriel()

    def _get_employees(self):
        self.ensure_one()
        Emp = self.env['hr.employee']
        if self.target_type == 'all':
            return Emp.search([])
        if self.target_type == 'department':
            if not self.department_ids:
                raise UserError(_("Sélectionnez au moins un département."))
            return Emp.search([('department_id', 'in', self.department_ids.ids)])
        if self.target_type == 'job':
            if not self.job_ids:
                raise UserError(_("Sélectionnez au moins un poste."))
            return Emp.search([('job_id', 'in', self.job_ids.ids)])
        if not self.employee_ids:
            raise UserError(_("Sélectionnez au moins un employé."))
        return self.employee_ids

    def action_apply(self):
        self.ensure_one()
        employees = self._get_employees()
        if not employees:
            raise UserError(_("Aucun employé ne correspond à la cible."))

        pct = self.value_type == 'percent'

        if self.mode == 'employee':
            if not self.emp_field:
                raise UserError(_("Choisissez le champ fixe à modifier."))
            if pct:
                for emp in employees:
                    emp.write({self.emp_field: self._emp_base(emp) * self.value / 100.0})
            else:
                employees.write({self.emp_field: self.value})
            message = _("%s employé(s) mis à jour. Pensez à recalculer les lots concernés.") % len(employees)
        else:
            if not self.payslip_run_id:
                raise UserError(_("Sélectionnez le lot de paie à modifier."))
            if not self.slip_field:
                raise UserError(_("Choisissez l'élément du mois à modifier."))
            slips = self.payslip_run_id.slip_ids.filtered(
                lambda s: s.employee_id in employees and s.state == 'draft')
            if not slips:
                raise UserError(_("Aucun bulletin en brouillon correspondant dans ce lot."))
            if pct:
                for slip in slips:
                    slip.write({self.slip_field: self._slip_base(slip) * self.value / 100.0})
            else:
                slips.write({self.slip_field: self.value})
            # Le recalcul peut échouer (règle mal paramétrée, barème absent).
            # Les valeurs saisies, elles, sont déjà écrites : on le dit, plutôt
            # que d'annoncer un recalcul qui n'a pas eu lieu.
            try:
                slips.compute_sheet()
                message = _("%s bulletin(s) mis à jour et recalculés.") % len(slips)
            except Exception as error:
                _logger.warning("Recalcul du lot %s impossible : %s",
                                self.payslip_run_id.display_name, error)
                message = _(
                    "%(count)s bulletin(s) mis à jour, mais le recalcul a échoué "
                    "(%(error)s). Relancez « Calculer la feuille » après avoir "
                    "corrigé le paramétrage.",
                    count=len(slips), error=error)

        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': _("Modification groupée"),
                'message': message,
                'type': 'success',
                'sticky': False,
            }
        }
