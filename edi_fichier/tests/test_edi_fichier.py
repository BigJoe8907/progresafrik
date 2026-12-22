# -*- coding: utf-8 -*-
import os
from datetime import date

from odoo.tests.common import TransactionCase
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import ValidationError, UserError
from odoo.tests import tagged

from odoo.addons.edi_fichier.models import edi_xlsm_filler as F
from odoo.addons.edi_fichier.models import edi_layouts as L
from odoo.addons.edi_fichier.models.edi_constants import (
    DECLARATION_TYPES, FILE_CODES, CNSS_DEFAULT_CONTRACT_NATURE,
)
from odoo.addons.edi_fichier.models.edi_declaration import (
    _MODULE_DIR, BUNDLED_TEMPLATES,
)


@tagged('post_install', '-at_install')
class TestEdiModels(TransactionCase):
    """Tests de la logique métier du module Fichier EDI."""

    def _decl(self, dtype, month='2', year=2025):
        return self.env['edi.declaration'].create({
            'declaration_type': dtype,
            'period_month': month,
            'period_year': year,
        })

    def test_periode_dates(self):
        decl = self._decl('tva')
        self.assertEqual(str(decl.date_from), '2025-02-01')
        self.assertEqual(str(decl.date_to), '2025-02-28')

    def test_sequence_reference(self):
        decl = self._decl('aib', '1')
        self.assertNotEqual(decl.name, 'Nouveau')
        self.assertTrue(decl.name)

    def test_collecte_sans_facture(self):
        decl = self._decl('tva', '6', 1990)
        with self.assertRaises(Exception):
            decl.action_collect_lines()

    def test_collecte_dgicnss_sans_paie(self):
        """Sans module pont, la collecte DGI-CNSS ne trouve rien et
        oriente vers la saisie manuelle."""
        decl = self._decl('dgicnss', '6', 1990)
        with self.assertRaises(UserError):
            decl.action_collect_lines()
        decl.action_manual_entry()
        self.assertEqual(decl.state, 'collected')

    def test_template_extension(self):
        with self.assertRaises(ValidationError):
            self.env['edi.template'].create({
                'name': 'Mauvais', 'declaration_type': 'aib',
                'template_file': b'AAAA', 'template_filename': 'modele.txt',
            })

    def test_modeles_embarques_presents(self):
        """Un classeur vierge est livré pour chacune des six annexes."""
        for dtype, _label in DECLARATION_TYPES:
            path = os.path.join(_MODULE_DIR, 'templates',
                                BUNDLED_TEMPLATES[dtype])
            self.assertTrue(os.path.exists(path), path)
            self.assertIn(FILE_CODES[dtype], BUNDLED_TEMPLATES[dtype])

    def test_tax_amount_par_type(self):
        Line = self.env['edi.declaration.line']
        cases = {
            'aib': ({'taux_aib': '0.03'}, 30.0),
            'tva': ({}, 180.0),
            'tvate': ({'taux_retenue': 1.0}, 180.0),
            'prnr': ({'taux_retenue': 0.10}, 100.0),
            'rirf': ({'taux_retenue': 0.12}, 120.0),
        }
        for dtype, (extra, expected) in cases.items():
            decl = self._decl(dtype)
            line = Line.create(dict(
                declaration_id=decl.id, base_amount=1000.0, **extra))
            self.assertAlmostEqual(line.tax_amount, expected, 2, dtype)
        # DGI-CNSS : l'ITS est saisi et conservé
        decl = self._decl('dgicnss')
        line = Line.create({'declaration_id': decl.id,
                            'base_amount': 500000, 'tax_amount': 12345})
        self.assertEqual(line.tax_amount, 12345)
        line.base_amount = 600000
        self.assertEqual(line.tax_amount, 12345)

    def test_validation_rirf(self):
        decl = self._decl('rirf')
        self.env['edi.declaration.line'].create({
            'declaration_id': decl.id,
            'ifu': '1234567890123', 'partner_name': 'Bailleur',
            'address': 'Cotonou', 'invoice_number': 'BAIL-1',
            'base_amount': 100000, 'taux_retenue': 0.15,
            'period_start': date(2025, 2, 1), 'period_end': date(2025, 2, 28),
        })
        decl.company_id.vat = '3202555085181'
        with self.assertRaises(UserError) as cm:
            decl._validate_before_generation()
        self.assertIn('0,10 ou 0,12', str(cm.exception))

    def test_validation_dgicnss_champs_obligatoires(self):
        decl = self._decl('dgicnss')
        decl.company_id.vat = '3202555085181'
        self.env['edi.declaration.line'].create({
            'declaration_id': decl.id,
            'partner_name': 'DOE', 'base_amount': 100000,
        })
        with self.assertRaises(UserError) as cm:
            decl._validate_before_generation()
        msg = str(cm.exception)
        self.assertIn('IFU', msg)
        self.assertIn('Prénoms', msg)
        self.assertIn('Nature du contrat', msg)

    def test_build_rows_par_type(self):
        """Chaque annexe écrit ses colonnes obligatoires et ne touche
        jamais aux colonnes calculées du classeur."""
        Line = self.env['edi.declaration.line']
        calc_cols = {
            'aib': {'I'}, 'tva': {'I', 'J', 'L'}, 'tvate': {'F', 'H'},
            'prnr': set(), 'rirf': {'J'},
            'dgicnss': {'T', 'V', 'W', 'X', 'Y', 'Z'},
        }
        expected = {
            'aib': {'B', 'C', 'D', 'E', 'F', 'G', 'H'},
            'tva': {'B', 'C', 'D', 'E', 'F', 'H', 'K'},
            'tvate': {'B', 'C', 'D', 'E', 'G'},
            'prnr': {'B', 'C', 'D', 'E', 'F', 'G', 'H'},
            'rirf': {'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I'},
            'dgicnss': {'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I', 'L', 'M',
                        'U', 'AA'},
        }
        for dtype in expected:
            decl = self._decl(dtype)
            Line.create({
                'declaration_id': decl.id,
                'ifu': '1234567890123', 'partner_name': 'TIERS',
                'first_name': 'Jean', 'invoice_number': 'F-1',
                'invoice_date': date(2025, 2, 10), 'base_amount': 1000,
                'edi_nature': 'AIB acquitté lors des achats de biens corporels',
                'taux_aib': '0.01', 'taux_retenue': 0.1,
                'country_name': 'France', 'address': 'Paris',
                'period_start': date(2025, 2, 1),
                'period_end': date(2025, 2, 28),
                'employer_number': '123', 'ssn': '456',
                'contract_nature': CNSS_DEFAULT_CONTRACT_NATURE,
                'risk_rate': 0.01, 'hire_date': date(2024, 1, 1),
                'days_assimilated': 28,
            })
            rows = decl._build_data_rows()
            self.assertEqual(len(rows), 1)
            cols = set(rows[0])
            self.assertEqual(cols, expected[dtype], dtype)
            self.assertFalse(cols & calc_cols[dtype], dtype)


