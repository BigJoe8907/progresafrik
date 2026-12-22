# -*- coding: utf-8 -*-
"""L'export Excel des virements : ce que la banque reçoit, et rien d'oublié."""
import base64
import io

import openpyxl

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestExportVirements(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.banque_a = env['res.bank'].create({'name': "Banque Alpha", 'bic': "BJ901"})
        cls.banque_b = env['res.bank'].create({'name': "Banque Bêta", 'bic': "BJ902"})
        type_structure = env['hr.payroll.structure.type'].create({'name': "Type export"})
        cls.structure = env['hr.payroll.structure'].create({
            'name': "Structure export", 'type_id': type_structure.id})
        cls.regle_net = env['hr.salary.rule'].create({
            'name': "Net", 'code': 'NET', 'struct_id': cls.structure.id,
            'category_id': env.ref('hr_payroll.NET').id,
            'amount_select': 'fix', 'amount_fix': 0.0,
        })
        cls.lot = env['hr.payslip.run'].create({
            'name': "Lot export", 'date_start': '2026-11-01', 'date_end': '2026-11-30',
            'bank_id': cls.banque_a.id,
        })
        cls.zannou = cls._salarie("ZANNOU Kpessou", cls.banque_b, "BJ2120200400274962400188", 150000.0)
        cls.adjovi = cls._salarie("ADJOVI Koffi", cls.banque_a, "011029083400", 250000.0)
        cls.agossa = cls._salarie("AGOSSA Rémi", cls.banque_a, "011029083401", 100000.0)
        # Sans compte : le fichier ne le paie pas, et doit le dire.
        cls.sans_compte = cls._salarie("HOUNSOU Afiavi", None, None, 80000.0)

    @classmethod
    def _salarie(cls, nom, banque, compte, net):
        env = cls.env
        salarie = env['hr.employee'].create({'name': nom})
        if banque:
            salarie.bank_account_id = env['res.partner.bank'].create({
                'acc_number': compte, 'bank_id': banque.id,
                'partner_id': salarie.work_contact_id.id,
            })
        contrat = env['hr.contract'].create({
            'name': "Contrat %s" % nom, 'employee_id': salarie.id, 'wage': net,
            'date_start': '2026-01-01', 'state': 'open',
        })
        bulletin = env['hr.payslip'].create({
            'name': "Bulletin %s" % nom, 'employee_id': salarie.id,
            'contract_id': contrat.id, 'struct_id': cls.structure.id,
            'payslip_run_id': cls.lot.id,
            'date_from': '2026-11-01', 'date_to': '2026-11-30',
        })
        # La ligne NET telle que le calcul la laisserait. Seuls les champs que
        # porte le modèle sont fournis : ils varient avec la version de la paie.
        Ligne = env['hr.payslip.line']
        Ligne.create({cle: valeur for cle, valeur in {
            'slip_id': bulletin.id, 'salary_rule_id': cls.regle_net.id,
            'name': "Net", 'code': 'NET', 'category_id': cls.regle_net.category_id.id,
            'contract_id': contrat.id, 'employee_id': salarie.id,
            'amount': net, 'quantity': 1.0, 'rate': 100.0,
        }.items() if cle in Ligne._fields})
        return salarie

    def _classeur(self):
        par_banque, ecartes = self.lot._ov_repartition()
        return openpyxl.load_workbook(io.BytesIO(
            self.lot._ov_classeur_virements(par_banque, ecartes)))

    @staticmethod
    def _lignes(feuille):
        return [[c for c in ligne] for ligne in feuille.iter_rows(min_row=5, values_only=True)]

    def test_les_virements_sont_groupes_par_banque_avec_leurs_totaux(self):
        lignes = self._lignes(self._classeur()["Virements"])
        noms = [l[2] for l in lignes]
        self.assertEqual(noms[:2], ["ADJOVI Koffi", "AGOSSA Rémi"],
                         "Banque Alpha d'abord, puis les noms dans l'ordre.")
        self.assertIn("Total Banque Alpha", lignes[2][0])
        self.assertEqual(lignes[2][6], 350000.0)
        self.assertEqual(noms[3], "ZANNOU Kpessou")
        self.assertIn("TOTAL GÉNÉRAL", lignes[-1][0])
        self.assertEqual(lignes[-1][6], 500000.0)

    def test_le_compte_reste_du_texte(self):
        """Un compte lu comme un nombre perdrait son zéro de tête."""
        lignes = self._lignes(self._classeur()["Virements"])
        self.assertEqual(lignes[0][5], "011029083400")
        self.assertEqual(lignes[3][5], "BJ2120200400274962400188")
        self.assertEqual(lignes[0][4], "BJ901")

    def test_le_libelle_dit_le_mois(self):
        lignes = self._lignes(self._classeur()["Virements"])
        self.assertIn("2026", lignes[0][7])
        self.assertNotIn("Lot export", lignes[0][7])

    def test_un_salarie_sans_compte_est_ecrit_dans_les_ecartes(self):
        classeur = self._classeur()
        noms = [l[2] for l in self._lignes(classeur["Virements"])]
        self.assertNotIn("HOUNSOU Afiavi", noms)
        ecartes = [l[1] for l in classeur["Écartés"].iter_rows(min_row=5, values_only=True)]
        self.assertIn("HOUNSOU Afiavi", ecartes)

    def test_le_recapitulatif_par_banque(self):
        lignes = list(self._classeur()["Par banque"].iter_rows(min_row=4, values_only=True))
        self.assertEqual(lignes[0][:4], ("Banque Alpha", "BJ901", 2, 350000.0))
        self.assertEqual(lignes[1][:4], ("Banque Bêta", "BJ902", 1, 150000.0))
        self.assertEqual(lignes[-1][2:4], (3, 500000.0))

    def test_le_bouton_telecharge_un_classeur(self):
        action = self.lot.action_exporter_virements_excel()
        self.assertEqual(action['type'], 'ir.actions.act_url')
        piece = self.env['ir.attachment'].browse(int(action['url'].split('/')[3].split('?')[0]))
        self.assertTrue(piece.name.endswith('.xlsx'))
        classeur = openpyxl.load_workbook(io.BytesIO(base64.b64decode(piece.datas)))
        self.assertIn("Virements", classeur.sheetnames)

    def test_l_ordre_pdf_et_l_export_disent_le_meme_montant(self):
        """Une seule répartition : l'ordre signé et le fichier ne divergent pas."""
        self.lot.with_context(source_bank_id=self.banque_a.id).action_generate_virement()
        self.assertEqual(sum(self.lot.virement_ordre_ids.mapped('amount')), 500000.0)
        self.assertEqual(len(self.lot.virement_ordre_ids), 2)

    def test_un_lot_sans_virement_le_dit(self):
        vide = self.env['hr.payslip.run'].create({
            'name': "Lot vide", 'date_start': '2026-11-01', 'date_end': '2026-11-30'})
        with self.assertRaises(UserError):
            vide.action_exporter_virements_excel()
