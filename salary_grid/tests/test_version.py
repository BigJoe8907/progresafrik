# -*- coding: utf-8 -*-
"""Masse salariale d'une case et propagation du barème aux contrats.

Odoo 19 : un contrat est une version de la fiche employé (hr.version). Il n'y
a plus d'état : « en cours », « clos » et « à venir » se lisent sur les dates
du contrat, comparées à la date du jour.
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestSalaryGrid(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.type_contrat = cls.env['hr.contract.type'].create({'name': "CDI test"})
        cls.categorie = cls.env['salary_grid.categorie_salariale'].create({
            'name': 'Catégorie A', 'code': 'A-TEST', 'num_ordre': 1,
        })
        cls.echelle = cls.env['salary_grid.echelle_salariale'].create({
            'name': 'Échelle A', 'code': 'A-TEST', 'num_ordre': 1,
            'categorie_id': cls.categorie.id,
        })
        cls.echelon = cls.env['salary_grid.echelon_salariale'].create({
            'name': 'Échelon 10', 'code': '10-TEST', 'num_ordre': 10,
        })
        cls.grille = cls.env['salary_grid.grille_salaire'].create({
            'types_contrat': [(4, cls.type_contrat.id)],
            'name': 'Grille test A10',
            'code': 'A10-TEST',
            'montant': 200000,
            'echelle_id': cls.echelle.id,
            'ech_id': cls.echelon.id,
            'num_ordre': 21,
        })
        cls.employee = cls.env['hr.employee'].create({'name': 'Employé Test'})

    # Dates du contrat selon l'état qu'avait le contrat en Odoo 18
    @staticmethod
    def _dates(state):
        aujourdhui = fields.Date.today()
        return {
            'open': {'contract_date_start': aujourdhui - relativedelta(years=1),
                     'contract_date_end': False},
            'close': {'contract_date_start': aujourdhui - relativedelta(years=2),
                      'contract_date_end': aujourdhui - relativedelta(years=1)},
            'draft': {'contract_date_start': aujourdhui + relativedelta(months=2),
                      'contract_date_end': False},
        }[state]

    def _contrat(self, state='open', **vals):
        """La version de la fiche, mise sous contrat (celle créée avec la fiche)."""
        version = self.employee.version_id
        version.write(dict(self._dates(state),
                           contract_type_id=self.type_contrat.id,
                           grille_salaire=self.grille.id,
                           wage=self.grille.montant, **vals))
        return version

    def test_01_onchange_grille_met_a_jour_wage(self):
        contrat = self.env['hr.version'].new({
            'employee_id': self.employee.id,
            'contract_type_id': self.type_contrat.id,
            'grille_salaire': self.grille.id,
        })
        contrat._onchange_grille_salaire()
        self.assertEqual(contrat.wage, 200000)

    def test_02_masse_compte_le_contrat_en_cours(self):
        self._contrat()
        self.assertEqual(self.grille.masse, 200000)

    def test_03_masse_ignore_un_contrat_echu(self):
        self._contrat(state='close')
        self.assertEqual(self.grille.masse, 0)

    def test_04_masse_revient_a_zero_apres_suppression(self):
        """Un contrat clos, puis un nouveau contrat sur la même case : on
        supprime le nouveau (une fiche garde toujours au moins une version)."""
        self._contrat(state='close')
        debut = fields.Date.today() - relativedelta(months=1)
        nouveau = self.env['hr.version'].create({
            'employee_id': self.employee.id, 'date_version': debut,
            'contract_date_start': debut,
        })
        self.assertEqual(nouveau.grille_salaire, self.grille)
        self.assertEqual(self.grille.masse, 200000)
        nouveau.unlink()
        self.assertEqual(self.grille.masse, 0)

    def test_05_revalorisation_propagee_aux_contrats_en_cours(self):
        contrat = self._contrat()
        self.grille.write({'montant': 250000})
        self.assertEqual(contrat.wage, 250000)

    def test_06_revalorisation_epargne_un_contrat_echu(self):
        """Le barème du jour ne réécrit pas le salaire d'un contrat clos."""
        contrat = self._contrat(state='close')
        self.grille.write({'montant': 250000})
        self.assertEqual(contrat.wage, 200000)

    # ------------------------------------------------------------------
    # Renouvellement
    # ------------------------------------------------------------------
    def _renouveler(self, **vals):
        """Clôt le contrat de 2025 et en ouvre un en 2026, créé hors écran
        (import, API) : sans passer par create_version, qui recopierait tout."""
        self._contrat(state='close', contract_date_start='2025-01-01',
                      contract_date_end='2025-12-31')
        return self.env['hr.version'].create(dict({
            'employee_id': self.employee.id, 'date_version': '2026-01-01',
            'contract_date_start': '2026-01-01', 'wage': 0.0,
        }, **vals))

    def test_08_un_nouveau_contrat_reprend_la_position(self):
        nouveau = self._renouveler()
        self.assertEqual(nouveau.grille_salaire, self.grille)
        self.assertEqual(nouveau.grille_categorie_id, self.categorie)
        self.assertEqual(nouveau.grille_echelon_id, self.echelon)
        self.assertEqual(nouveau.wage, 200000,
                         "Sans salaire saisi, c'est le barème qui le fixe.")
        self.employee.invalidate_recordset()
        self.assertEqual(self.employee.grille_salaire, self.grille,
                         "La fiche employé ne doit pas se vider au renouvellement.")

    def test_09_un_salaire_renegocie_est_garde(self):
        nouveau = self._renouveler(wage=230000)
        self.assertEqual(nouveau.grille_salaire, self.grille)
        self.assertEqual(nouveau.wage, 230000)

    def test_10_une_autre_position_choisie_l_emporte(self):
        autre = self.env['salary_grid.grille_salaire'].create({
            'name': 'Grille test A11', 'code': 'A11-TEST', 'montant': 210000,
            'echelle_id': self.echelle.id, 'ech_id': self.echelon.id,
            'num_ordre': 22,
        })
        nouveau = self._renouveler(grille_salaire=autre.id)
        self.assertEqual(nouveau.grille_salaire, autre)
        self.assertEqual(nouveau.wage, 210000)

    def test_11_un_premier_contrat_n_invente_rien(self):
        premier = self.env['hr.version'].create({
            'employee_id': self.employee.id, 'date_version': '2026-02-01',
            'wage': 150000,
        })
        self.assertFalse(premier.grille_salaire)
        self.assertEqual(premier.wage, 150000)

    def test_12_l_ecran_montre_la_position_reprise(self):
        self._contrat(state='close', contract_date_start='2025-01-01',
                      contract_date_end='2025-12-31')
        nouveau = self.env['hr.version'].new({'employee_id': self.employee.id})
        nouveau._onchange_employee_grille()
        self.assertEqual(nouveau.grille_salaire, self.grille)
        self.assertEqual(nouveau.wage, 200000)

    def test_07_la_fiche_employe_relaie_le_contrat_en_cours(self):
        contrat = self._contrat()
        self.employee.invalidate_recordset()
        self.assertEqual(self.employee.version_id, contrat)
        self.assertEqual(self.employee.grille_salaire, self.grille)