@tagged('post_install', '-at_install')
class TestEdiLayouts(TransactionCase):
    """Tests du module de disposition (Python pur)."""

    def test_dates_en_texte(self):
        row = L.row_aib({'invoice_date': date(2025, 3, 5), 'taux_aib': '0.03',
                         'base_amount': 100})
        self.assertEqual(row['E'], ('str', '05/03/2025'))
        self.assertEqual(row['H'], ('num', 0.03))

    def test_dgicnss_colonnes_facultatives(self):
        row = L.row_dgicnss({'partner_name': 'DOE', 'base_amount': 100})
        for col in ('I', 'J', 'N', 'O', 'P', 'Q', 'R', 'S'):
            self.assertNotIn(col, row)
        self.assertEqual(row['AA'], ('num', 0))
        row = L.row_dgicnss({'benefits_in_kind': 50, 'leave_date': date(2025, 1, 31)})
        self.assertEqual(row['S'], ('num', 50))
        self.assertEqual(row['J'], ('str', '31/01/2025'))

    def test_type_inconnu(self):
        with self.assertRaises(ValueError):
            L.build_row('xxx', {})


@tagged('post_install', '-at_install')
class TestXlsmFiller(TransactionCase):
    """Tests du moteur de remplissage .xlsm (manipulation XML)."""

    def test_col_to_index(self):
        self.assertEqual(F.col_to_index('A'), 1)
        self.assertEqual(F.col_to_index('B'), 2)
        self.assertEqual(F.col_to_index('AA'), 27)

    def test_split_ref(self):
        self.assertEqual(F.split_ref('C9'), ('C', 9))
        self.assertEqual(F.split_ref('AB117'), ('AB', 117))

    def test_build_cell_num(self):
        cell = F._build_cell('G17', 'num', 1500.0)
        self.assertEqual(cell, '<c r="G17"><v>1500</v></c>')

    def test_build_cell_str_escape(self):
        cell = F._build_cell('C17', 'str', 'A & B')
        self.assertIn('A &amp; B', cell)
        self.assertIn('t="inlineStr"', cell)

    def test_set_cell_keeps_formula_and_orders(self):
        row = '<row r="17"><c r="I17"><f>G17*H17</f><v>0</v></c></row>'
        row = F._set_cell_in_row(row, 17, 'B', 'str', 'ABC')
        row = F._set_cell_in_row(row, 17, 'G', 'num', 100)
        # La formule de la colonne I est préservée
        self.assertIn('<f>G17*H17</f>', row)
        # Les colonnes sont ordonnées B, G, I
        self.assertLess(row.index('r="B17"'), row.index('r="G17"'))
        self.assertLess(row.index('r="G17"'), row.index('r="I17"'))

    def test_set_cell_two_letter_column(self):
        row = '<row r="17"><c r="Z17"><f>V17+W17</f></c></row>'
        row = F._set_cell_in_row(row, 17, 'AA', 'num', 0)
        self.assertLess(row.index('r="Z17"'), row.index('r="AA17"'))

    def test_modify_worksheet(self):
        xml = ('<worksheet><sheetData>'
               '<row r="9"><c r="B9" t="inlineStr"><is><t>IFU</t></is></c></row>'
               '<row r="17"><c r="I17"><f>G17*H17</f><v>0</v></c></row>'
               '</sheetData></worksheet>')
        out = F._modify_worksheet(
            xml,
            {'C9': ('str', '1234567890123')},
            [{'B': ('str', 'ACME'), 'G': ('num', 500)}],
            17)
        self.assertIn('r="C9"', out)
        self.assertIn('1234567890123', out)
        self.assertIn('r="B17"', out)
        self.assertIn('ACME', out)
        self.assertIn('<f>G17*H17</f>', out)

    def test_ensure_full_calc_existing(self):
        wb = '<workbook><calcPr calcId="191029"/></workbook>'
        out = F._ensure_full_calc(wb)
        self.assertIn('fullCalcOnLoad="1"', out)

    def test_ensure_full_calc_missing(self):
        wb = '<workbook><sheets/><definedNames/></workbook>'
        out = F._ensure_full_calc(wb)
        self.assertIn('<calcPr', out)
        self.assertIn('fullCalcOnLoad="1"', out)

    def test_fill_bundled_templates(self):
        """Chaque classeur embarqué se remplit sans erreur et conserve
        son projet VBA."""
        import io
        import zipfile
        for dtype, fname in BUNDLED_TEMPLATES.items():
            path = os.path.join(_MODULE_DIR, 'templates', fname)
            with open(path, 'rb') as fh:
                data = fh.read()
            out = F.fill_template(
                data, 'SAISIE',
                {'C9': ('str', '3202555085181'), 'C11': ('num', 2026),
                 'C13': ('str', 'Janvier')},
                [L.build_row(dtype, {'partner_name': 'TEST',
                                     'base_amount': 1000})])
            names = zipfile.ZipFile(io.BytesIO(out)).namelist()
            self.assertIn('xl/vbaProject.bin', names, dtype)


