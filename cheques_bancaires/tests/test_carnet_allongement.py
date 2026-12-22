# -*- coding: utf-8 -*-
from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase


class TestCarnetAllongement(TransactionCase):
    """Un carnet genere est fige ; on l'allonge en le remettant en brouillon,
    et la regeneration ne cree que les cheques manquants."""

    def setUp(self):
        super().setUp()
        self.journal = self.env['account.journal'].create({
            'name': 'BANQUE TEST CARNET',
            'code': 'BTCA',
            'type': 'bank',
        })
        self.carnet = self.env['cheque.carnet'].create({
            'name': 'ATLANTIQUE 0005026-0005030',
            'journal_id': self.journal.id,
            'numero_debut': '0005026',
            'nombre': 5,
        })
        self.carnet.action_generer_cheques()

    def _numeros(self):
        return sorted(self.carnet.cheque_ids.mapped('numero'))

    def test_generation_fige_le_carnet(self):
        self.assertEqual(self.carnet.state, 'genere')
        self.assertEqual(self.carnet.nb_cheques, 5)
        with self.assertRaises(UserError):
            self.carnet.nombre = 8
        # Un champ hors plage reste modifiable.
        self.carnet.serie = 'AA'

    def test_allonger_ne_cree_que_les_manquants(self):
        premier = self.carnet.prochain_disponible()
        premier._emettre()

        self.carnet.action_remettre_brouillon()
        self.assertEqual(self.carnet.state, 'brouillon')
        self.carnet.nombre = 8
        self.carnet.action_generer_cheques()

        self.assertEqual(self.carnet.state, 'genere')
        self.assertEqual(self._numeros(), [
            '0005026', '0005027', '0005028', '0005029', '0005030',
            '0005031', '0005032', '0005033'])
        self.assertEqual(premier.state, 'emis', "un cheque utilise ne bouge pas")
        self.assertEqual(self.carnet.nb_disponibles, 7)
        # La reference suit la plage.
        self.assertEqual(self.carnet.name, 'ATLANTIQUE 0005026-0005033')

    def test_reduire_retire_les_disponibles_hors_plage(self):
        self.carnet.action_remettre_brouillon()
        self.carnet.nombre = 3
        # En brouillon, un cheque sorti de la plage n'est plus propose.
        self.carnet.cheque_ids.filtered(
            lambda c: c.numero in ('0005026', '0005027', '0005028'))._emettre()
        self.assertFalse(self.carnet.prochain_disponible())

        self.carnet.action_generer_cheques()
        self.assertEqual(self._numeros(), ['0005026', '0005027', '0005028'])

    def test_plage_qui_exclut_un_cheque_utilise_refusee(self):
        dernier = self.carnet.cheque_ids.filtered(
            lambda c: c.numero == '0005030')
        dernier._emettre()
        self.carnet.action_remettre_brouillon()
        with self.assertRaises(ValidationError):
            self.carnet.nombre = 3

    def test_reference_libre_inchangee(self):
        self.carnet.name = 'Carnet de la caisse'
        self.carnet.action_remettre_brouillon()
        self.carnet.nombre = 10
        self.assertEqual(self.carnet.name, 'Carnet de la caisse')

    def test_allongement_sur_un_autre_carnet_refuse(self):
        self.env['cheque.carnet'].create({
            'name': 'ATLANTIQUE 0005031-0005040',
            'journal_id': self.journal.id,
            'numero_debut': '0005031',
            'nombre': 10,
        })
        self.carnet.action_remettre_brouillon()
        with self.assertRaises(ValidationError):
            self.carnet.nombre = 6
