# -*- coding: utf-8 -*-
import base64
from datetime import date, timedelta

from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import AUJOURDHUI, AVANT, LUNDI, TresorerieCase


@tagged('post_install', '-at_install', 'plan_tresorerie')
class TestPlanTresorerie(TresorerieCase):
    """Cas de test du cahier des charges (chiffres fictifs)."""

    # ------------------------------------------------------------------
    # Cas du cahier des charges
    # ------------------------------------------------------------------
    def test_ventes_et_cloture_caisses(self):
        """Lundis precedents 610/720/680/950/700/690/300/710 k : 685 000,
        822 000 avec +20 %. Session ouverte : prevision maintenue et alerte.
        Cloture : les 790 000 encaisses remplacent la prevision ; la version
        figee conserve 822 000."""
        config, especes, produit = self._caisse_pos()
        historique = [610000, 720000, 680000, 950000,
                      700000, 690000, 300000, 710000]
        for semaines, montant in enumerate(historique, start=1):
            lundi = LUNDI - timedelta(weeks=semaines)
            self._session(config, especes, produit, [montant],
                          '%s 09:00:00' % lundi, '%s 19:00:00' % lundi)
        self.env['tresorerie.coef.saisonnier'].create({
            'name': 'Fetes de fin d\'annee', 'coefficient': 1.2,
            'date_debut': LUNDI, 'date_fin': date(2026, 12, 31)})
        Plan = self.env['tresorerie.plan'].with_context(
            tresorerie_aujourdhui=LUNDI)

        def ventes_du_lundi(plan, etat):
            return sum(plan.flux_ids.filtered(
                lambda f: f.date == LUNDI and f.etat == etat
                and f.rubrique_id.code == 'ENC-VTE').mapped('montant'))

        session = self._session(config, especes, produit, [790000],
                                '%s 08:00:00' % LUNDI)
        plan = Plan._plan_courant(self.company)
        self.assertEqual(ventes_du_lundi(plan, 'prevu'), 822000)
        self.assertEqual(ventes_du_lundi(plan, 'realise'), 0)
        self.assertTrue(plan.anomalie_ids.filtered(
            lambda a: a.categorie == 'caisse_ouverte'))
        hypothese = plan.flux_ids.filtered(
            lambda f: f.date == LUNDI and f.etat == 'prevu')[:1].hypothese
        self.assertIn('685 000', hypothese)
        self.assertIn('300 000', hypothese, "Minimum retire, explique")

        action = plan.with_user(self.directeur).with_context(
            tresorerie_aujourdhui=LUNDI).action_figer()
        fige = Plan.browse(action['res_id'])

        # Cloture le soir meme : le reel remplace la prevision.
        self._cloturer(session, '%s 19:00:00' % LUNDI)
        plan = Plan._plan_courant(self.company)
        self.assertEqual(ventes_du_lundi(plan, 'prevu'), 0)
        self.assertEqual(ventes_du_lundi(plan, 'realise'), 790000)
        self.assertFalse(plan.anomalie_ids.filtered(
            lambda a: a.categorie == 'caisse_ouverte'))
        self.assertEqual(ventes_du_lundi(fige, 'prevu'), 822000)

    def test_cloture_le_lendemain(self):
        """Une session du lundi cloturee le mardi matin est rattachee au
        lundi : elle ne diminue pas la prevision du mardi."""
        config, especes, produit = self._caisse_pos()
        for semaines in range(1, 9):
            for decalage, montant in ((0, 500000), (1, 400000)):
                jour = LUNDI - timedelta(weeks=semaines, days=-decalage)
                self._session(config, especes, produit, [montant],
                              '%s 09:00:00' % jour, '%s 19:00:00' % jour)
        mardi = LUNDI + timedelta(days=1)
        self._session(config, especes, produit, [450000],
                      '%s 09:00:00' % LUNDI, '%s 07:00:00' % mardi)
        plan = self.env['tresorerie.plan'].with_context(
            tresorerie_aujourdhui=mardi)._plan_courant(self.company)
        prevu_mardi = sum(plan.flux_ids.filtered(
            lambda f: f.date == mardi and f.etat == 'prevu').mapped('montant'))
        self.assertEqual(prevu_mardi, 400000)
        reel = plan.flux_ids.filtered(
            lambda f: f.etat == 'realise' and f.rubrique_id.code == 'ENC-VTE')
        self.assertEqual(sum(reel.mapped('montant')), 450000)
        self.assertFalse(plan.flux_ids.filtered(
            lambda f: f.date == LUNDI and f.etat == 'prevu'))

    def test_cheque_emis(self):
        """3 M en banque, cheque de 800 000 : disponible 2,2 M. Apres debit
        et rapprochement : toujours 2,2 M, sans autre mouvement."""
        self._alimenter(self.banque_compte, 3000000)
        self.assertEqual(self.uba.disponible, 3000000)
        paiement = self.env['account.payment'].create({
            'payment_type': 'outbound', 'partner_type': 'supplier',
            'partner_id': self.partner_a.id, 'amount': 800000,
            'journal_id': self.banque_journal.id, 'date': AUJOURDHUI,
        })
        paiement.action_post()
        self.uba.invalidate_recordset()
        self.assertEqual(self.uba.solde_rapproche, 3000000)
        self.assertEqual(self.uba.emis_en_attente, -800000)
        self.assertEqual(self.uba.disponible, 2200000)
        plan = self._plan()
        self.assertEqual(plan.tresorerie_actuelle, 2200000)
        self.assertEqual(plan.solde_debut, 3000000)
        flux = self._flux_de(plan, paiement.move_id)
        self.assertEqual(flux.etat, 'engage')
        self.assertEqual(flux.montant, -800000)

        # Debit en banque et rapprochement.
        debit = self._ecriture([(self.attente_sortant, 800000, None),
                                (self.banque_compte, -800000, None)],
                               AUJOURDHUI)
        (paiement.move_id.line_ids | debit.line_ids).filtered(
            lambda l: l.account_id == self.attente_sortant).reconcile()
        self.uba.invalidate_recordset()
        self.assertEqual(self.uba.solde_rapproche, 2200000)
        self.assertEqual(self.uba.emis_en_attente, 0)
        self.assertEqual(self.uba.disponible, 2200000)
        plan = self._plan()
        self.assertEqual(plan.tresorerie_actuelle, 2200000)
        self.assertFalse(self._flux_de(plan, debit),
                         "Le debit d'un cheque deja deduit est neutre.")
        self.assertEqual(self._flux_de(plan, paiement.move_id).etat,
                         'realise')

    def test_facturation_partielle(self):
        """Commande de 1 M facturee a 600 000 : 400 000 sur commande,
        600 000 sur facture, total prevu 1 M."""
        self.product_a.purchase_method = 'purchase'
        commande = self.env['purchase.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [Command.create({
                'product_id': self.product_a.id, 'product_qty': 10,
                'price_unit': 100000, 'tax_ids': [Command.clear()]})],
        })
        commande.order_line.date_planned = AUJOURDHUI
        commande.button_confirm()
        commande.action_create_invoice()
        facture = commande.invoice_ids
        facture.invoice_date = AUJOURDHUI
        facture.invoice_line_ids.quantity = 6
        facture.action_post()
        plan = self._plan()
        self.assertEqual(self._montant(plan, commande), -400000)
        self.assertEqual(self._montant(plan, facture), -600000)
        self.assertEqual(self._flux_de(plan, commande).etat, 'engage')

    def test_recurrent_et_compensation(self):
        """Une facture SBEE de 870 000 remplace son estimation de 900 000.
        Une facture OLA integralement compensee ne produit aucun
        decaissement."""
        sbee = self.env['res.partner'].create({'name': 'SBEE'})
        modele = self.env['tresorerie.recurrent'].create({
            'name': 'Electricite SBEE', 'partner_id': sbee.id,
            'montant': 900000, 'periodicite': '1', 'jour_echeance': 20,
            'date_debut': date(2026, 12, 1),
        })
        plan = self._plan()
        estimation = self._flux_de(plan, modele).filtered(
            lambda f: f.date == date(2026, 12, 20))
        self.assertEqual(estimation.montant, -900000)

        facture = self._facture(sbee, 870000)
        plan = self._plan()
        self.assertFalse(self._flux_de(plan, modele).filtered(
            lambda f: f.date <= date(2026, 12, 31)))
        self.assertEqual(self._flux_de(plan, facture).montant, -870000)

        ola = self.env['res.partner'].create({'name': 'OLA HOLDING'})
        facture_ola = self._facture(ola, 500000)
        compensation = self._ecriture([
            (facture_ola.line_ids.filtered(
                lambda l: l.account_id.account_type == 'liability_payable'
            ).account_id, 500000, ola),
            (self.company_data['default_account_receivable'], -500000, ola),
        ], AUJOURDHUI)
        (facture_ola.line_ids | compensation.line_ids).filtered(
            lambda l: l.account_id.account_type == 'liability_payable'
        ).reconcile()
        plan = self._plan()
        self.assertFalse(self._flux_de(plan, facture_ola))
        self.assertFalse(plan.flux_ids.filtered(
            lambda f: f.partner_id == ola))

    def test_recurrent_paie_et_impot(self):
        """La paie et l'ITS, reglees sans facture fournisseur : l'ecriture
        qui constate la dette remplace l'estimation, et le reste du sur les
        comptes de dette reste prevu jusqu'au reglement, sans double compte.
        """
        Account = self.env['account.account']
        Recurrent = self.env['tresorerie.recurrent']
        salaires = Account.create({
            'code': '422900', 'name': 'Remunerations dues test',
            'account_type': 'liability_current'})  # non lettrable
        its = Account.create({
            'code': '447900', 'name': 'ITS a payer test',
            'account_type': 'liability_current', 'reconcile': True})
        charge = Account.create({
            'code': '661900', 'name': 'Salaires test',
            'account_type': 'expense'})
        paie = Recurrent.create({
            'name': 'Salaires nets', 'remplacement': 'ecriture',
            'compte_dette_ids': [Command.set(salaires.ids)],
            'rubrique_id': self.env.ref(
                'plan_tresorerie.rubrique_salaires').id,
            'montant': 5000000, 'jour_echeance': 28,
            'date_debut': date(2026, 12, 1),
        })

        def decembre(plan, modele):
            return self._flux_de(plan, modele).filtered(
                lambda f: f.date <= date(2026, 12, 31))

        plan = self._plan()
        self.assertEqual(decembre(plan, paie).montant, -5000000)
        self.assertEqual(decembre(plan, paie).etat, 'prevu')

        # Ecriture de paie : 4,8 M constates, l'estimation tombe.
        self._ecriture([(charge, 4800000, None), (salaires, -4800000, None)],
                       date(2026, 12, 15))
        plan = self._plan()
        flux = decembre(plan, paie)
        self.assertEqual(flux.montant, -4800000)
        self.assertEqual(flux.etat, 'engage')
        self.assertEqual(flux.date, date(2026, 12, 28))

        # Virement de 3 M : il reste 1,8 M a regler.
        self._ecriture([(salaires, 3000000, None),
                        (self.banque_compte, -3000000, None)], AUJOURDHUI)
        self.assertEqual(decembre(self._plan(), paie).montant, -1800000)

        # Solde paye : plus rien en decembre, janvier reste estime.
        self._ecriture([(salaires, 1800000, None),
                        (self.banque_compte, -1800000, None)], AUJOURDHUI)
        plan = self._plan()
        self.assertFalse(decembre(plan, paie))
        self.assertEqual(self._flux_de(plan, paie).filtered(
            lambda f: f.date == date(2027, 1, 28)).montant, -5000000)

        # Une paie extournee ne remplace pas l'estimation.
        fevrier = self._ecriture([(charge, 4000000, None),
                                  (salaires, -4000000, None)],
                                 date(2027, 2, 2))
        fevrier._reverse_moves(cancel=True)
        self.assertEqual(self._flux_de(self._plan(), paie).filtered(
            lambda f: f.date == date(2027, 2, 28)).montant, -5000000)

        # ITS de novembre (300 000) comptabilise le 30/11, paye le 10/12 :
        # il remplace l'estimation de decembre. Un ITS d'octobre impaye
        # (200 000) est un arriere presente en semaine 1.
        impot = Recurrent.create({
            'name': 'ITS', 'remplacement': 'ecriture',
            'compte_dette_ids': [Command.set(its.ids)],
            'rubrique_id': self.env.ref('plan_tresorerie.rubrique_impots').id,
            'montant': 350000, 'jour_echeance': 10, 'decalage_facture': 30,
            'date_debut': date(2026, 12, 1),
        })
        self._ecriture([(charge, 200000, None), (its, -200000, None)],
                       date(2026, 10, 31))
        self._ecriture([(charge, 300000, None), (its, -300000, None)],
                       date(2026, 11, 30))
        plan = self._plan()
        flux = decembre(plan, impot)
        self.assertEqual(sum(flux.mapped('montant')), -500000)
        self.assertTrue(all(f.date == AUJOURDHUI for f in flux))
        self.assertEqual(sorted(flux.mapped('montant')), [-300000, -200000])
        self.assertTrue(plan.anomalie_ids.filtered(
            lambda a: a.categorie == 'report' and 'ITS' in a.message))
        self.assertEqual(self._flux_de(plan, impot).filtered(
            lambda f: f.date == date(2027, 1, 10)).montant, -350000)

    def test_recurrent_tva_sans_double_compte(self):
        """Une TVA due sur un compte fournisseur (liability_payable) suivie
        par une depense recurrente sort des dettes fournisseurs : declaration
        sans tiers et reglement non lettre au nom de la DGI ne laissent rien
        a payer."""
        tva = self.env['account.account'].create({
            'code': '444990', 'name': 'TVA due test',
            'account_type': 'liability_payable', 'reconcile': True})
        dgi = self.env['res.partner'].create({'name': 'DGI test'})
        modele = self.env['tresorerie.recurrent'].create({
            'name': 'TVA', 'remplacement': 'ecriture',
            'compte_dette_ids': [Command.set(tva.ids)],
            'rubrique_id': self.env.ref('plan_tresorerie.rubrique_impots').id,
            'montant': 1200000, 'jour_echeance': 15,
            'date_debut': date(2026, 12, 1),
        })
        declaration = self._ecriture([(self.capital, 1000000, None),
                                      (tva, -1000000, None)],
                                     date(2026, 12, 10))
        plan = self._plan()
        self.assertFalse(self._flux_de(plan, declaration),
                         "La TVA n'entre pas par les dettes fournisseurs.")
        self.assertEqual(self._flux_de(plan, modele).filtered(
            lambda f: f.date <= date(2026, 12, 31)).montant, -1000000)
        reglement = self._ecriture([(tva, 1000000, dgi),
                                    (self.banque_compte, -1000000, None)],
                                   AUJOURDHUI)
        plan = self._plan()
        self.assertFalse(self._flux_de(plan, modele).filtered(
            lambda f: f.date <= date(2026, 12, 31)))
        # Le reglement ne compte qu'une fois : en realise de la semaine.
        self.assertEqual(self._flux_de(plan, reglement).etat, 'realise')
        self.assertFalse(plan.flux_ids.filtered(
            lambda f: f.partner_id == dgi and f.etat != 'realise'))

    def test_recurrent_parametrage_refuse(self):
        """Fournisseur obligatoire en mode facture ; un compte de dette ne
        suit qu'une depense ; un compte qui recoit les factures fournisseurs
        est refuse."""
        Recurrent = self.env['tresorerie.recurrent']
        compte = self.env['account.account'].create({
            'code': '431900', 'name': 'CNSS test',
            'account_type': 'liability_current', 'reconcile': True})
        valeurs = {'name': 'CNSS', 'montant': 100000,
                   'date_debut': date(2026, 12, 1)}
        with self.assertRaises(ValidationError):
            Recurrent.create(valeurs)
        with self.assertRaises(ValidationError):
            Recurrent.create(dict(valeurs, remplacement='ecriture'))
        Recurrent.create(dict(valeurs, remplacement='ecriture',
                              compte_dette_ids=[Command.set(compte.ids)]))
        with self.assertRaises(ValidationError):
            Recurrent.create(dict(valeurs, name='CNSS bis',
                                  remplacement='ecriture',
                                  compte_dette_ids=[Command.set(compte.ids)]))
        fournisseur = self.env['res.partner'].create({'name': 'Frs test'})
        facture = self._facture(fournisseur, 100000)
        compte_frs = facture.line_ids.filtered(
            lambda l: l.display_type == 'payment_term').account_id
        with self.assertRaises(ValidationError):
            Recurrent.create(dict(valeurs, name='Mauvais',
                                  remplacement='ecriture',
                                  compte_dette_ids=[Command.set(
                                      compte_frs.ids)]))

    def test_transfert_interne(self):
        """500 000 de la caisse vers UBA : tresorerie totale inchangee ; la
        vue UBA augmente de 500 000 a reception des fonds."""
        self._alimenter(self.caisse_compte, 1000000)
        self._alimenter(self.banque_compte, 2000000)
        avant = self._plan().tresorerie_actuelle
        sortie = self._ecriture([(self.transit, 500000, None),
                                 (self.caisse_compte, -500000, None)],
                                AUJOURDHUI)
        plan = self._plan()
        self.assertEqual(plan.tresorerie_actuelle, avant)
        self.assertFalse(self._flux_de(plan, sortie))
        self.uba.invalidate_recordset()
        self.assertEqual(self.uba.disponible, 2000000)
        arrivee = self._ecriture([(self.banque_compte, 500000, None),
                                  (self.transit, -500000, None)], AUJOURDHUI)
        (sortie.line_ids | arrivee.line_ids).filtered(
            lambda l: l.account_id == self.transit).reconcile()
        plan = self._plan()
        self.assertEqual(plan.tresorerie_actuelle, avant)
        self.uba.invalidate_recordset()
        self.assertEqual(self.uba.disponible, 2500000)

    def test_decouvert_et_seuil(self):
        """Une demande de decouvert de 5 M laisse le plan officiel inchange.
        Seuil de 2 M et solde de 1,9 M : alerte."""
        self._alimenter(self.banque_compte, 1900000)
        avant = self._plan()
        tresorerie, capacite = avant.tresorerie_actuelle, \
            avant.capacite_actuelle
        self.env['tresorerie.ligne.credit'].create({
            'compte_id': self.uba.id, 'name': 'Demande de decouvert',
            'plafond': 5000000, 'date_debut': AVANT,
        })
        plan = self._plan()
        self.assertEqual(plan.tresorerie_actuelle, tresorerie)
        self.assertEqual(plan.capacite_actuelle, capacite)
        self.assertFalse(plan.flux_ids.filtered(lambda f: f.montant > 0))

        self.config.sudo().write({'seuil_alerte': 2000000,
                                  'seuil_confirme': True})
        plan = self._plan()
        self.assertTrue(plan.anomalie_ids.filtered(
            lambda a: a.categorie == 'sous_seuil'))
        self.assertTrue(plan.semaine_ids[0].alerte)
        self.assertTrue(plan.tension_date)

    def test_capacite_sans_double_deduction(self):
        """Solde negatif de 1 M et decouvert confirme de 3 M : part utilisee
        1 M, reliquat 2 M, capacite 2 M."""
        self._alimenter(self.banque_compte, -1000000)
        ligne = self.env['tresorerie.ligne.credit'].create({
            'compte_id': self.uba.id, 'name': 'Decouvert UBA',
            'plafond': 3000000, 'date_debut': AVANT,
        })
        ligne.with_user(self.directeur).action_confirmer()
        self.uba.invalidate_recordset()
        self.assertEqual(self.uba.utilise, 1000000)
        self.assertEqual(self.uba.reliquat, 2000000)
        self.assertEqual(self.uba.capacite, 2000000)

    def test_litige_et_report(self):
        fournisseur = self.env['res.partner'].create({'name': 'Farine SA'})
        echue = self._facture(fournisseur, 300000, jour=AVANT,
                              echeance=AVANT + timedelta(days=5))
        litige = self._facture(fournisseur, 200000)
        litige.sudo().write({'tresorerie_litige': True,
                             'tresorerie_litige_motif': 'Qualite'})
        plan = self._plan()
        flux = self._flux_de(plan, echue)
        self.assertEqual(flux.date, AUJOURDHUI, "Arriere en semaine 1")
        self.assertTrue(flux.en_retard)
        self.assertFalse(self._flux_de(plan, litige))
        self.assertTrue(plan.anomalie_ids.filtered(
            lambda a: a.categorie == 'litige'))
        with self.assertRaises(ValidationError):
            litige.sudo().write({'tresorerie_litige_motif': False})

        report = AUJOURDHUI + timedelta(days=21)
        echue.with_user(self.raf).write({'tresorerie_date_proposee': report})
        self.assertEqual(self._flux_de(self._plan(), echue).date,
                         AUJOURDHUI, "Report non valide : ignore")
        with self.assertRaises(UserError):
            echue.with_user(self.raf).write(
                {'tresorerie_report_valide': True})
        echue.with_user(self.directeur).write(
            {'tresorerie_report_valide': True})
        self.assertEqual(self._flux_de(self._plan(), echue).date, report)

    def test_droits_et_historique(self):
        """Le RAF ne peut valider sa saisie ni modifier un seuil. La version
        figee reste accessible et non modifiable."""
        piece = self.env['ir.attachment'].with_user(self.raf).create({
            'name': 'devis.pdf', 'datas': base64.b64encode(b'%PDF-1.4')})
        saisie = self.env['tresorerie.saisie'].with_user(self.raf).create({
            'name': 'Formation', 'nature': 'formation', 'sens': 'sortie',
            'montant': 250000, 'date': AUJOURDHUI + timedelta(days=3),
            'rubrique_id': self.env.ref(
                'plan_tresorerie.rubrique_autres_decaissements').id,
            'priorite': 'p3',
            'justificatif_ids': [Command.set(piece.ids)],
        })
        saisie.action_soumettre()
        with self.assertRaises(UserError):
            saisie.action_valider()
        with self.assertRaises(ValidationError):
            self.config.with_user(self.raf).write({'seuil_alerte': 1})
        self.assertFalse(self._flux_de(self._plan(), saisie),
                         "Non validee : hors plan")

        piece_dg = self.env['ir.attachment'].with_user(self.directeur).create({
            'name': 'billet.pdf', 'datas': base64.b64encode(b'%PDF-1.4')})
        propre = self.env['tresorerie.saisie'].with_user(
            self.directeur).create({
                'name': 'Voyage', 'nature': 'voyage', 'sens': 'sortie',
                'montant': 100000, 'date': AUJOURDHUI,
                'rubrique_id': saisie.rubrique_id.id, 'priorite': 'p3',
                'justificatif_ids': [Command.set(piece_dg.ids)],
            })
        propre.action_soumettre()
        with self.assertRaises(UserError):
            propre.action_valider()  # autovalidation

        saisie.with_user(self.directeur).action_valider()
        self.assertEqual(saisie.valide_par_id, self.directeur)
        plan = self._plan()
        self.assertEqual(self._flux_de(plan, saisie).montant, -250000)

        action = plan.with_user(self.directeur).with_context(
            tresorerie_aujourdhui=AUJOURDHUI).action_figer()
        fige = self.env['tresorerie.plan'].browse(action['res_id'])
        self.assertEqual(fige.state, 'fige')
        self.assertEqual(len(fige.flux_ids), len(plan.flux_ids))
        self.assertEqual(fige.solde_fin, plan.solde_fin)
        with self.assertRaises(UserError):
            fige.write({'name': 'autre'})
        with self.assertRaises(UserError):
            fige.flux_ids[:1].write({'montant': 1})
        with self.assertRaises(UserError):
            fige.unlink()
        with self.assertRaises(UserError):
            plan.with_user(self.raf).action_figer()
        # La version figee reste lisible en lecture seule.
        self.assertTrue(fige.with_user(self.raf).read(['name']))
        self.assertTrue(fige.with_user(self.lecteur).read(['solde_fin']))
        self.assertTrue(self.uba.with_user(self.lecteur).read(
            ['disponible', 'capacite', 'fiabilite']))

    def test_contournements_refuses(self):
        """Etat, auteur et validation ne s'ecrivent pas en direct ; une
        ligne de credit du RAF reste une simulation ; report et priorite
        restent a la direction, meme a la creation."""
        rubrique = self.env.ref(
            'plan_tresorerie.rubrique_autres_decaissements')
        Saisie = self.env['tresorerie.saisie'].with_user(self.raf)
        saisie = Saisie.create({
            'name': 'Forcee', 'sens': 'sortie', 'montant': 1000,
            'date': AUJOURDHUI, 'rubrique_id': rubrique.id,
            'priorite': 'p3', 'state': 'validee',
            'valide_par_id': self.directeur.id,
            'auteur_id': self.directeur.id,
        })
        self.assertEqual(saisie.state, 'brouillon')
        self.assertEqual(saisie.auteur_id, self.raf)
        self.assertFalse(saisie.valide_par_id)
        for vals in ({'state': 'validee'},
                     {'valide_par_id': self.directeur.id},
                     {'auteur_id': self.directeur2.id}):
            with self.assertRaises(UserError):
                saisie.write(vals)
        with self.assertRaises(UserError):
            self.env['tresorerie.saisie'].with_user(self.directeur).browse(
                saisie.id).write({'auteur_id': self.directeur2.id})

        ligne = self.env['tresorerie.ligne.credit'].with_user(self.raf).create({
            'compte_id': self.uba.id, 'name': 'Forcee', 'plafond': 9000000,
            'date_debut': AVANT, 'state': 'confirmee',
            'confirme_par_id': self.directeur.id})
        self.assertEqual(ligne.state, 'simulation')
        self.assertFalse(ligne.confirme_par_id)
        self.uba.invalidate_recordset()
        self.assertEqual(self.uba.plafond, 0)

        Move = self.env['account.move'].with_user(self.raf)
        vals = {'move_type': 'in_invoice', 'partner_id': self.partner_a.id,
                'invoice_date': AUJOURDHUI,
                'invoice_line_ids': [Command.create({
                    'name': 'x', 'quantity': 1, 'price_unit': 10})]}
        with self.assertRaises(UserError):
            Move.create(dict(vals, tresorerie_report_valide=True))
        with self.assertRaises(UserError):
            Move.create(dict(vals, tresorerie_priorite='p1'))
        self.assertTrue(Move.create(dict(
            vals, tresorerie_date_proposee=AUJOURDHUI)))

        with self.assertRaises(UserError):
            self.partner_a.with_user(self.comptable).write(
                {'tresorerie_priorite': 'p1'})
        self.partner_a.with_user(self.raf).write({'tresorerie_priorite': 'p1'})
        # Reecrire la meme valeur n'est pas une modification.
        self.partner_a.with_user(self.comptable).write(
            {'tresorerie_priorite': 'p1', 'name': self.partner_a.name})

    def test_reception_partielle(self):
        """Commande facturee a la reception : 10 commandes, 6 recues et
        facturees ; les 4 du reliquat restent prevues. Reliquat annule :
        plus rien a prevoir sur la commande."""
        self.product_a.write({'type': 'consu', 'purchase_method': 'receive'})
        commande = self.env['purchase.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [Command.create({
                'product_id': self.product_a.id, 'product_qty': 10,
                'price_unit': 100000, 'tax_ids': [Command.clear()]})],
        })
        commande.order_line.date_planned = AUJOURDHUI
        commande.button_confirm()
        reception = commande.picking_ids
        reception.move_ids.write({'quantity': 6, 'picked': True})
        reception.with_context(skip_backorder=True,
                               picking_ids_not_to_backorder=[]
                               ).button_validate()
        commande.action_create_invoice()
        facture = commande.invoice_ids
        facture.invoice_date = AUJOURDHUI
        facture.action_post()
        self.assertEqual(commande.invoice_status, 'invoiced')
        plan = self._plan()
        self.assertEqual(self._montant(plan, commande), -400000)
        self.assertEqual(self._montant(plan, facture), -600000)

        commande.picking_ids.filtered(
            lambda p: p.state not in ('done', 'cancel')).action_cancel()
        self.assertFalse(self._flux_de(self._plan(), commande))

    def test_avance_sur_commande(self):
        """Avance de 300 000 versee sur une commande de 1 M non facturee :
        deja sortie de la banque, elle n'est pas prevue une seconde fois."""
        self._alimenter(self.banque_compte, 3000000)
        self.product_a.purchase_method = 'purchase'
        commande = self.env['purchase.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [Command.create({
                'product_id': self.product_a.id, 'product_qty': 10,
                'price_unit': 100000, 'tax_ids': [Command.clear()]})],
        })
        commande.order_line.date_planned = AUJOURDHUI
        commande.button_confirm()
        avance = self.env['account.payment'].create({
            'payment_type': 'outbound', 'partner_type': 'supplier',
            'partner_id': self.partner_a.id, 'amount': 300000,
            'journal_id': self.banque_journal.id, 'date': AVANT,
        })
        avance.action_post()
        plan = self._plan()
        self.assertEqual(plan.tresorerie_actuelle, 2700000)
        self.assertEqual(self._montant(plan, commande), -700000)
        self.assertTrue(plan.anomalie_ids.filtered(
            lambda a: a.categorie == 'avance'))

    def test_journee_partiellement_close(self):
        """Une boutique clot avant que l'autre n'ouvre : le reste de la
        prevision du jour est maintenu jusqu'a la cloture de toutes."""
        config_a, especes, produit = self._caisse_pos()
        journal_b = self.env['account.journal'].create({
            'name': 'Caisse B', 'code': 'CSHB', 'type': 'cash'})
        self.env['tresorerie.compte'].create({
            'name': 'Caisse B', 'type': 'caisse',
            'account_id': journal_b.default_account_id.id})
        especes_b = self.env['pos.payment.method'].create({
            'name': 'Especes B', 'journal_id': journal_b.id,
            'receivable_account_id': especes.receivable_account_id.id})
        config_b = self.env['pos.config'].create({
            'name': 'Boutique B',
            'payment_method_ids': [Command.set(especes_b.ids)],
        })
        self.config.sudo().nb_observations = 1
        precedent = LUNDI - timedelta(weeks=1)
        self._session(config_a, especes, produit, [300000],
                      '%s 09:00:00' % precedent, '%s 19:00:00' % precedent)
        self._session(config_b, especes_b, produit, [400000],
                      '%s 09:00:00' % precedent, '%s 19:00:00' % precedent)
        self._session(config_a, especes, produit, [250000],
                      '%s 07:00:00' % LUNDI, '%s 12:00:00' % LUNDI)
        Plan = self.env['tresorerie.plan'].with_context(
            tresorerie_aujourdhui=LUNDI)

        def prevu_du_jour():
            return sum(Plan._plan_courant(self.company).flux_ids.filtered(
                lambda f: f.date == LUNDI and f.etat == 'prevu'
            ).mapped('montant'))

        self.assertEqual(prevu_du_jour(), 450000)
        self._session(config_b, especes_b, produit, [380000],
                      '%s 13:00:00' % LUNDI, '%s 19:00:00' % LUNDI)
        self.assertEqual(prevu_du_jour(), 0)

    def test_tableau_bord(self):
        """Tableau de bord : reserve aux roles, donnees transmissibles telles
        quelles au navigateur, plan calcule a l'ouverture par le RAF."""
        import json
        self._alimenter(self.banque_compte, 5000000)
        fournisseur = self.env['res.partner'].create({'name': 'Moulin tdb'})
        self._facture(fournisseur, 1200000,
                      echeance=AUJOURDHUI + timedelta(days=3))
        Plan = self.env['tresorerie.plan']

        with self.assertRaises(AccessError):
            Plan.with_user(self.comptable).get_tableau_bord()

        # Lecteur, avant tout calcul : pas de plan, pas d'erreur.
        vide = Plan.with_user(self.lecteur).get_tableau_bord()
        self.assertFalse(vide['plan'])
        self.assertTrue(vide['nb_comptes'])
        json.dumps(vide)

        # Un calcul qui echoue laisse la page ouverte, avec le motif.
        from unittest.mock import patch
        from odoo.addons.plan_tresorerie.models.tresorerie_moteur import \
            TresoreriePlanMoteur
        with patch.object(TresoreriePlanMoteur, '_calculer_un',
                          side_effect=UserError("Calcul impossible")):
            echec = Plan.with_user(self.raf).get_tableau_bord()
        self.assertFalse(echec['plan'])
        self.assertEqual(echec['erreur_calcul'], "Calcul impossible")

        # RAF : le plan est calcule a l'ouverture.
        donnees = Plan.with_user(self.raf).get_tableau_bord()
        json.dumps(donnees)
        self.assertEqual(donnees['plan']['state'], 'courant')
        self.assertEqual(len(donnees['semaines']), 13)
        self.assertEqual(len(donnees['jours']), 14)
        self.assertEqual(donnees['droits'],
                         {'raf': True, 'direction': False})
        self.assertEqual(donnees['plan']['tresorerie_actuelle'], 5000000)
        ligne = [l for l in donnees['decaissements']['lignes']
                 if l['tiers'] == 'Moulin tdb']
        self.assertEqual(len(ligne), 1)
        self.assertEqual(ligne[0]['montant'], 1200000)
        self.assertTrue(ligne[0]['source'])
        sorties = {r['name']: r['montant']
                   for r in donnees['rubriques']['sortie']}
        self.assertAlmostEqual(sum(sorties.values()), sum(
            s['decaissements'] for s in donnees['semaines']), places=2)

        reste = donnees['kpi']['semaine_1']
        self.assertEqual(reste['du'], '2026-12-16')
        self.assertGreaterEqual(reste['total'], 1200000)

        # Ni le lecteur ni une seconde ouverture le meme jour ne refont le
        # calcul.
        plan = Plan.browse(donnees['plan']['id'])
        calcule_le = plan.date_calcul
        lu = Plan.with_user(self.lecteur).get_tableau_bord()
        self.assertEqual(lu['plan']['id'], plan.id)
        self.assertFalse(lu['droits']['raf'])
        json.dumps(lu)
        with patch.object(TresoreriePlanMoteur, '_calculer_un') as calcul:
            Plan.with_user(self.raf).get_tableau_bord()
        calcul.assert_not_called()
        self.assertEqual(plan.date_calcul, calcule_le)

        # Le plan d'une autre societe ne s'ouvre pas.
        autre = self.env['res.company'].create({'name': 'Autre societe'})
        etranger = Plan.sudo().create({'name': 'Autre', 'company_id': autre.id})
        self.assertFalse(Plan.with_user(self.raf).get_tableau_bord(
            plan_id=etranger.id)['plan'])

        # Une version figee s'ouvre par son identifiant.
        fige = plan.sudo()._copier_fige('manuel', "Version test")
        version = Plan.with_user(self.lecteur).get_tableau_bord(
            plan_id=fige.id)
        self.assertEqual(version['plan']['state'], 'fige')
        self.assertIn(fige.id, [v['id'] for v in version['versions']])
        json.dumps(version)

    def test_cron_figer_lundi_une_seule_fois(self):
        self._alimenter(self.banque_compte, 1000000)
        Plan = self.env['tresorerie.plan'].with_context(
            tresorerie_aujourdhui=AUJOURDHUI)
        Plan._cron_figer_lundi()
        Plan._cron_figer_lundi()
        figes = Plan.search([('company_id', '=', self.company.id),
                             ('type_gel', '=', 'lundi')])
        self.assertEqual(len(figes), 1)
        self.assertEqual(figes.date_debut, date(2026, 12, 14))