@tagged('post_install', '-at_install')
class TestAibWithholding(AccountTestInvoicingCommon):
    """Retenue AIB au paiement : prorata et suivi de l'AIB restant."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.aib_tax = cls.env['account.tax'].create({
            'name': 'AIB 3 % (test)',
            'amount': 3.0,
            'amount_type': 'percent',
            'type_tax_use': 'purchase',
            'edi_tax_category': 'aib_payment',
            'aib_payable_account_id':
                cls.company_data['default_account_tax_purchase'].id,
            'aib_receivable_account_id':
                cls.company_data['default_account_tax_sale'].id,
            'company_id': cls.company_data['company'].id,
        })

    def _bill(self, amount=1000.0):
        bill = self.init_invoice(
            'in_invoice', amounts=[amount], taxes=self.env['account.tax'],
            invoice_date=date(2026, 1, 5), post=False)
        bill.aib_payment_tax_id = self.aib_tax
        bill.action_post()
        return bill

    def test_montants_et_prorata(self):
        bill = self._bill(1000.0)
        self.assertTrue(bill.apply_aib_withholding)
        self.assertAlmostEqual(bill.aib_payment_amount, 30.0, 2)
        self.assertAlmostEqual(bill.aib_remaining_amount, 30.0, 2)
        self.assertFalse(bill.aib_payment_processed)
        # Paiement partiel de la moitié : moitié de l'AIB
        aib, base, paid = bill._aib_split(500.0, 1000.0)
        self.assertAlmostEqual(aib, 15.0, 2)
        self.assertAlmostEqual(base, 500.0, 2)
        self.assertAlmostEqual(paid, 500.0, 2)
        # Paiement intégral : tout l'AIB restant
        aib, base, paid = bill._aib_split(1000.0, 1000.0)
        self.assertAlmostEqual(aib, 30.0, 2)
        self.assertAlmostEqual(base, 1000.0, 2)

    def test_retenues_partielles_et_edi(self):
        bill = self._bill(1000.0)
        bill._aib_register_withholding(
            15.0, 500.0, date(2026, 1, 15), origin='manual',
            paid_amount=500.0)
        self.assertAlmostEqual(bill.aib_withheld_amount, 15.0, 2)
        self.assertAlmostEqual(bill.aib_remaining_amount, 15.0, 2)
        self.assertFalse(bill.aib_payment_processed)
        self.assertEqual(bill.aib_withholding_count, 1)
        # Le solde est réparti sur le résiduel restant
        aib, base, _paid = bill._aib_split(500.0, 500.0)
        self.assertAlmostEqual(aib, 15.0, 2)
        self.assertAlmostEqual(base, 500.0, 2)
        bill._aib_register_withholding(
            15.0, 500.0, date(2026, 2, 10), origin='manual',
            paid_amount=500.0)
        self.assertTrue(bill.aib_payment_processed)
        self.assertEqual(bill.aib_payment_date, date(2026, 2, 10))
        self.assertAlmostEqual(bill.aib_remaining_amount, 0.0, 2)

        # Chaque retenue est déclarée dans l'annexe AIB de son mois.
        Decl = self.env['edi.declaration']
        for month, expected in (('1', 15.0), ('2', 15.0)):
            decl = Decl.create({
                'declaration_type': 'aib', 'period_month': month,
                'period_year': 2026, 'company_id': bill.company_id.id,
            })
            decl.action_collect_lines()
            lines = decl.line_ids.filtered(lambda l: l.move_id == bill)
            self.assertEqual(len(lines), 1, month)
            self.assertAlmostEqual(lines.base_amount, 500.0, 2)
            self.assertAlmostEqual(lines.tax_amount, expected, 2)
            self.assertEqual(lines.taux_aib, '0.03')

    def test_compte_soumis_a_retenue(self):
        """Un compte coché rend la taxe retenue obligatoire et limite la
        base aux lignes de prestation."""
        service_account = self.company_data['default_account_expense'].copy({
            'code': 'EDI6220', 'name': 'Honoraires (test)',
            'edi_withholding_applicable': True,
        })
        goods_account = self.company_data['default_account_expense']
        bill = self.init_invoice(
            'in_invoice', amounts=[1000.0, 400.0],
            taxes=self.env['account.tax'], invoice_date=date(2026, 4, 5),
            post=False)
        lines = bill.invoice_line_ids.sorted('price_unit')
        lines[0].account_id = goods_account        # 400 : marchandise
        lines[1].account_id = service_account      # 1000 : prestation
        self.assertTrue(bill.aib_withholding_required)
        self.assertAlmostEqual(bill.aib_withholding_base, 1000.0, 2)
        # Validation refusée sans taxe retenue
        with self.assertRaises(UserError):
            bill.action_post()
        bill.aib_payment_tax_id = self.aib_tax
        bill.action_post()
        # 3 % de la seule prestation, pas du total (1400)
        self.assertAlmostEqual(bill.aib_payment_amount, 30.0, 2)
        aib, base, _paid = bill._aib_split(1400.0, 1400.0)
        self.assertAlmostEqual(aib, 30.0, 2)
        self.assertAlmostEqual(base, 1000.0, 2)
        # Sans compte coché : pas d'obligation, base = HT total
        bill2 = self.init_invoice(
            'in_invoice', amounts=[500.0], taxes=self.env['account.tax'],
            invoice_date=date(2026, 4, 6), post=False)
        self.assertFalse(bill2.aib_withholding_required)
        self.assertAlmostEqual(bill2.aib_withholding_base, 500.0, 2)
        bill2.action_post()

    def _register(self, bill, amount=None, mode=None):
        wiz = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=bill.ids,
        ).create({
            'journal_id': self.company_data['default_journal_bank'].id,
            'payment_date': date(2026, 5, 15),
        })
        if amount is not None:
            wiz.amount = amount
        if mode:
            wiz.aib_withholding_mode = mode
        return wiz

    def test_modes_de_retenue_au_paiement(self):
        """Paiement partiel de 500 sur 1000 : prorata = 15, totalité =
        30, aucune = 0 ; la totalité est bien prélevée et enregistrée."""
        bill = self._bill(1000.0)
        wiz = self._register(bill, amount=500.0)
        self.assertEqual(wiz.aib_withholding_mode, 'prorata')
        self.assertAlmostEqual(wiz.aib_total_amount, 15.0, 2)
        self.assertAlmostEqual(wiz.aib_remaining_after, 15.0, 2)
        wiz.aib_withholding_mode = 'total'
        self.assertAlmostEqual(wiz.aib_total_amount, 30.0, 2)
        self.assertAlmostEqual(wiz.aib_remaining_after, 0.0, 2)
        self.assertAlmostEqual(wiz.aib_net_amount, 470.0, 2)
        wiz.aib_withholding_mode = 'none'
        self.assertAlmostEqual(wiz.aib_total_amount, 0.0, 2)
        self.assertFalse(wiz.process_aib_withholding)

        # Retenue totale sur un paiement partiel
        wiz = self._register(bill, amount=500.0, mode='total')
        payments = wiz._create_payments()
        self.assertEqual(len(payments), 1)
        self.assertAlmostEqual(payments.amount, 470.0, 2)
        self.assertEqual(bill.aib_withholding_count, 1)
        self.assertAlmostEqual(bill.aib_withheld_amount, 30.0, 2)
        self.assertTrue(bill.aib_payment_processed)
        self.assertAlmostEqual(bill.amount_residual, 500.0, 2)
        self.assertEqual(bill.aib_withholding_ids.payment_id, payments)

    def test_retenue_subie_sur_vente(self):
        """Facture client 1000 avec AIB 3 % retenu par le client : on
        encaisse 970, la facture est soldée et 30 sont portés au compte
        de retenue subie."""
        inv = self.init_invoice(
            'out_invoice', amounts=[1000.0], taxes=self.env['account.tax'],
            invoice_date=date(2026, 6, 5), post=False)
        inv.aib_payment_tax_id = self.aib_tax
        inv.action_post()
        self.assertAlmostEqual(inv.aib_payment_amount, 30.0, 2)
        self.assertEqual(inv._aib_withholding_account(),
                         self.company_data['default_account_tax_sale'])
        wiz = self._register(inv)
        self.assertEqual(wiz.aib_withholding_mode, 'prorata')
        self.assertAlmostEqual(wiz.aib_total_amount, 30.0, 2)
        self.assertAlmostEqual(wiz.aib_net_amount, 970.0, 2)
        payments = wiz._create_payments()
        self.assertAlmostEqual(payments.amount, 970.0, 2)
        self.assertEqual(payments.payment_type, 'inbound')
        self.assertAlmostEqual(inv.amount_residual, 0.0, 2)
        self.assertTrue(inv.aib_payment_processed)
        w = inv.aib_withholding_ids
        self.assertEqual(w.direction, 'sale')
        self.assertAlmostEqual(w.amount, 30.0, 2)
        wo_line = payments.move_id.line_ids.filtered(
            lambda l: l.account_id == self.company_data['default_account_tax_sale'])
        self.assertAlmostEqual(wo_line.debit, 30.0, 2)
        # Hors annexe EDI : la retenue subie n'est pas déclarée
        decl = self.env['edi.declaration'].create({
            'declaration_type': 'aib', 'period_month': '5',
            'period_year': 2026, 'company_id': inv.company_id.id,
        })
        with self.assertRaises(UserError):
            decl.action_collect_lines()

    def test_plusieurs_retenues_sur_une_facture(self):
        """AIB 3 % + RIRF 12 % sur une même facture de 1000 : 150 au
        total, paiement de la moitié au prorata = 15 + 60 retenus, deux
        lignes de write-off (un compte par taxe), deux retenues
        enregistrées, chacune dans son annexe."""
        rirf_account = self.company_data['default_account_expense'].copy({
            'code': 'EDI4471', 'name': 'RIRF à reverser (test)',
            'account_type': 'liability_current', 'reconcile': False,
        })
        rirf_tax = self.env['account.tax'].create({
            'name': 'RIRF 12 % (multi)', 'amount': 12.0,
            'amount_type': 'percent', 'type_tax_use': 'purchase',
            'edi_tax_category': 'rirf',
            'aib_payable_account_id': rirf_account.id,
            'company_id': self.company_data['company'].id,
        })
        bill = self.init_invoice(
            'in_invoice', amounts=[1000.0], taxes=self.env['account.tax'],
            invoice_date=date(2026, 5, 5), post=False)
        bill.withholding_tax_ids = self.aib_tax | rirf_tax
        bill.action_post()
        self.assertAlmostEqual(bill.aib_payment_amount, 150.0, 2)
        self.assertAlmostEqual(bill.aib_remaining_amount, 150.0, 2)
        self.assertTrue(bill.aib_withholding_summary)

        wiz = self._register(bill, amount=500.0)
        self.assertAlmostEqual(wiz.aib_total_amount, 75.0, 2)
        self.assertAlmostEqual(wiz.aib_net_amount, 425.0, 2)
        payments = wiz._create_payments()
        self.assertAlmostEqual(payments.amount, 425.0, 2)
        wo_accounts = payments.move_id.line_ids.mapped('account_id')
        self.assertIn(rirf_account, wo_accounts)
        self.assertIn(self.aib_tax.aib_payable_account_id, wo_accounts)

        by_tax = {w.tax_id: w.amount for w in bill.aib_withholding_ids}
        self.assertAlmostEqual(by_tax[self.aib_tax], 15.0, 2)
        self.assertAlmostEqual(by_tax[rirf_tax], 60.0, 2)
        self.assertAlmostEqual(bill.aib_remaining_amount, 75.0, 2)
        self.assertFalse(bill.aib_payment_processed)
        self.assertAlmostEqual(bill.amount_residual, 500.0, 2)

        # Impossible de retirer une taxe déjà utilisée
        with self.assertRaises(UserError):
            bill.withholding_tax_ids = self.aib_tax

        # Chaque retenue dans son annexe, au mois du paiement
        for dtype, expected in (('aib', 15.0), ('rirf', 60.0)):
            decl = self.env['edi.declaration'].create({
                'declaration_type': dtype, 'period_month': '5',
                'period_year': 2026, 'company_id': bill.company_id.id,
            })
            decl.action_collect_lines()
            line = decl.line_ids.filtered(lambda l: l.move_id == bill)
            self.assertEqual(len(line), 1, dtype)
            self.assertAlmostEqual(line.base_amount, 500.0, 2)

        # Le solde en totalité : toutes les taxes sont soldées
        wiz = self._register(bill, mode='total')
        wiz._create_payments()
        self.assertTrue(bill.aib_payment_processed)
        self.assertAlmostEqual(bill.aib_remaining_amount, 0.0, 2)

    def _client_invoice_20(self, amount=1000000.0):
        tax20 = self.env['account.tax'].create({
            'name': 'Retenue 20 % (test net payé)', 'amount': 20.0,
            'amount_type': 'percent', 'type_tax_use': 'sale',
            'edi_tax_category': 'aib_payment',
            'aib_payable_account_id':
                self.company_data['default_account_tax_purchase'].id,
            'aib_receivable_account_id':
                self.company_data['default_account_tax_sale'].id,
            'company_id': self.company_data['company'].id,
        })
        inv = self.init_invoice(
            'out_invoice', amounts=[amount], taxes=self.env['account.tax'],
            invoice_date=date(2026, 9, 5), post=False)
        inv.withholding_tax_ids = tax20
        inv.action_post()
        return inv

    def test_net_paye_inferieur_retenue_totale(self):
        """Facture 1 000 000, retenue 200 000. Le client retient les
        200 000 mais ne verse que 600 000 au lieu de 800 000 : il reste
        devoir 200 000."""
        inv = self._client_invoice_20()
        wiz = self._register(inv, mode='total')
        self.assertAlmostEqual(wiz.aib_net_due, 800000.0, 2)
        self.assertAlmostEqual(wiz.aib_net_paid, 800000.0, 2)
        wiz.aib_net_paid = 600000.0
        payments = wiz._create_payments()
        self.assertAlmostEqual(payments.amount, 600000.0, 2)
        self.assertAlmostEqual(inv.aib_withheld_amount, 200000.0, 2)
        self.assertTrue(inv.aib_payment_processed)
        self.assertAlmostEqual(inv.amount_residual, 200000.0, 2)

    def test_net_paye_inferieur_retenue_prorata(self):
        """Même facture, mode prorata : 600 000 versés couvrent 750 000
        de facture (retenue 150 000) ; restent dus 250 000 dont 50 000
        de retenue encore à prélever."""
        inv = self._client_invoice_20()
        wiz = self._register(inv, mode='prorata')
        wiz.aib_net_paid = 600000.0
        wiz._onchange_aib_net_paid()
        self.assertAlmostEqual(wiz.amount, 750000.0, 2)
        self.assertAlmostEqual(wiz.aib_total_amount, 150000.0, 2)
        self.assertAlmostEqual(wiz.aib_balance_after, 250000.0, 2)
        payments = wiz._create_payments()
        self.assertAlmostEqual(payments.amount, 600000.0, 2)
        self.assertAlmostEqual(inv.aib_withheld_amount, 150000.0, 2)
        self.assertAlmostEqual(inv.aib_remaining_amount, 50000.0, 2)
        self.assertAlmostEqual(inv.amount_residual, 250000.0, 2)

    def test_retenue_superieure_au_paiement(self):
        bill = self._bill(1000.0)
        wiz = self._register(bill, amount=20.0, mode='total')
        self.assertTrue(wiz.aib_exceeds_payment)
        with self.assertRaises(UserError):
            wiz._create_payments()

    def test_annulation_retenue(self):
        bill = self._bill(1000.0)
        w = bill._aib_register_withholding(
            30.0, 1000.0, date(2026, 1, 15), origin='manual',
            paid_amount=1000.0)
        self.assertTrue(bill.aib_payment_processed)
        w.action_cancel()
        self.assertEqual(bill.aib_withholding_count, 0)
        self.assertFalse(bill.aib_payment_processed)
        self.assertAlmostEqual(bill.aib_remaining_amount, 30.0, 2)

    def test_retenue_rirf_au_paiement(self):
        """Une taxe RIRF choisie comme « Taxe retenue » alimente l'annexe
        RIRF du mois de la retenue."""
        rirf_tax = self.env['account.tax'].create({
            'name': 'RIRF 12 % (test)', 'amount': 12.0,
            'amount_type': 'percent', 'type_tax_use': 'purchase',
            'edi_tax_category': 'rirf',
            'aib_payable_account_id':
                self.company_data['default_account_tax_purchase'].id,
            'company_id': self.company_data['company'].id,
        })
        bill = self.init_invoice(
            'in_invoice', amounts=[1000.0], taxes=self.env['account.tax'],
            invoice_date=date(2026, 3, 5), post=False)
        bill.aib_payment_tax_id = rirf_tax
        bill.action_post()
        self.assertAlmostEqual(bill.aib_payment_amount, 120.0, 2)
        bill._aib_register_withholding(
            120.0, 1000.0, date(2026, 3, 20), origin='manual',
            paid_amount=1000.0)
        decl = self.env['edi.declaration'].create({
            'declaration_type': 'rirf', 'period_month': '3',
            'period_year': 2026, 'company_id': bill.company_id.id,
        })
        decl.action_collect_lines()
        line = decl.line_ids.filtered(lambda l: l.move_id == bill)
        self.assertEqual(len(line), 1)
        self.assertAlmostEqual(line.taux_retenue, 0.12, 4)
        self.assertAlmostEqual(line.base_amount, 1000.0, 2)
        self.assertEqual(line.period_start, date(2026, 3, 1))
        # Et rien dans l'annexe AIB du même mois
        decl_aib = self.env['edi.declaration'].create({
            'declaration_type': 'aib', 'period_month': '3',
            'period_year': 2026, 'company_id': bill.company_id.id,
        })
        with self.assertRaises(UserError):
            decl_aib.action_collect_lines()


@tagged('post_install', '-at_install')
class TestAvailableTypes(TransactionCase):
    """Les annexes proposées dépendent des catégories EDI des taxes."""

    def test_annexes_pilotees_par_les_taxes(self):
        company = self.env.company
        Tax = self.env['account.tax']
        # On neutralise les catégories existantes de la société de test
        Tax.with_context(active_test=False).search([
            ('company_id', '=', company.id),
            ('edi_tax_category', '!=', 'none'),
        ]).write({'edi_tax_category': 'none'})
        Decl = self.env['edi.declaration']
        # Rien de paramétré : tout est proposé
        keys = [k for k, _l in Decl._available_declaration_types(company)]
        self.assertIn('rirf', keys)
        # Une taxe TVA catégorisée : seule la TVA (et la DGI-CNSS si le
        # module de paie est installé) est proposée
        Tax.create({
            'name': 'TVA 18 % (test)', 'amount': 18.0,
            'amount_type': 'percent', 'type_tax_use': 'purchase',
            'edi_tax_category': 'tva', 'company_id': company.id,
        })
        keys = [k for k, _l in Decl._available_declaration_types(company)]
        self.assertIn('tva', keys)
        self.assertNotIn('rirf', keys)
        self.assertNotIn('aib', keys)
        wiz = self.env['edi.export.wizard']
        self.assertEqual(wiz._default_declaration_type(), 'tva')
