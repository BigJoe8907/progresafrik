# -*- coding: utf-8 -*-
"""Tests du scan IA : le moteur (appel a l'API) est simule, on verifie la
traduction de l'extraction en facture / note de frais et les controles."""
import copy
import io
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import patch

from markupsafe import Markup
from PIL import Image

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.fields import Command
from odoo.tests import tagged
from odoo.tests.common import new_test_user
from odoo.tools.pdf import PdfFileReader

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

MOTEUR = 'odoo.addons.facture_scan_ia.models.moteur_ia.extraire'
DGI = 'odoo.addons.facture_scan_ia.models.dgi_sygmef.verifier'
CODE_DGI = "AAAA-BBBB-CCCC-DDDD-EEEE-FFFF"
NIM_DGI = "EM01234567"
# Page de resultat de la plateforme SyGMEF, reduite a ce que lit le module.
REPONSE_SYGMEF_TROUVEE = """<html><body>
<script>var message = "Facture non trouv\u00e9e";</script>
<div class="row"><div class="col-sm-6"><span>Facture trouv\u00e9e</span></div></div>
<div class="row bold center">FOURNISSEUR TEST SARL</div>
<div class="row"><div class="col-xs-6 bold left">IFU:</div><div class="col-xs-6 bold right">3202312345678</div></div>
<div class="row"><div class="col-xs-6 left">IFU de l'acheteur:</div><div class="col-xs-6 right">3201900000001</div></div>
<div class="row"><div class="col-xs-6 left">Nom de l'acheteur:</div><div class="col-xs-6 right">SOCIETE TEST</div></div>
<div class="row left"><div class="col-xs-8 left">Ramettes (B)</div><div class="col-xs-4 right">*1.000.000</div></div>
<div class="row bold "><div class="col-xs-6 left bold">TOTAL</div><div class="col-xs-6 right bold">*1.180.000</div></div>
<div class="row"><div class="row bold center">AAAA-BBBB-CCCC-DDDD-EEEE-FFFF</div></div>
<div class="row"><div class="col-xs-6 left">MECeF NIM:</div><div class="col-xs-6 right">EM01234567</div></div>
<div class="row"><div class="col-xs-6 left">MECeF Compteurs:</div><div class="col-xs-6 right">12/30 FV</div></div>
<div class="row"><div class="col-xs-6 left">MECeF Heure:</div><div class="col-xs-6 right">24/06/2026 12:06:43</div></div>
<div class="barcode"><img src="/barcode/qr" alt="F;EM01234567;AAAABBBBCCCCDDDDEEEEFFFF;3202312345678;20260624120643"/></div>
</body></html>"""
REPONSE_SYGMEF_INTROUVABLE = """<html><body><div class="row"><div class="alert alert-danger">
<h2>Facture non trouv\u00e9e</h2></div></div></body></html>"""
JETONS = {'modele': 'test', 'entree': 1, 'sortie': 1, 'cache_lu': 0, 'cache_ecrit': 0}


def _pdf_minimal(nb_pages=1):
    """PDF valide de pages blanches : les lecteurs PDF d'Odoo (pieces jointes
    embarquees, indexation) le lisent sans avertissement."""
    pages = b" ".join(b"%d 0 R" % (3 + rang) for rang in range(nb_pages))
    objets = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>" % (pages, nb_pages),
    ] + [b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>"] * nb_pages
    pdf = b"%PDF-1.4\n"
    positions = []
    for numero, objet in enumerate(objets, start=1):
        positions.append(len(pdf))
        pdf += b"%d 0 obj\n%s\nendobj\n" % (numero, objet)
    debut_xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objets) + 1)
    for position in positions:
        pdf += b"%010d 00000 n \n" % position
    pdf += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objets) + 1, debut_xref)
    return pdf


PDF_FACTURE = _pdf_minimal()


