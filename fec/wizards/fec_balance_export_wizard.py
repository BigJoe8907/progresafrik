# -*- coding: utf-8 -*-
"""Wizard d'export de la balance comptable au format Sage SOPAI.

Génère un fichier Excel (.xlsx) reprenant pour chaque compte :
- Soldes d'ouverture (Débit / Crédit)
- Mouvements de la période (Débit / Crédit)
- Soldes finaux (Débit / Crédit)

Convention française/SYSCOHADA : un seul des deux côtés est rempli par
compte (le net soldé), comme dans une balance Sage classique. Cela permet
de comparer directement avec la balance issue de l'ancien système.
"""
import base64
import io
import logging
from collections import defaultdict
from datetime import date

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class FecBalanceExportWizard(models.TransientModel):
    _name = 'fec.balance.export.wizard'
    _description = "Export de la balance comptable au format Sage"

    # ------------------------------------------------------------------
    # Paramètres
    # ------------------------------------------------------------------
    company_id = fields.Many2one(
        comodel_name='res.company',
        string="Société",
        required=True,
        default=lambda self: self.env.company,
    )
    date_from = fields.Date(
        string="Date de début",
        required=True,
        default=lambda self: date(date.today().year, 1, 1),
        help="Tout ce qui est antérieur sera repris en SOLDES D'OUVERTURE. "
             "Tout ce qui se trouve dans la plage [date_from, date_to] "
             "sera compté en MOUVEMENTS.",
    )
    date_to = fields.Date(
        string="Date de fin",
        required=True,
        default=lambda self: date(date.today().year, 12, 31),
    )
    journal_ids = fields.Many2many(
        comodel_name='account.journal',
        string="Journaux",
        help="Laisser vide pour inclure tous les journaux.",
    )
    include_draft = fields.Boolean(
        string="Inclure les écritures non validées",
        default=False,
        help="Par défaut, seules les écritures comptabilisées (posted) "
             "sont prises en compte.",
    )
    only_with_movement = fields.Boolean(
        string="Comptes mouvementés uniquement",
        default=True,
        help="Si coché, exclut les comptes dont les soldes d'ouverture, "
             "mouvements et soldes finaux sont tous nuls.",
    )

    file_data = fields.Binary(string="Fichier généré", readonly=True,
                              attachment=False)
    file_name = fields.Char(string="Nom du fichier", readonly=True)
    state = fields.Selection(
        selection=[('draft', "Brouillon"), ('done', "Généré")],
        default='draft',
        readonly=True,
    )

    # ------------------------------------------------------------------
    # Action principale
    # ------------------------------------------------------------------
    def action_export(self):
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_("La date de début doit précéder la date de fin."))

        balance = self._compute_balance()
        if not balance['comptes']:
            raise UserError(_(
                "Aucune écriture trouvée pour les critères donnés."
            ))

        xlsx_bytes = self._build_xlsx(balance)

        company = self.company_id
        siren = (company.vat or company.company_registry or 'COMPANY').replace(' ', '')
        filename = "Balance_%s_%s_%s.xlsx" % (
            siren,
            self.date_from.strftime('%Y%m%d'),
            self.date_to.strftime('%Y%m%d'),
        )
        self.write({
            'file_data': base64.b64encode(xlsx_bytes),
            'file_name': filename,
            'state': 'done',
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    # ------------------------------------------------------------------
    # Calcul de la balance
    # ------------------------------------------------------------------
    def _compute_balance(self):
        """Calcule la balance par compte sur la période choisie.

        Renvoie un dict :
            { 'comptes': [{code, lib, ouv_d, ouv_c, mvt_d, mvt_c,
                           sld_d, sld_c}, ...],
              'total_ouv_d', 'total_ouv_c',
              'total_mvt_d', 'total_mvt_c',
              'total_sld_d', 'total_sld_c' }
        """
        AccountMoveLine = self.env['account.move.line']

        states = ['posted']
        if self.include_draft:
            states.append('draft')

        base_domain = [
            ('company_id', '=', self.company_id.id),
            ('parent_state', 'in', states),
        ]
        if self.journal_ids:
            base_domain.append(('journal_id', 'in', self.journal_ids.ids))

        # 1) Soldes d'ouverture : tout ce qui est antérieur à date_from
        domain_ouv = base_domain + [('date', '<', self.date_from)]
        # 2) Mouvements : entre date_from et date_to inclus
        domain_mvt = base_domain + [
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
        ]

        # Lecture brute par compte
        comptes = defaultdict(lambda: {
            'lib': '',
            'ouv_debit_brut': 0.0, 'ouv_credit_brut': 0.0,
            'mvt_debit': 0.0, 'mvt_credit': 0.0,
        })

        # Soldes d'ouverture
        for ml in AccountMoveLine.search(domain_ouv):
            code = ml.account_id.code or ''
            if not code:
                continue
            if not comptes[code]['lib']:
                comptes[code]['lib'] = self._split_label(code, ml.account_id.name)
            comptes[code]['ouv_debit_brut'] += ml.debit
            comptes[code]['ouv_credit_brut'] += ml.credit

        # Mouvements
        for ml in AccountMoveLine.search(domain_mvt):
            code = ml.account_id.code or ''
            if not code:
                continue
            if not comptes[code]['lib']:
                comptes[code]['lib'] = self._split_label(code, ml.account_id.name)
            comptes[code]['mvt_debit'] += ml.debit
            comptes[code]['mvt_credit'] += ml.credit

        # Convention Sage : nets par compte
        rows = []
        total_ouv_d = total_ouv_c = 0.0
        total_mvt_d = total_mvt_c = 0.0
        total_sld_d = total_sld_c = 0.0

        for code in sorted(comptes.keys()):
            b = comptes[code]
            net_ouv = b['ouv_debit_brut'] - b['ouv_credit_brut']
            ouv_d = net_ouv if net_ouv > 0 else 0.0
            ouv_c = -net_ouv if net_ouv < 0 else 0.0

            mvt_d = b['mvt_debit']
            mvt_c = b['mvt_credit']

            net_sld = (b['ouv_debit_brut'] + mvt_d) - (b['ouv_credit_brut'] + mvt_c)
            sld_d = net_sld if net_sld > 0 else 0.0
            sld_c = -net_sld if net_sld < 0 else 0.0

            # Filtrage des comptes à zéro
            if self.only_with_movement:
                if (abs(ouv_d) < 0.01 and abs(ouv_c) < 0.01
                        and abs(mvt_d) < 0.01 and abs(mvt_c) < 0.01
                        and abs(sld_d) < 0.01 and abs(sld_c) < 0.01):
                    continue

            rows.append({
                'code': code, 'lib': b['lib'],
                'ouv_d': ouv_d, 'ouv_c': ouv_c,
                'mvt_d': mvt_d, 'mvt_c': mvt_c,
                'sld_d': sld_d, 'sld_c': sld_c,
            })
            total_ouv_d += ouv_d; total_ouv_c += ouv_c
            total_mvt_d += mvt_d; total_mvt_c += mvt_c
            total_sld_d += sld_d; total_sld_c += sld_c

        return {
            'comptes': rows,
            'total_ouv_d': total_ouv_d, 'total_ouv_c': total_ouv_c,
            'total_mvt_d': total_mvt_d, 'total_mvt_c': total_mvt_c,
            'total_sld_d': total_sld_d, 'total_sld_c': total_sld_c,
        }

    # ------------------------------------------------------------------
    # Séparation référence / libellé
    # ------------------------------------------------------------------
    @staticmethod
    def _split_label(code, name):
        """Sépare la RÉFÉRENCE (code) du LIBELLÉ pur.

        Dans la base SOPAI, le nom du compte Odoo contient souvent le code
        en préfixe (ex. « 411100 CLIENTS DIVERS »), parce que les libellés
        Sage ont été importés ainsi. Affiché tel quel, le libellé semble
        « fusionné » avec la référence.

        Cette méthode retire le code en début de nom (ainsi que les
        séparateurs éventuels : espace, tiret, deux-points, point) pour ne
        garder que le libellé. Si le nom ne commence pas par le code, il est
        renvoyé inchangé.
        """
        name = (name or '').strip()
        code = (code or '').strip()
        if code and name.upper().startswith(code.upper()):
            rest = name[len(code):].lstrip(' \t-:.–—')
            if rest:
                return rest
        return name

    @staticmethod
    def _fmt(v):
        """Format monétaire pour le PDF (espace comme séparateur de
        milliers, pas de décimale pour le F CFA, tiret si nul)."""
        if not v:
            return '-'
        return '{:,.0f}'.format(v).replace(',', ' ')

    # ------------------------------------------------------------------
    # Génération PDF
    # ------------------------------------------------------------------
    def action_print_pdf(self):
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_("La date de début doit précéder la date de fin."))
        balance = self._compute_balance()
        if not balance['comptes']:
            raise UserError(_("Aucune écriture trouvée pour les critères donnés."))
        return self.env.ref(
            'fec.action_report_fec_balance').report_action(self)

    # ------------------------------------------------------------------
    # Génération du fichier xlsx
    # ------------------------------------------------------------------
    def _build_xlsx(self, balance):
        """Génère un xlsx 2 feuilles : Synthèse + Balance détaillée."""
        try:
            from openpyxl import Workbook
            from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        except ImportError:
            raise UserError(_(
                "La bibliothèque openpyxl est requise pour générer la "
                "balance Excel. Installez-la avec : pip install openpyxl"
            ))

        wb = Workbook()

        # Styles communs
        HEADER_FILL = PatternFill('solid', start_color='1F4E78')
        HEADER_FONT = Font(name='Arial', size=10, bold=True, color='FFFFFF')
        TITLE_FONT = Font(name='Arial', size=14, bold=True, color='1F4E78')
        TOTAL_FILL = PatternFill('solid', start_color='D9E1F2')
        ARIAL10 = Font(name='Arial', size=10)
        ARIAL10_BOLD = Font(name='Arial', size=10, bold=True)
        BORDER = Border(
            left=Side(style='thin', color='B4B4B4'),
            right=Side(style='thin', color='B4B4B4'),
            top=Side(style='thin', color='B4B4B4'),
            bottom=Side(style='thin', color='B4B4B4'),
        )
        CURRENCY_FMT = '#,##0;(#,##0);"-"'

        # =============================================================
        # Feuille 1 : Synthèse
        # =============================================================
        ws = wb.active
        ws.title = "Synthèse"

        ws['A1'] = "BALANCE COMPTABLE - %s" % (self.company_id.name or '')
        ws['A1'].font = TITLE_FONT
        ws.merge_cells('A1:E1')

        ws['A2'] = "Période du %s au %s" % (
            self.date_from.strftime('%d/%m/%Y'),
            self.date_to.strftime('%d/%m/%Y'),
        )
        ws['A2'].font = Font(name='Arial', size=10, italic=True, color='595959')
        ws.merge_cells('A2:E2')

        # Filtres appliqués
        ws['A4'] = "FILTRES APPLIQUÉS"
        ws['A4'].font = HEADER_FONT
        ws['A4'].fill = HEADER_FILL
        ws.merge_cells('A4:C4')

        filtres = [
            ("Société", self.company_id.name),
            ("Journaux",
             ', '.join(self.journal_ids.mapped('code'))
             if self.journal_ids else "Tous"),
            ("Inclure brouillons", "Oui" if self.include_draft else "Non (posted only)"),
            ("Comptes mouvementés uniquement",
             "Oui" if self.only_with_movement else "Non"),
        ]
        for i, (label, val) in enumerate(filtres, start=5):
            ws.cell(row=i, column=1, value=label).font = ARIAL10_BOLD
            c = ws.cell(row=i, column=2, value=val)
            c.font = ARIAL10
            ws.merge_cells(start_row=i, end_row=i, start_column=2, end_column=3)

        # Totaux
        ws['A11'] = "TOTAUX"
        ws['A11'].font = HEADER_FONT
        ws['A11'].fill = HEADER_FILL
        ws.merge_cells('A11:E11')

        ws.cell(row=12, column=1, value="").fill = TOTAL_FILL
        c = ws.cell(row=12, column=2, value="Total Débit")
        c.font = ARIAL10_BOLD
        c.fill = TOTAL_FILL
        c.alignment = Alignment(horizontal='center')
        c.border = BORDER
        c = ws.cell(row=12, column=3, value="Total Crédit")
        c.font = ARIAL10_BOLD
        c.fill = TOTAL_FILL
        c.alignment = Alignment(horizontal='center')
        c.border = BORDER
        c = ws.cell(row=12, column=4, value="Écart")
        c.font = ARIAL10_BOLD
        c.fill = TOTAL_FILL
        c.alignment = Alignment(horizontal='center')
        c.border = BORDER

        rows_synth = [
            ("Soldes d'ouverture", balance['total_ouv_d'], balance['total_ouv_c']),
            ("Mouvements de la période", balance['total_mvt_d'], balance['total_mvt_c']),
            ("Soldes finaux", balance['total_sld_d'], balance['total_sld_c']),
        ]
        for i, (label, td, tc) in enumerate(rows_synth):
            r = 13 + i
            ws.cell(row=r, column=1, value=label).font = ARIAL10_BOLD
            ws.cell(row=r, column=2, value=td)
            ws.cell(row=r, column=3, value=tc)
            ws.cell(row=r, column=4, value=f'=B{r}-C{r}')
            for j in range(1, 5):
                cell = ws.cell(row=r, column=j)
                cell.border = BORDER
                if j >= 2:
                    cell.number_format = CURRENCY_FMT
                    cell.alignment = Alignment(horizontal='right')
                    cell.font = ARIAL10

        # Note
        ws['A17'] = ("Convention : un seul des deux côtés rempli par compte "
                     "(le net soldé), comme dans une balance Sage.")
        ws['A17'].font = Font(name='Arial', size=9, italic=True, color='595959')
        ws.merge_cells('A17:E17')

        ws['A18'] = ("Nombre de comptes : %d" % len(balance['comptes']))
        ws['A18'].font = ARIAL10_BOLD

        # Largeurs
        ws.column_dimensions['A'].width = 35
        for col in ('B', 'C', 'D', 'E'):
            ws.column_dimensions[col].width = 22

        # =============================================================
        # Feuille 2 : Balance détaillée
        # =============================================================
        ws2 = wb.create_sheet("Balance")
        ws2['A1'] = "BALANCE COMPTABLE DÉTAILLÉE"
        ws2['A1'].font = TITLE_FONT
        ws2.merge_cells('A1:H1')

        # En-têtes
        headers = [
            ("A", "Compte", 14),
            ("B", "Libellé", 50),
            ("C", "Ouv. Débit", 16),
            ("D", "Ouv. Crédit", 16),
            ("E", "Mvt Débit", 16),
            ("F", "Mvt Crédit", 16),
            ("G", "Sld Final D", 16),
            ("H", "Sld Final C", 16),
        ]
        for col, label, width in headers:
            cell = ws2[f'{col}3']
            cell.value = label
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            cell.border = BORDER
            ws2.column_dimensions[col].width = width
        ws2.row_dimensions[3].height = 26

        # Données
        start_row = 4
        for i, b in enumerate(balance['comptes']):
            r = start_row + i
            ws2.cell(row=r, column=1, value=b['code'])
            ws2.cell(row=r, column=2, value=b['lib'])
            ws2.cell(row=r, column=3, value=b['ouv_d'])
            ws2.cell(row=r, column=4, value=b['ouv_c'])
            ws2.cell(row=r, column=5, value=b['mvt_d'])
            ws2.cell(row=r, column=6, value=b['mvt_c'])
            ws2.cell(row=r, column=7, value=b['sld_d'])
            ws2.cell(row=r, column=8, value=b['sld_c'])
            for col in range(1, 9):
                cell = ws2.cell(row=r, column=col)
                cell.font = ARIAL10
                cell.border = BORDER
                if col >= 3:
                    cell.number_format = CURRENCY_FMT
                    cell.alignment = Alignment(horizontal='right')
            # Alternance de couleur
            if i % 2 == 1:
                for col in range(1, 9):
                    ws2.cell(row=r, column=col).fill = PatternFill(
                        'solid', start_color='F8F8F8')

        # Ligne TOTAL
        total_r = start_row + len(balance['comptes'])
        last = total_r - 1
        ws2.cell(row=total_r, column=1, value="TOTAL")
        for col, letter in [(3, 'C'), (4, 'D'), (5, 'E'), (6, 'F'),
                            (7, 'G'), (8, 'H')]:
            ws2.cell(row=total_r, column=col,
                     value=f'=SUM({letter}{start_row}:{letter}{last})')
        for col in range(1, 9):
            cell = ws2.cell(row=total_r, column=col)
            cell.font = ARIAL10_BOLD
            cell.fill = TOTAL_FILL
            cell.border = BORDER
            if col >= 3:
                cell.number_format = CURRENCY_FMT
                cell.alignment = Alignment(horizontal='right')

        # Figer + filtres
        ws2.freeze_panes = 'C4'
        ws2.auto_filter.ref = f'A3:H{last}'

        # Sérialisation
        buf = io.BytesIO()
        wb.save(buf)
        return buf.getvalue()
