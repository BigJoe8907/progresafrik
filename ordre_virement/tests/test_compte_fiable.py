# -*- coding: utf-8 -*-
"""Un compte de salarié naît fiable ; un compte de tiers, non."""
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestCompteFiable(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.salarie = cls.env['hr.employee'].create({'name': 'Salarié Compte Fiable'})
        cls.fournisseur = cls.env['res.partner'].create({'name': 'Fournisseur Compte'})

    def test_compte_salarie_fiable_par_defaut(self):
        compte = self.env['res.partner.bank'].create({
            'acc_number': '110000000001', 'partner_id': self.salarie.work_contact_id.id})
        self.assertTrue(compte.allow_out_payment)

    def test_compte_tiers_reste_non_fiable(self):
        compte = self.env['res.partner.bank'].create({
            'acc_number': '110000000002', 'partner_id': self.fournisseur.id})
        self.assertFalse(compte.allow_out_payment)

    def test_valeur_explicite_respectee(self):
        compte = self.env['res.partner.bank'].create({
            'acc_number': '110000000003', 'partner_id': self.salarie.work_contact_id.id,
            'allow_out_payment': False})
        self.assertFalse(compte.allow_out_payment)