@tagged('post_install', '-at_install')
class TestScanIa(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data['company']
        # Verification DGI : activee dans ses propres tests seulement (pas
        # d'appel reseau dans les autres).
        cls.company.scan_ia_verification_dgi = False
        # La DGI donne ses totaux en F CFA : la devise de la societe de test en
        # tient lieu.
        cls.startClassPatcher(patch(
            'odoo.addons.facture_scan_ia.models.scan_ia_dgi.DEVISE_DGI', cls.company.currency_id.name))
        cls.journal = cls.company_data['default_journal_purchase']
        cls.compte_charge = cls.company_data['default_account_expense']
        cls.tva18 = cls.env['account.tax'].create({
            'name': "TVA 18 % achats",
            'amount': 18.0,
            'amount_type': 'percent',
            'type_tax_use': 'purchase',
            'company_id': cls.company.id,
        })
        cls.tva18_immo = cls.env['account.tax'].create({
            'name': "TVA 18 % Immo",
            'amount': 18.0,
            'amount_type': 'percent',
            'type_tax_use': 'purchase',
            'company_id': cls.company.id,
        })
        cls.aib1 = cls.env['account.tax'].create({
            'name': "AIB 1 %",
            'amount': 1.0,
            'amount_type': 'percent',
            'type_tax_use': 'purchase',
            'company_id': cls.company.id,
        })
        cls.date_facture = fields.Date.today() - timedelta(days=10)
        cls.donnees = {
            'type_document': 'facture',
            'type_facture': 'fournitures_bureau',
            'fournisseur': {
                'nom': "Papeterie du Littoral SARL",
                'ifu': "3202312345678",
                'rccm': "RB/COT/23 B 1234",
                'adresse': "Rue 123, Akpakpa",
                'ville': "Cotonou",
                'code_pays': "BJ",
                'telephone': "+229 21 00 00 00",
                'email': "contact@papeterie-littoral.example",
                'site_web': "",
                'compte_bancaire': "",
            },
            'numero_facture': "FAC-2026-0042",
            'date_facture': fields.Date.to_string(cls.date_facture),
            'date_echeance': "",
            'reference_commande': "",
            'devise': cls.company.currency_id.name,
            'code_mecef': "ABCD-EFGH-1234",
            'montants_lignes_ttc': False,
            'montant_ht': 100000.0,
            'montant_tva': 18000.0,
            'montant_ttc': 118000.0,
            'taxes': [{'nature': 'tva', 'libelle': "TVA 18 %", 'taux': 18.0,
                       'base': 100000.0, 'montant': 18000.0}],
            'lignes': [
                {'libelle': "Rames de papier A4", 'quantite': 20.0,
                 'prix_unitaire': 3000.0, 'remise_pct': 0.0, 'montant_ht': 60000.0,
                 'taux_tva': 18.0, 'compte_propose': cls.compte_charge.code,
                 'categorie_depense': ''},
                {'libelle': "Cartouches d'encre", 'quantite': 2.0,
                 'prix_unitaire': 20000.0, 'remise_pct': 0.0, 'montant_ht': 40000.0,
                 'taux_tva': 18.0, 'compte_propose': cls.compte_charge.code,
                 'categorie_depense': ''},
            ],
            'description_courte': "Fournitures de bureau",
            'lisibilite': 'bonne',
            'remarques': "",
        }

    def _piece(self, nom="facture.pdf"):
        return self.env['ir.attachment'].create({
            'name': nom,
            'raw': PDF_FACTURE,
            'mimetype': 'application/pdf',
        })

    def _scanner_facture(self, donnees):
        with patch(MOTEUR, return_value=(copy.deepcopy(donnees), JETONS)):
            return self.env['account.move']._scan_ia_creer_depuis_pieces(
                self._piece(), 'in_invoice', self.journal)

    def test_facture_complete(self):
        facture = self._scanner_facture(self.donnees)

        self.assertEqual(facture.scan_ia_state, 'done', facture.scan_ia_rapport)
        self.assertEqual(facture.partner_id.name, "Papeterie du Littoral SARL")
        self.assertEqual(facture.partner_id.vat, "3202312345678")
        self.assertEqual(facture.ref, "FAC-2026-0042")
        self.assertEqual(facture.invoice_date, self.date_facture)
        self.assertEqual(len(facture.invoice_line_ids), 2)
        self.assertEqual(facture.invoice_line_ids.account_id, self.compte_charge)
        self.assertEqual(facture.invoice_line_ids.tax_ids, self.tva18)
        self.assertAlmostEqual(facture.amount_untaxed, 100000.0)
        self.assertAlmostEqual(facture.amount_total, 118000.0)
        self.assertEqual(facture.message_main_attachment_id.res_id, facture.id)

    def test_fournisseur_existant_reconnu_par_ifu(self):
        existant = self.env['res.partner'].create({
            'name': "PAPETERIE LITTORAL", 'vat': "3202312345678", 'is_company': True})
        facture = self._scanner_facture(self.donnees)
        self.assertEqual(facture.partner_id, existant)
        # Champ vide complete, nom existant conserve.
        self.assertEqual(existant.name, "PAPETERIE LITTORAL")
        self.assertEqual(existant.city, "Cotonou")

    def test_rib_different_signale(self):
        existant = self.env['res.partner'].create({
            'name': "Papeterie du Littoral SARL", 'vat': "3202312345678", 'is_company': True})
        self.env['res.partner.bank'].create({'acc_number': "BJ0610100100000000000001", 'partner_id': existant.id})
        donnees = copy.deepcopy(self.donnees)
        donnees['fournisseur']['compte_bancaire'] = "BJ0610100100999999999999"
        facture = self._scanner_facture(donnees)
        self.assertEqual(facture.scan_ia_state, 'warning')
        self.assertEqual(len(existant.bank_ids), 1, "Un RIB existant ne doit jamais etre remplace.")

    def test_total_incoherent(self):
        donnees = copy.deepcopy(self.donnees)
        donnees['montant_ttc'] = 120000.0
        facture = self._scanner_facture(donnees)
        self.assertEqual(facture.scan_ia_state, 'warning')
        self.assertIn('120', facture.scan_ia_rapport)

    def test_doublon(self):
        self._scanner_facture(self.donnees)
        doublon = self._scanner_facture(self.donnees)
        self.assertEqual(doublon.scan_ia_state, 'warning')
        self.assertIn('Doublon', doublon.scan_ia_rapport)

    def test_aib_et_tva_pied_de_facture(self):
        donnees = copy.deepcopy(self.donnees)
        for ligne in donnees['lignes']:
            ligne['taux_tva'] = 0.0
        donnees['taxes'].append({'nature': 'aib', 'libelle': "AIB 1 %", 'taux': 1.0,
                                 'base': 100000.0, 'montant': 1000.0})
        donnees['montant_ttc'] = 119000.0
        facture = self._scanner_facture(donnees)
        self.assertEqual(facture.invoice_line_ids.tax_ids, self.tva18 | self.aib1)
        self.assertAlmostEqual(facture.amount_total, 119000.0)

    def test_regle_prioritaire(self):
        autre_compte = self.env['account.account'].create({
            'code': '999991',
            'name': "Compte impose",
            'account_type': 'expense',
            'company_ids': [Command.set(self.company.ids)],
        })
        self.env['facture.scan.regle'].create({
            'company_id': self.company.id,
            'mot_cle': "encre",
            'account_id': autre_compte.id,
        })
        facture = self._scanner_facture(self.donnees)
        ligne_encre = facture.invoice_line_ids.filtered(lambda l: 'encre' in l.name)
        self.assertEqual(ligne_encre.account_id, autre_compte)

    def test_regle_fournisseur_plus_precise(self):
        compte_type = self._compte('999993', "Compte du type")
        compte_fournisseur = self._compte('999994', "Compte du fournisseur")
        fournisseur = self.env['res.partner'].create({
            'name': "Papeterie du Littoral SARL", 'vat': "3202312345678", 'is_company': True})
        Regle = self.env['facture.scan.regle']
        Regle.create({'company_id': self.company.id, 'type_facture': 'fournitures_bureau',
                      'account_id': compte_type.id, 'sequence': 1})
        Regle.create({'company_id': self.company.id, 'partner_id': fournisseur.id,
                      'account_id': compte_fournisseur.id, 'sequence': 20})
        facture = self._scanner_facture(self.donnees)
        self.assertEqual(facture.invoice_line_ids.account_id, compte_fournisseur)

    # ------------------------------------------------------------------
    # Apprentissage des corrections
    # ------------------------------------------------------------------
    def _compte(self, code, nom):
        return self.env['account.account'].create({
            'code': code,
            'name': nom,
            'account_type': 'expense',
            'company_ids': [Command.set(self.company.ids)],
        })

    def test_apprentissage_regle_fournisseur(self):
        compte_corrige = self._compte('999995', "Compte corrige")
        facture = self._scanner_facture(self.donnees)
        self.assertEqual(facture.invoice_line_ids.scan_ia_compte_propose_id, self.compte_charge)
        facture.invoice_line_ids.account_id = compte_corrige
        facture.action_post()

        regle = self.env['facture.scan.regle'].search([('facture_id', '=', facture.id)])
        self.assertEqual(len(regle), 1)
        self.assertEqual(regle.etat, 'proposee')
        self.assertEqual(regle.partner_id, facture.partner_id)
        self.assertFalse(regle.mot_cle, "Toutes les lignes corrigees pareil : regle sur le fournisseur seul.")
        self.assertEqual(regle.account_id, compte_corrige)
        self.assertFalse(regle.tax_ids, "Les taxes n'ont pas ete corrigees.")

        # Proposee : pas encore appliquee.
        donnees = copy.deepcopy(self.donnees)
        donnees['numero_facture'] = "FAC-2026-0043"
        suivante = self._scanner_facture(donnees)
        self.assertEqual(suivante.invoice_line_ids.account_id, self.compte_charge)

        # Validee : appliquee au scan suivant.
        regle.action_valider()
        donnees['numero_facture'] = "FAC-2026-0044"
        suivante = self._scanner_facture(donnees)
        self.assertEqual(suivante.invoice_line_ids.account_id, compte_corrige)

    def test_apprentissage_regle_par_ligne(self):
        compte_corrige = self._compte('999996', "Consommables informatiques")
        facture = self._scanner_facture(self.donnees)
        ligne_encre = facture.invoice_line_ids.filtered(lambda l: 'encre' in l.name)
        ligne_encre.account_id = compte_corrige
        facture.action_post()

        regle = self.env['facture.scan.regle'].search([('facture_id', '=', facture.id)])
        self.assertEqual(len(regle), 1)
        self.assertEqual(regle.mot_cle, "Cartouches d'encre")
        self.assertEqual(regle.account_id, compte_corrige)

        # Meme correction sur une autre facture : la proposition est comptee.
        donnees = copy.deepcopy(self.donnees)
        donnees['numero_facture'] = "FAC-2026-0045"
        autre = self._scanner_facture(donnees)
        autre.invoice_line_ids.filtered(lambda l: 'encre' in l.name).account_id = compte_corrige
        autre.action_post()
        self.assertEqual(regle.nb_corrections, 2)
        self.assertEqual(regle.facture_id, autre)

        # Rejetee : n'est plus proposee.
        regle.action_rejeter()
        donnees['numero_facture'] = "FAC-2026-0046"
        encore = self._scanner_facture(donnees)
        encore.invoice_line_ids.filtered(lambda l: 'encre' in l.name).account_id = compte_corrige
        encore.action_post()
        self.assertFalse(self.env['facture.scan.regle'].search([('facture_id', '=', encore.id)]))

    def test_apprentissage_taxes_retirees(self):
        # Facture non normalisee : le comptable retire la TVA de toutes les lignes.
        facture = self._scanner_facture(self.donnees)
        facture.invoice_line_ids.tax_ids = False
        facture.action_post()

        regle = self.env['facture.scan.regle'].search([('facture_id', '=', facture.id)])
        self.assertEqual(len(regle), 1)
        self.assertTrue(regle.sans_taxes)
        self.assertFalse(regle.account_id, "Le compte n'a pas ete corrige.")

        # Remise en brouillon puis revalidation : pas de seconde correction comptee.
        facture.button_draft()
        facture.action_post()
        self.assertEqual(regle.nb_corrections, 1)

        regle.action_valider()
        donnees = copy.deepcopy(self.donnees)
        donnees['numero_facture'] = "FAC-2026-0047"
        suivante = self._scanner_facture(donnees)
        self.assertFalse(suivante.invoice_line_ids.tax_ids)
        self.assertEqual(suivante.invoice_line_ids.account_id, self.compte_charge)

    def test_apprentissage_sans_correction(self):
        facture = self._scanner_facture(self.donnees)
        facture.action_post()
        self.assertFalse(self.env['facture.scan.regle'].search([('partner_id', '=', facture.partner_id.id)]))

    def test_avoir_montants_negatifs(self):
        donnees = copy.deepcopy(self.donnees)
        donnees['type_document'] = 'avoir'
        for cle in ('montant_ht', 'montant_tva', 'montant_ttc'):
            donnees[cle] = -donnees[cle]
        for ligne in donnees['lignes']:
            ligne['prix_unitaire'] = -ligne['prix_unitaire']
            ligne['montant_ht'] = -ligne['montant_ht']
        avoir = self._scanner_facture(donnees)
        self.assertEqual(avoir.move_type, 'in_refund')
        self.assertEqual(avoir.scan_ia_state, 'done', avoir.scan_ia_rapport)
        self.assertAlmostEqual(avoir.amount_total, 118000.0)

    def test_remise_deja_deduite_du_montant(self):
        donnees = copy.deepcopy(self.donnees)
        # Prix unitaire illisible : il est deduit du montant de ligne, deja
        # net de la remise de 10 %.
        donnees['lignes'][0].update(prix_unitaire=0.0, remise_pct=10.0)
        facture = self._scanner_facture(donnees)
        ligne = facture.invoice_line_ids.filtered(lambda l: 'papier' in l.name)
        self.assertAlmostEqual(ligne.price_subtotal, 60000.0)
        self.assertAlmostEqual(facture.amount_untaxed, 100000.0)

    def test_nom_approchant_sans_modification_de_la_fiche(self):
        voisin = self.env['res.partner'].create({
            'name': "Papeterie du Littoral SARL - Agence de Parakou", 'is_company': True})
        donnees = copy.deepcopy(self.donnees)
        donnees['fournisseur'].update(ifu="", email="")
        facture = self._scanner_facture(donnees)
        self.assertEqual(facture.partner_id, voisin)
        self.assertEqual(facture.scan_ia_state, 'warning')
        self.assertFalse(voisin.city, "Une fiche rapprochee par approximation ne doit pas etre completee.")

    def test_echec_consigne(self):
        piece = self._piece()
        with patch(MOTEUR, side_effect=UserError("panne simulee")):
            facture = self.env['account.move']._scan_ia_creer_depuis_pieces(
                piece, 'in_invoice', self.journal)
        self.assertEqual(facture.scan_ia_state, 'error')
        self.assertIn("panne simulee", facture.scan_ia_erreur)
        self.assertTrue(facture.message_main_attachment_id)

        lecture = self._lectures(facture)
        self.assertEqual(len(lecture), 1)
        self.assertEqual(lecture.etat, 'error')
        self.assertIn("panne simulee", lecture.erreur)
        self.assertEqual(lecture.jetons_entree, 0)

    # ------------------------------------------------------------------
    # Verification aupres de la DGI
    # ------------------------------------------------------------------
    @staticmethod
    def _resultat_dgi(**valeurs):
        resultat = {
            'trouvee': True, 'nom_vendeur': "PAPETERIE DU LITTORAL SARL",
            'ifu_vendeur': "3202312345678", 'ifu_acheteur': "", 'nom_acheteur': "",
            'total': 118000.0, 'code': CODE_DGI, 'nim': NIM_DGI,
            'compteurs': "26/28 FV", 'heure': "24/06/2026 12:06:43", 'qr': "",
        }
        resultat.update(valeurs)
        return resultat

    def _donnees_dgi(self, donnees=None):
        return dict(copy.deepcopy(donnees or self.donnees), code_mecef=CODE_DGI, nim_mecef=NIM_DGI)

    def _scanner_facture_dgi(self, resultat=None, erreur=None):
        self.company.scan_ia_verification_dgi = True
        with patch(DGI, return_value=resultat, side_effect=erreur) as verifier:
            facture = self._scanner_facture(self._donnees_dgi())
        return facture, verifier

    def test_dgi_facture_confirmee(self):
        facture, verifier = self._scanner_facture_dgi(self._resultat_dgi())
        verifier.assert_called_once_with("AAAABBBBCCCCDDDDEEEEFFFF", NIM_DGI)
        self.assertEqual((facture.scan_ia_mecef_code, facture.scan_ia_mecef_nim), (CODE_DGI, NIM_DGI))
        self.assertEqual(facture.scan_ia_dgi_etat, 'confirmee')
        self.assertEqual(facture.scan_ia_state, 'done', facture.scan_ia_rapport)
        self.assertIn("Facture confirmee par la DGI", facture.scan_ia_rapport)
        with patch(DGI) as verifier:
            facture.action_post()
        verifier.assert_not_called()  # verification a jour : pas de nouvel appel
        self.assertEqual(facture.state, 'posted')

    def test_dgi_facture_introuvable_bloque_la_validation(self):
        facture, _verifier = self._scanner_facture_dgi({'trouvee': False})
        self.assertEqual(facture.scan_ia_dgi_etat, 'introuvable')
        self.assertEqual(facture.scan_ia_state, 'warning')
        self.assertIn("pas authentique", facture.scan_ia_rapport)
        with patch(DGI, return_value={'trouvee': False}) as verifier, \
                self.assertRaisesRegex(UserError, "DGI"):
            facture.action_post()
        verifier.assert_called_once()  # introuvable : verifiee a nouveau
        self.assertEqual(facture.state, 'draft')

        # Seul un responsable peut autoriser la validation sans la DGI.
        valeurs = {'company_id': self.company.id, 'company_ids': [Command.set(self.company.ids)]}
        comptable = new_test_user(
            self.env, 'comptable_dgi', groups='base.group_user,account.group_account_invoice', **valeurs)
        with self.assertRaises(AccessError):
            facture.with_user(comptable).action_scan_ia_dgi_deroger()
        responsable = new_test_user(
            self.env, 'responsable_dgi', groups='base.group_user,account.group_account_manager', **valeurs)
        facture.with_user(responsable).action_scan_ia_dgi_deroger()
        self.assertEqual(facture.scan_ia_dgi_etat, 'derogation')
        self.assertEqual(facture.scan_ia_dgi_derogation_uid, responsable)
        with patch(DGI) as verifier:
            facture.action_post()
        verifier.assert_not_called()
        self.assertEqual(facture.state, 'posted')

    def test_dgi_document_modifie_apres_confirmation(self):
        facture, _verifier = self._scanner_facture_dgi(self._resultat_dgi())
        self.assertEqual(facture.scan_ia_dgi_etat, 'confirmee')
        facture.invoice_line_ids[0].price_unit = 4000.0
        facture.invalidate_recordset(['scan_ia_dgi_ecarts'])
        self.assertIn("total de", facture.scan_ia_dgi_ecarts)
        with patch(DGI) as verifier, self.assertRaisesRegex(UserError, "ecart avec la DGI"):
            facture.action_post()
        verifier.assert_not_called()
        # Un responsable peut autoriser la validation d'une facture « confirmee »
        # dont le document ne concorde plus.
        responsable = new_test_user(
            self.env, 'responsable_dgi2', groups='base.group_user,account.group_account_manager',
            company_id=self.company.id, company_ids=[Command.set(self.company.ids)])
        facture.with_user(responsable).action_scan_ia_dgi_deroger()
        self.assertEqual(facture.scan_ia_dgi_etat, 'derogation')
        facture.action_post()
        self.assertEqual(facture.state, 'posted')

    def test_dgi_total_illisible(self):
        facture, _verifier = self._scanner_facture_dgi(self._resultat_dgi(total=None))
        self.assertEqual(facture.scan_ia_dgi_etat, 'ecart')
        self.assertIn("total non lu", facture.scan_ia_rapport)

    def test_dgi_nim_manquant(self):
        from odoo.addons.facture_scan_ia.models import dgi_sygmef
        self.company.scan_ia_verification_dgi = True
        donnees = dict(self._donnees_dgi(), nim_mecef="")
        with patch(DGI, side_effect=dgi_sygmef.FormulaireRenvoye("formulaire renvoye")) as verifier:
            facture = self._scanner_facture(donnees)
        verifier.assert_called_once_with("AAAABBBBCCCCDDDDEEEEFFFF", "")
        self.assertEqual(facture.scan_ia_dgi_etat, 'nim_manquant')

    def test_dgi_nim_fourni_par_la_dgi(self):
        self.company.scan_ia_verification_dgi = True
        with patch(DGI, return_value=self._resultat_dgi()):
            facture = self._scanner_facture(dict(self._donnees_dgi(), nim_mecef=""))
        self.assertEqual((facture.scan_ia_dgi_etat, facture.scan_ia_mecef_nim), ('confirmee', NIM_DGI))

    def test_dgi_ecart_de_total(self):
        facture, _verifier = self._scanner_facture_dgi(self._resultat_dgi(total=100000.0))
        self.assertEqual(facture.scan_ia_dgi_etat, 'ecart')
        self.assertIn("total de", facture.scan_ia_rapport)
        with patch(DGI) as verifier, self.assertRaisesRegex(UserError, "ecart avec la DGI"):
            facture.action_post()
        verifier.assert_not_called()  # facture trouvee : seul le document est recompare

    def test_dgi_autre_fournisseur(self):
        facture, _verifier = self._scanner_facture_dgi(self._resultat_dgi(ifu_vendeur="3209999999999"))
        self.assertEqual(facture.scan_ia_dgi_etat, 'ecart')
        self.assertIn("3209999999999", facture.scan_ia_rapport)

    def test_dgi_aib_hors_total(self):
        # AIB 1 % ajoute dans Odoo, absent du total enregistre a la DGI : admis.
        facture, _verifier = self._scanner_facture_dgi(self._resultat_dgi())
        facture.invoice_line_ids.tax_ids = self.tva18 | self.aib1
        self.assertAlmostEqual(facture.amount_total, 119000.0)
        self.assertFalse(facture._scan_ia_dgi_ecarts_enregistres())
        facture.scan_ia_dgi_total = 125000.0
        self.assertTrue(facture._scan_ia_dgi_ecarts_enregistres())

    def test_dgi_injoignable_verifiee_a_la_validation(self):
        from odoo.addons.facture_scan_ia.models import dgi_sygmef
        facture, _verifier = self._scanner_facture_dgi(erreur=dgi_sygmef.ServiceIndisponible("delai depasse"))
        self.assertEqual(facture.scan_ia_dgi_etat, 'indisponible')
        self.assertEqual(facture.scan_ia_state, 'warning')
        with patch(DGI, return_value=self._resultat_dgi()) as verifier:
            facture.action_post()
        verifier.assert_called_once()
        self.assertEqual((facture.state, facture.scan_ia_dgi_etat), ('posted', 'confirmee'))

    def test_dgi_code_corrige(self):
        facture, _verifier = self._scanner_facture_dgi({'trouvee': False})
        facture.scan_ia_mecef_code = "AAAA-BBBB-CCCC-DDDD-EEEE-FFFG"
        self.assertFalse(facture.scan_ia_dgi_etat, "Code corrige : l'ancienne verification ne vaut plus.")
        with patch(DGI, return_value=self._resultat_dgi()) as verifier:
            facture.action_scan_ia_dgi_verifier()
        verifier.assert_called_once_with("AAAABBBBCCCCDDDDEEEEFFFG", NIM_DGI)
        self.assertEqual(facture.scan_ia_dgi_etat, 'confirmee')

    def test_dgi_code_incomplet(self):
        self.company.scan_ia_verification_dgi = True
        with patch(DGI) as verifier:
            facture = self._scanner_facture(self.donnees)  # code de 12 caracteres
        verifier.assert_not_called()
        self.assertEqual(facture.scan_ia_dgi_etat, 'code_invalide')
        with self.assertRaises(UserError):
            facture.action_post()

    def test_dgi_desactivee(self):
        with patch(DGI) as verifier:
            facture = self._scanner_facture(self._donnees_dgi())
            facture.action_post()
        verifier.assert_not_called()
        self.assertEqual(facture.scan_ia_mecef_code, CODE_DGI)
        self.assertFalse(facture.scan_ia_dgi_etat)
        self.assertEqual(facture.state, 'posted')

    def test_dgi_note_de_frais(self):
        self.company.scan_ia_verification_dgi = True
        employe = self.env['hr.employee'].sudo().create({
            'name': "Employe DGI", 'company_id': self.company.id})
        with patch(MOTEUR, return_value=(self._donnees_dgi(self._donnees_recu()), JETONS)), \
                patch(DGI, return_value={'trouvee': False}):
            depense = self.env['hr.expense']._scan_ia_creer_depuis_pieces(self._piece("recu.jpg"), employe)
        self.assertEqual(depense.scan_ia_dgi_etat, 'introuvable')
        # sudo : l'utilisateur des tests comptables n'a pas les droits RH.
        with patch(DGI) as verifier:
            self.assertFalse(depense.sudo()._can_be_autovalidated(),
                             "Sans confirmation de la DGI, la note soumise attend un approbateur.")
        verifier.assert_not_called()
        with patch(DGI, return_value={'trouvee': False}), self.assertRaisesRegex(UserError, "approbation"):
            depense.sudo()._do_approve()
        with patch(DGI, return_value=self._resultat_dgi(total=11800.0)):
            depense.sudo()._do_approve()
        self.assertEqual(depense.scan_ia_dgi_etat, 'confirmee')
        self.assertEqual(depense.approval_state, 'approved')

    def test_dgi_lecture_reponse(self):
        from odoo.addons.facture_scan_ia.models import dgi_sygmef
        resultat = dgi_sygmef.lire_resultat(REPONSE_SYGMEF_TROUVEE)
        self.assertTrue(resultat['trouvee'])
        self.assertEqual(resultat['nom_vendeur'], "FOURNISSEUR TEST SARL")
        self.assertEqual(resultat['ifu_vendeur'], "3202312345678")
        self.assertEqual(resultat['ifu_acheteur'], "3201900000001")
        self.assertEqual(resultat['total'], 1180000.0)
        self.assertEqual(resultat['code'], CODE_DGI)
        self.assertEqual(resultat['nim'], NIM_DGI)
        self.assertEqual(resultat['heure'], "24/06/2026 12:06:43")
        self.assertEqual(dgi_sygmef.lire_resultat(REPONSE_SYGMEF_INTROUVABLE), {'trouvee': False})
        with self.assertRaises(dgi_sygmef.ReponseInattendue):
            dgi_sygmef.lire_resultat("<html><body>Maintenance</body></html>")
        with self.assertRaises(dgi_sygmef.FormulaireRenvoye):
            dgi_sygmef.lire_resultat('<html><body><form><input name="signature"/><input name="mrc"/></form></body></html>')
        self.assertTrue(dgi_sygmef.lire_resultat(
            '<?xml version="1.0" encoding="utf-8"?>' + REPONSE_SYGMEF_TROUVEE)['trouvee'])
        self.assertEqual(dgi_sygmef.montant("*118.000 FCFA"), 118000.0)
        self.assertEqual(dgi_sygmef.montant("*-118.000"), -118000.0)
        self.assertEqual(dgi_sygmef.montant("*0,00"), 0.0)
        self.assertIsNone(dgi_sygmef.montant(""))

    def test_dgi_requete(self):
        # Le formulaire est envoye avec le jeton anti-falsification de la page.
        from odoo.addons.facture_scan_ia.models import dgi_sygmef
        page = SimpleNamespace(
            content=b'<form><input name="__RequestVerificationToken" value="jeton-test"/></form>',
            raise_for_status=lambda: None)
        reponse = SimpleNamespace(content=REPONSE_SYGMEF_TROUVEE.encode(), raise_for_status=lambda: None)
        self.addCleanup(dgi_sygmef._derniere_panne.__setitem__, 0, None)
        dgi_sygmef._derniere_panne[0] = None
        with patch('requests.Session.get', return_value=page), \
                patch('requests.Session.post', return_value=reponse) as envoi:
            resultat = dgi_sygmef.verifier("aaaabbbbccccddddeeeeffff", "em01234567")
        self.assertTrue(resultat['trouvee'])
        self.assertEqual(envoi.call_args.kwargs['data'], {
            '__RequestVerificationToken': "jeton-test",
            'signature': CODE_DGI,
            'mrc': NIM_DGI,
        })

        # Plateforme en panne : pas de nouvel appel pendant la pause qui suit.
        import requests
        with patch('requests.Session.get', side_effect=requests.ConnectionError("hors service")) as appel:
            with self.assertRaises(dgi_sygmef.ServiceIndisponible):
                dgi_sygmef.verifier(CODE_DGI, NIM_DGI)
            with self.assertRaises(dgi_sygmef.ServiceIndisponible):
                dgi_sygmef.verifier(CODE_DGI, NIM_DGI)
        self.assertEqual(appel.call_count, 1)

    # ------------------------------------------------------------------
    # Tableau de bord
    # ------------------------------------------------------------------
    def _lectures(self, document):
        return self.env['facture.scan.lecture'].sudo().search([
            ('res_model', '=', document._name), ('res_id', '=', document.id)])

    def test_tableau_de_bord_lecture(self):
        facture = self._scanner_facture(self.donnees)
        lecture = self._lectures(facture)
        self.assertEqual(len(lecture), 1)
        self.assertEqual(lecture.etat, 'done')
        self.assertEqual(lecture.company_id, self.company)
        self.assertEqual(lecture.partner_id, facture.partner_id)
        self.assertEqual(lecture.type_facture, 'fournitures_bureau')
        self.assertEqual(lecture.nb_points, 0)
        self.assertEqual((lecture.modele_ia, lecture.jetons_entree, lecture.jetons_sortie), ('test', 1, 1))
        self.assertEqual(lecture.cout, 0.0, "Modele sans tarif connu.")
        self.assertEqual(lecture.action_ouvrir_document()['res_id'], facture.id)

        # Relecture du meme document : une ligne de plus, la premiere reste.
        jetons = dict(JETONS, modele='claude-opus-5-5', entree=1000, sortie=2000)
        with patch(MOTEUR, return_value=(copy.deepcopy(self.donnees), jetons)):
            facture.action_scan_ia()
        lectures = self._lectures(facture)
        self.assertEqual(len(lectures), 2)
        self.assertAlmostEqual(lectures[0].cout, (1000 * 4 + 2000 * 20) / 1_000_000)

    def test_tableau_de_bord_echec_facture(self):
        # Reponse de l'API inexploitable : l'echec garde ses jetons (factures).
        from odoo.addons.facture_scan_ia.models import moteur_ia
        jetons = dict(JETONS, modele='claude-opus-5-5', entree=1000, sortie=32000)
        with patch(MOTEUR, side_effect=moteur_ia.ErreurLecture("trop long", jetons)):
            facture = self.env['account.move']._scan_ia_creer_depuis_pieces(
                self._piece(), 'in_invoice', self.journal)
        self.assertEqual(facture.scan_ia_state, 'error')
        lecture = self._lectures(facture)
        self.assertEqual((lecture.etat, lecture.jetons_sortie), ('error', 32000))
        self.assertAlmostEqual(lecture.cout, (1000 * 4 + 32000 * 20) / 1_000_000)
        self.assertEqual(lecture.utilisateur_id, self.env.user)

    def test_cout_estime(self):
        from odoo.addons.facture_scan_ia.models import moteur_ia
        million = 1_000_000
        jetons = {'modele': 'claude-opus-5-5', 'entree': million, 'sortie': million,
                  'cache_lu': million, 'cache_ecrit': million}
        self.assertAlmostEqual(moteur_ia.cout_estime(jetons), 4 + 20 + 0.2 + 5)
        # Le nom le plus long l'emporte : claude-opus-5-5 n'est pas claude-opus-5.
        self.assertAlmostEqual(moteur_ia.cout_estime(dict(jetons, modele='claude-opus-5')),
                               5 + 25 + 0.5 + 6.25)
        self.assertEqual(moteur_ia.cout_estime({'modele': 'inconnu', 'entree': million}), 0.0)
        self.assertEqual(moteur_ia.cout_estime(None), 0.0)

    def test_choix_taxe(self):
        Move = self.env['account.move']
        self.assertEqual(Move._scan_ia_taxe(self.company, 18.0, 'tva'), self.tva18)
        self.assertEqual(Move._scan_ia_taxe(self.company, 18.0, 'tva', immobilisation=True), self.tva18_immo)
        self.assertEqual(Move._scan_ia_taxe(self.company, 1.0, 'aib'), self.aib1)
        self.assertFalse(Move._scan_ia_taxe(self.company, 0.0, 'tva'))

    def test_prix_unitaire_taxe_incluse(self):
        prix = self.env['account.move']._scan_ia_prix_unitaire
        exclue = [SimpleNamespace(amount=18.0, amount_type='percent', price_include=False)]
        incluse = [SimpleNamespace(amount=18.0, amount_type='percent', price_include=True)]
        self.assertAlmostEqual(prix(1000.0, 18.0, False, exclue), 1000.0)
        self.assertAlmostEqual(prix(1180.0, 18.0, True, exclue), 1000.0)
        self.assertAlmostEqual(prix(1000.0, 18.0, False, incluse), 1180.0)
        self.assertAlmostEqual(prix(1180.0, 18.0, True, incluse), 1180.0)

    def _donnees_recu(self):
        donnees = copy.deepcopy(self.donnees)
        donnees.update({
            'type_document': 'recu',
            'type_facture': 'restauration_reception',
            'montant_ht': 10000.0,
            'montant_tva': 1800.0,
            'montant_ttc': 11800.0,
            'lignes': [{'libelle': "Dejeuner", 'quantite': 1.0, 'prix_unitaire': 10000.0,
                        'remise_pct': 0.0, 'montant_ht': 10000.0, 'taux_tva': 18.0,
                        'compte_propose': '', 'categorie_depense': ''}],
            'description_courte': "Dejeuner client",
        })
        return donnees

    def test_note_de_frais(self):
        # sudo : l'utilisateur des tests comptables n'a pas les droits RH.
        employe = self.env['hr.employee'].sudo().create({
            'name': "Employe scan", 'company_id': self.company.id})
        with patch(MOTEUR, return_value=(self._donnees_recu(), JETONS)):
            depense = self.env['hr.expense']._scan_ia_creer_depuis_pieces(self._piece("recu.jpg"), employe)
        self.assertEqual(depense.scan_ia_state, 'done', depense.scan_ia_rapport)
        self.assertAlmostEqual(depense.total_amount_currency, 11800.0)
        self.assertEqual(depense.tax_ids, self.tva18)
        self.assertAlmostEqual(depense.tax_amount_currency, 1800.0)
        self.assertEqual(depense.vendor_id.name, "Papeterie du Littoral SARL")
        self.assertEqual(depense.date, self.date_facture)
        lecture = self._lectures(depense)
        self.assertEqual((lecture.res_model, lecture.etat), ('hr.expense', 'done'))
        self.assertEqual(lecture.partner_id, depense.vendor_id)

    # ------------------------------------------------------------------
    # Plusieurs documents dans un meme fichier
    # ------------------------------------------------------------------
    @staticmethod
    def _avec_decoupage(donnees, plages, numero=None):
        donnees = copy.deepcopy(donnees)
        donnees['decoupage'] = [
            {'page_debut': debut, 'page_fin': fin, 'libelle': "Document"} for debut, fin in plages]
        if numero:
            donnees['numero_facture'] = numero
        return donnees

    def _pile(self, nb_pages, nom="pile.pdf"):
        return self.env['ir.attachment'].create({
            'name': nom,
            'raw': _pdf_minimal(nb_pages),
            'mimetype': 'application/pdf',
        })

    @staticmethod
    def _nb_pages(piece):
        return len(PdfFileReader(io.BytesIO(piece.raw), strict=False).pages)

    def _semblables(self, modele):
        pieces = self.env['ir.attachment'].search(
            [('res_model', '=', modele), ('name', '=like', 'pile (p. %')], order='id')
        return pieces, self.env[modele].browse(pieces.mapped('res_id'))

    def test_pdf_plusieurs_factures_decoupe(self):
        donnees = self._avec_decoupage(self.donnees, [(1, 1), (2, 3), (4, 4)])
        with patch(MOTEUR, return_value=(donnees, JETONS)):
            facture = self.env['account.move']._scan_ia_creer_depuis_pieces(
                self._pile(4), 'in_invoice', self.journal)

        self.assertEqual(facture.scan_ia_state, 'done', facture.scan_ia_rapport)
        self.assertAlmostEqual(facture.amount_total, 118000.0)
        self.assertEqual(facture.message_main_attachment_id.name, "pile (p. 1).pdf")
        self.assertEqual(self._nb_pages(facture.message_main_attachment_id), 1)
        self.assertIn("3 documents", facture.scan_ia_rapport)

        pieces, autres = self._semblables('account.move')
        pieces -= facture.message_main_attachment_id
        autres -= facture
        self.assertEqual(pieces.mapped('name'), ["pile (p. 2-3).pdf", "pile (p. 4).pdf"])
        self.assertEqual([self._nb_pages(piece) for piece in pieces], [2, 1])
        self.assertEqual(len(autres), 2)
        for autre, piece in zip(autres, pieces):
            self.assertEqual(autre.scan_ia_state, 'to_process')
            self.assertEqual(autre.move_type, 'in_invoice')
            self.assertEqual(autre.journal_id, self.journal)
            self.assertEqual(autre.message_main_attachment_id, piece)
            if 'extract_state' in autre._fields:
                self.assertEqual(autre.extract_state, 'done', "L'OCR d'Odoo ne doit pas les relire.")

        # Chaque morceau est lu a part, sans nouveau decoupage.
        suivante = autres[0]
        donnees = self._avec_decoupage(self.donnees, [(1, 2)], numero="FAC-2026-0050")
        with patch(MOTEUR, return_value=(donnees, JETONS)):
            suivante._scan_ia_executer()
        self.assertEqual(suivante.scan_ia_state, 'done', suivante.scan_ia_rapport)
        self.assertEqual(suivante.ref, "FAC-2026-0050")
        self.assertEqual(len(self._semblables('account.move')[1]), 3)

    def test_pdf_decoupage_incoherent(self):
        # Pages qui se chevauchent : rien n'est decoupe, le comptable est prevenu.
        donnees = self._avec_decoupage(self.donnees, [(1, 2), (2, 3)])
        with patch(MOTEUR, return_value=(donnees, JETONS)):
            facture = self.env['account.move']._scan_ia_creer_depuis_pieces(
                self._pile(3), 'in_invoice', self.journal)
        self.assertEqual(facture.scan_ia_state, 'warning')
        self.assertIn("n'a pas pu etre decoupe", facture.scan_ia_rapport)
        self.assertEqual(facture.message_main_attachment_id.name, "pile.pdf")
        self.assertFalse(self._semblables('account.move')[0])

    def test_pdf_decoupage_desactive(self):
        self.company.scan_ia_decouper_pdf = False
        donnees = self._avec_decoupage(self.donnees, [(1, 1), (2, 2)])
        with patch(MOTEUR, return_value=(donnees, JETONS)):
            facture = self.env['account.move']._scan_ia_creer_depuis_pieces(
                self._pile(2), 'in_invoice', self.journal)
        self.assertEqual(facture.scan_ia_state, 'warning')
        self.assertIn("seul le premier a ete lu", facture.scan_ia_rapport)
        self.assertFalse(self._semblables('account.move')[0])

    def test_pdf_plusieurs_recus_note_de_frais(self):
        employe = self.env['hr.employee'].sudo().create({
            'name': "Employe pile", 'company_id': self.company.id})
        donnees = self._avec_decoupage(self._donnees_recu(), [(1, 1), (2, 2)])
        with patch(MOTEUR, return_value=(donnees, JETONS)):
            depense = self.env['hr.expense']._scan_ia_creer_depuis_pieces(
                self._pile(2), employe, 'company_account')
        self.assertEqual(depense.scan_ia_state, 'done', depense.scan_ia_rapport)
        autre = self._semblables('hr.expense')[1] - depense
        self.assertEqual(len(autre), 1)
        self.assertEqual(autre.employee_id, employe)
        self.assertEqual(autre.payment_mode, 'company_account')
        self.assertEqual(autre.scan_ia_state, 'to_process')

    def test_plages_decoupage(self):
        Mixin = self.env['account.move']
        entrees = lambda *plages: [{'page_debut': d, 'page_fin': f} for d, f in plages]  # noqa: E731
        self.assertEqual(Mixin._scan_ia_plages(entrees((1, 1), (2, 4)), 4), [(1, 1), (2, 4)])
        self.assertEqual(Mixin._scan_ia_plages(entrees((1, 1), (3, 3)), 3), [(1, 1), (3, 3)])
        self.assertEqual(Mixin._scan_ia_plages(entrees((2, 3), (1, 1)), 3), [], "Desordre")
        self.assertEqual(Mixin._scan_ia_plages(entrees((1, 2), (2, 3)), 3), [], "Chevauchement")
        self.assertEqual(Mixin._scan_ia_plages(entrees((1, 1), (2, 5)), 4), [], "Hors du fichier")
        self.assertEqual(Mixin._scan_ia_plages(entrees((0, 1)), 4), [], "Page 0")
        self.assertEqual(Mixin._scan_ia_plages([{'page_debut': 'x'}], 4), [])

    # ------------------------------------------------------------------
    # Reception par e-mail
    # ------------------------------------------------------------------
    def _recevoir_facture_par_email(self, pieces):
        """Reproduit la passerelle de messagerie : message_new sur l'alias du
        journal d'achat, puis message_post des pieces jointes."""
        corps = Markup("<p>Veuillez trouver notre facture ci-jointe.</p>")
        facture = self.env['account.move'].message_new({
            'message_id': "<facture-scan-ia@example.com>",
            'from': "Papeterie du Littoral <contact@papeterie-littoral.example>",
            'email_from': "Papeterie du Littoral <contact@papeterie-littoral.example>",
            'subject': "Facture FAC-2026-0042",
            'body': corps,
        }, {'move_type': 'in_invoice', 'journal_id': self.journal.id, 'company_id': self.company.id})
        facture.message_post(
            body=corps, message_type='email', subtype_xmlid='mail.mt_comment',
            attachments=pieces)
        return facture

    @staticmethod
    def _image_png():
        tampon = io.BytesIO()
        Image.new('RGB', (40, 40), 'white').save(tampon, format='PNG')
        return tampon.getvalue()

    def test_email_facture_lue_par_ia(self):
        facture = self._recevoir_facture_par_email([("facture.pdf", PDF_FACTURE)])
        self.assertEqual(facture.scan_ia_state, 'to_process')
        if 'extract_state' in facture._fields:
            self.assertEqual(facture.extract_state, 'done', "L'OCR d'Odoo ne doit pas lire la facture en plus.")
        self.assertEqual(facture.message_main_attachment_id.name, "facture.pdf")

        # Tache de fond : lecture de la facture mise en file d'attente.
        facture = self.env['account.move'].browse(facture.id)
        with patch(MOTEUR, return_value=(copy.deepcopy(self.donnees), JETONS)):
            facture._scan_ia_executer()
        self.assertEqual(facture.scan_ia_state, 'done', facture.scan_ia_rapport)
        self.assertEqual(facture.partner_id.name, "Papeterie du Littoral SARL")
        self.assertAlmostEqual(facture.amount_total, 118000.0)

    def test_email_facture_reception_desactivee(self):
        self.company.scan_ia_email_factures = False
        facture = self._recevoir_facture_par_email([("facture.pdf", PDF_FACTURE)])
        self.assertFalse(facture.scan_ia_state)

    def test_email_note_de_frais(self):
        employe = self.env['hr.employee'].sudo().create({
            'name': "Employe mail", 'company_id': self.company.id,
            'work_email': "employe.scan@example.com"})
        image = self._image_png()
        corps = Markup("<p>Recu du dejeuner en piece jointe.</p>")
        Expense = self.env['hr.expense']
        # Accuse de reception envoye par Odoo a l'employe : hors du sujet du test.
        with patch.object(type(Expense), '_send_expense_success_mail'):
            depense = Expense.message_new({
                'message_id': "<recu-scan-ia@example.com>",
                'from': "Employe mail <employe.scan@example.com>",
                'email_from': "Employe mail <employe.scan@example.com>",
                'subject': "Dejeuner client",
                'body': corps,
                'attachments': [("recu.png", image, {})],
            })
        depense.message_post(
            body=corps, message_type='email', subtype_xmlid='mail.mt_comment',
            attachments=[("recu.png", image)])
        self.assertEqual(depense.employee_id, employe)
        self.assertEqual(depense.scan_ia_state, 'to_process')
        if 'extract_state' in depense._fields:
            self.assertEqual(depense.extract_state, 'done', "L'OCR d'Odoo ne doit pas lire le justificatif en plus.")

        depense = self.env['hr.expense'].browse(depense.id)
        with patch(MOTEUR, return_value=(self._donnees_recu(), JETONS)):
            depense._scan_ia_executer()
        self.assertEqual(depense.scan_ia_state, 'done', depense.scan_ia_rapport)
        self.assertAlmostEqual(depense.total_amount_currency, 11800.0)
