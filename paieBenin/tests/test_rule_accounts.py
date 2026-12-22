# -*- coding: utf-8 -*-
"""Comptes des règles de paie.

Odoo comptabilise règle par règle. Une règle sans compte ne produit aucune
ligne : le compte 422 cesse de correspondre au net payé, et rien ne le dit.
Et sur un montant négatif, Odoo inverse les deux comptes — c'est la source
d'erreur que ces tests verrouillent.
"""
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import BeninPayrollCommon


@tagged('post_install', '-at_install')
class TestRuleAccounts(BeninPayrollCommon):

    def _account(self, code, name):
        Account = self.env['account.account']
        existant = Account.search([('code', '=', code)], limit=1)
        if existant:
            return existant
        return Account.create({
            'code': code, 'name': name, 'account_type': 'expense',
            'company_ids': [(4, self.company.id)],
        })

    def _plan(self):
        for code, name in (('661100', "Salaires et commissions"),
                           ('661120', "Heures supplémentaires"),
                           ('422000', "Personnel, rémunération due"),
                           ('431100', "Allocations familiales"),
                           ('431200', "Accidents du travail"),
                           ('431300', "Caisse de retraite obligatoire"),
                           ('447210', "État, ITS à payer"),
                           ('447220', "État, VPS à payer"),
                           ('641310', "Versement patronal sur salaires"),
                           ('421100', "Personnel, avances"),
                           ('664100', "Charges sociales")):
            self._account(code, name)

    def test_a_foreign_chart_is_refused(self):
        """661100 et 431300 ne veulent rien dire hors SYSCOHADA."""
        etats_unis = self.env.ref('base.us', raise_if_not_found=False)
        if not etats_unis:
            self.skipTest("Pays de test indisponible.")
        self.company.country_id = etats_unis
        with self.assertRaises(UserError):
            self.company._bj_configure_rule_accounts()

    def _rule(self, code):
        return self.env['hr.salary.rule'].with_context(active_test=False).search(
            [('struct_id', '=', self.structure.id), ('code', '=', code)], limit=1)

    def test_the_deduction_accounts_are_entered_reversed(self):
        """Sur un montant négatif, Odoo crédite le compte saisi en débit.

        La CNSS salariale porte donc 431300 en « débit » et 422000 en
        « crédit » — l'inverse de l'intuition, et l'inverse produirait une
        entreprise créancière de la CNSS.
        """
        self._plan()
        self.company._bj_configure_rule_accounts()
        regle = self._rule('CNSS_S').with_company(self.company)
        self.assertEqual(regle.account_debit.code, '431300')
        self.assertEqual(regle.account_credit.code, '422000')

    def test_the_employee_share_goes_to_the_pension_account(self):
        """Les 3,6 % relèvent de la vieillesse, pas des allocations familiales."""
        self._plan()
        self.company._bj_configure_rule_accounts()
        self.assertEqual(
            self._rule('CNSS_S').with_company(self.company).account_debit.code,
            '431300')
        self.assertEqual(
            self._rule('CNSS_PF').with_company(self.company).account_credit.code,
            '431100')

    def test_employer_charges_hit_the_expense_account(self):
        self._plan()
        self.company._bj_configure_rule_accounts()
        for code, credit in (('CNSS_PENSION', '431300'),
                             ('CNSS_PF', '431100'),
                             ('CNSS_ATMP', '431200')):
            regle = self._rule(code).with_company(self.company)
            self.assertEqual(regle.account_debit.code, '664100',
                             "%s doit être débitée en charges sociales." % code)
            self.assertEqual(regle.account_credit.code, credit)

    def test_totals_stay_without_accounts(self):
        """Leur donner un compte doublerait l'écriture."""
        self._plan()
        self.company._bj_configure_rule_accounts()
        for code in ('GROSS', 'TOTAL_AI', 'NET', 'ADVANTAGES', 'AVANTAGE_DEDUC'):
            regle = self._rule(code)
            if not regle:
                continue
            vue = regle.with_company(self.company)
            self.assertFalse(vue.account_debit, "%s ne doit porter aucun compte." % code)
            self.assertFalse(vue.account_credit, "%s ne doit porter aucun compte." % code)

    def test_a_missing_code_is_reported_never_invented(self):
        """Mieux vaut une règle sans compte, signalée, qu'une imputation au hasard."""
        resultat = self.company._bj_configure_rule_accounts()
        self.assertTrue(resultat['codes_absents'],
                        "Sans plan comptable, les codes doivent être signalés.")
        self.assertNotIn('CNSS_S', resultat['remplies'])

    def test_the_opposition_waits_for_the_accountant(self):
        """Le compte du tiers saisissant se choisit, il ne se devine pas."""
        self._plan()
        resultat = self.company._bj_configure_rule_accounts()
        self.assertIn('OPPOSITION', resultat['non_traitees'])

    def test_the_reconciliation_is_switched_on(self):
        """Sans lettrage, le reversement à la CNSS n'apure jamais la charge."""
        self._plan()
        self.company._bj_configure_rule_accounts()
        for code in ('431100', '431200', '431300'):
            self.assertTrue(
                self.env['account.account'].search([('code', '=', code)], limit=1).reconcile,
                "Le compte %s doit être lettrable." % code)

    def test_the_setup_check_lists_the_rules_left_without_accounts(self):
        manquantes = self.company._bj_rules_without_accounts()
        self.assertIn('CNSS_S', manquantes)
        self.assertIn("sans compte comptable",
                      " ".join(self.company._bj_configuration_warnings()))

    def test_a_deduction_that_bypasses_the_personnel_account_is_flagged(self):
        """Une retenue qui ne touche pas le 422 désaligne le net du solde."""
        self._plan()
        avances = self._account('421100', "Personnel, avances")
        banque = self._account('521103', "Paiements sortants en suspens")
        regle = self._rule('AVANCE').with_company(self.company)
        regle.write({'account_debit': avances.id, 'account_credit': banque.id})
        resultat = self.company._bj_configure_rule_accounts()
        self.assertIn('AVANCE', [code for code, _c in resultat['a_verifier']])
        self.assertEqual(regle.account_credit, banque,
                         "Rien n'est écrasé : le point est signalé, pas corrigé.")

    def test_a_second_pass_changes_nothing(self):
        self._plan()
        self.company._bj_configure_rule_accounts()
        second = self.company._bj_configure_rule_accounts()
        self.assertFalse(second['remplies'], "Tout était déjà renseigné.")
        self.assertFalse(second['redressees'], "Le sens était déjà bon.")
        self.assertFalse(second['lettrees'], "Le lettrage était déjà actif.")

    def test_an_account_chosen_by_the_accountant_is_kept(self):
        """663400 pour le transport vaut mieux que le 661100 de la table."""
        self._plan()
        indemnites = self._account('663400', "Indemnités de transport")
        personnel = self._account('422000', "Personnel, rémunération due")
        regle = self._rule('OTHER_ALW').with_company(self.company)
        regle.write({'account_debit': indemnites.id,
                     'account_credit': personnel.id})
        resultat = self.company._bj_configure_rule_accounts()
        self.assertEqual(regle.account_debit, indemnites,
                         "Le choix du comptable ne doit pas être écrasé.")
        self.assertIn('OTHER_ALW', resultat['conservees'])

    def test_a_deduction_entered_the_intuitive_way_is_straightened(self):
        """Débit 422000 sur une retenue : Odoo inverse et crédite le personnel."""
        self._plan()
        personnel = self._account('422000', "Personnel, rémunération due")
        familiales = self._account('431100', "Allocations familiales")
        regle = self._rule('CNSS_S').with_company(self.company)
        regle.write({'account_debit': personnel.id,
                     'account_credit': familiales.id})
        resultat = self.company._bj_configure_rule_accounts()
        self.assertEqual(regle.account_debit.code, '431300')
        self.assertEqual(regle.account_credit.code, '422000')
        self.assertIn('CNSS_S', resultat['redressees'])
