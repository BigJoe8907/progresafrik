# -*- coding: utf-8 -*-
"""Socle commun aux tests de la paie béninoise.

Monte une société, un employé et un bulletin exploitables sans dépendre de
données de démonstration, dont la présence n'est jamais garantie.
"""
from odoo.tests import TransactionCase


class BeninPayrollCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.company = cls.env.company
        cls.company._bj_ensure_its_brackets()

        # Paramétrage de référence : celui livré avec le module.
        cls.company.write({
            'bj_cnss_employee_rate': 3.6,
            'bj_cnss_employer_rate': 16.4,
            'bj_vps_rate': 4.0,
            'bj_cnss_ceiling': 0.0,
            'bj_its_allowance_rate': 10.0,
        })

        cls.structure = cls.env.ref('paieBenin.hr_payroll_structure_benin')

        cls.employee = cls.env['hr.employee'].create({
            'name': 'Employé Test Bénin',
            'company_id': cls.company.id,
            'salaire_base_categoriel': 200000.0,
            'sursalaire': 0.0,
            'prime_transport': 0.0,
            'prime_logement': 0.0,
            'prime_rendement': 0.0,
            'prime_anciennete': 0.0,
            'prime_responsabilite': 0.0,
            'prime_caisse': 0.0,
            'prime_emulation': 0.0,
            'prime_speciale': 0.0,
            'primes_diverses': 0.0,
            'avantage_logement': 0.0,
            'avantage_repas': 0.0,
            'avantage_vehicule': 0.0,
            'avantage_moto': 0.0,
            'avantage_voiture': 0.0,
        })

    def _bj_version(self):
        """Version de contrat du salarié de test, quel que soit le modèle."""
        for fname in ('version_id', 'contract_id'):
            if fname in self.employee._fields and self.employee[fname]:
                return self.employee[fname]
        self.skipTest("Aucune version de contrat sur cette base.")

    def _fixer_embauche(self, valeur):
        """Pose la date d'embauche là où la version d'Odoo la porte.

        Remonté ici depuis les classes de test : TestSoldeToutCompte
        l'appelait sans l'avoir, et ses deux tests d'indemnité de congés
        levaient une AttributeError au lieu de vérifier quoi que ce soit.
        """
        version = self._bj_version()
        for fname in ('contract_date_start', 'date_start', 'date_version'):
            if fname in version._fields:
                version[fname] = valeur
                return version
        self.skipTest("Aucun champ de date de contrat exploitable.")

    def _fixer_fin(self, valeur):
        """Pose la date de fin de contrat là où la version la porte."""
        version = self._bj_version()
        for fname in ('contract_date_end', 'date_end'):
            if fname in version._fields:
                version[fname] = valeur
                return version
        self.skipTest("Aucun champ de fin de contrat exploitable.")

    def _new_payslip(self, employee=None, **values):
        """Bulletin rattaché à la structure béninoise.

        Les champs de rattachement au contrat varient selon la version d'Odoo :
        on ne renseigne que ceux réellement présents sur le modèle.
        """
        employee = employee or self.employee
        Payslip = self.env['hr.payslip']
        vals = {
            'name': 'Bulletin de test',
            'employee_id': employee.id,
            'struct_id': self.structure.id,
            'company_id': self.company.id,
            'date_from': '2026-01-01',
            'date_to': '2026-01-31',
        }
        vals.update(values)
        return Payslip.create({k: v for k, v in vals.items() if k in Payslip._fields})
