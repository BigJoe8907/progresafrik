# -*- coding: utf-8 -*-
"""Bilan (SYSCOHADA) et Compte de Résultat (SYSCOHADA) au format Sage SOPAI.

On se branche sur les deux rapports natifs (moteur account_reports) pour que
leurs boutons PDF et Excel sortent la présentation Sage, en conservant la
STRUCTURE RÉGLEMENTAIRE calculée par le moteur natif (rubriques, Note, colonnes
Brut / Amort.-Dépréc. / Net). On ne réimplémente pas la logique SYSCOHADA : on
lit les lignes via ``report._get_lines(options)`` et on les re-render.

La comparaison (période N-1) est prise en charge : pour les exercices autres
que le premier, on n'affiche que la colonne « Net » (présentation SYSCOHADA).
"""
import io
from datetime import date

from markupsafe import Markup

from odoo import fields, models


# Libellés FR des colonnes natives (par expression_label).
_COL_LABELS = {
    'note': 'Note',
    'gross': 'BRUT',
    'depr': 'AMORT./DÉPRÉC.',
    'balance': 'NET',
}


class FinancialSageMixin(models.AbstractModel):
    """Logique partagée entre le Bilan et le Compte de Résultat Sage."""
    _name = 'account.financial.sage.mixin'
    _description = "États financiers au format Sage (logique partagée)"

    # ------------------------------------------------------------------
    # Configuration surchargée par chaque rapport
    # ------------------------------------------------------------------
    def _fin_title(self):
        return "ÉTAT FINANCIER"

    def _fin_orientation(self):
        return "A4 landscape"

    def _fin_landscape(self):
        return True

    def _fin_sheet_name(self):
        return "État"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _fin_fmt(v):
        if v in (None, ''):
            return ''
        try:
            return '{:,.0f}'.format(v).replace(',', ' ')
        except (ValueError, TypeError):
            return str(v)

    # ------------------------------------------------------------------
    # Construction des données (rubriques + colonnes N / N-1)
    # ------------------------------------------------------------------
    def _fin_build_data(self, options):
        report = self.env['account.report'].browse(options['report_id'])
        lines = report._get_lines(options)
        cols = options['columns']
        col_groups = options.get('column_groups', {})

        # Groupes de colonnes (un par exercice comparé), dans l'ordre.
        groups = []
        for c in cols:
            key = c['column_group_key']
            if key not in groups:
                groups.append(key)

        def group_year(key):
            try:
                d = col_groups[key]['forced_options']['date']['date_to']
                return fields.Date.from_string(d).year
            except (KeyError, TypeError, ValueError):
                return ''

        # Colonnes à rendre : tout le 1er groupe, puis seulement « Net »
        # (balance) pour les exercices suivants (présentation SYSCOHADA).
        render = []
        for gi, key in enumerate(groups):
            for idx, c in enumerate(cols):
                if c['column_group_key'] != key:
                    continue
                expr = c.get('expression_label')
                if gi == 0 or expr == 'balance':
                    render.append({
                        'idx': idx, 'expr': expr, 'gi': gi,
                        'label': _COL_LABELS.get(expr, c.get('name') or ''),
                    })

        multi = len(groups) > 1
        period_cells = []
        if multi:
            for gi, key in enumerate(groups):
                span = sum(1 for r in render if r['gi'] == gi)
                period_cells.append({
                    'label': "Exercice %s" % group_year(key), 'colspan': span})

        col_headers = [r['label'] for r in render]
        ncols = 1 + len(render)

        rows = []
        for line in lines:
            lcols = line.get('columns', [])
            name = line.get('name') or ''
            level = line.get('level', 0) or 0
            lclass = line.get('class') or ''
            vals = []
            raw = []
            has_money = False
            for r in render:
                cell = lcols[r['idx']] if r['idx'] < len(lcols) else {}
                if r['expr'] == 'note':
                    s = cell.get('name') or ''
                    vals.append(s)
                    raw.append(('str', s))
                else:
                    no = cell.get('no_format')
                    if isinstance(no, (int, float)) and abs(no) > 0.0005:
                        has_money = True
                    if no in (None, ''):
                        vals.append(cell.get('name') or '')
                        raw.append(('str', cell.get('name') or ''))
                    else:
                        vals.append(self._fin_fmt(no))
                        raw.append(('num', no))
            up = name.strip().upper()
            if up.startswith('TOTAL') or 'total' in lclass:
                cls = 'tot'
            elif not has_money and (line.get('unfoldable') or level <= 1):
                cls = 'sec'
            else:
                cls = 'detail'
            rows.append({
                'cls': cls, 'indent': level * 10, 'label': name,
                'vals': vals, 'raw': raw})

        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        date_from = fields.Date.from_string(options['date']['date_from'])
        date_to = fields.Date.from_string(options['date']['date_to'])
        return {
            'title': self._fin_title(),
            'orientation': self._fin_orientation(),
            'first_col_header': 'RUBRIQUES',
            'multi': multi,
            'period_cells': period_cells,
            'col_headers': col_headers,
            'ncols': ncols,
            'rows': rows,
            'company_name': ', '.join(
                self.env['res.company'].browse(
                    report.get_report_company_ids(options)).mapped('name')),
            'date_from_s': date_from.strftime('%d/%m/%Y'),
            'date_to_s': date_to.strftime('%d/%m/%Y'),
            'exercice_start_s': date(date_from.year, 1, 1).strftime('%d/%m/%Y'),
            'exercice_end_s': date(date_from.year, 12, 31).strftime('%d/%m/%Y'),
            'edited_date': now.strftime('%d/%m/%Y'),
            'edited_time': now.strftime('%H:%M:%S'),
        }

    # ------------------------------------------------------------------
    # Rendu PDF
    # ------------------------------------------------------------------
    def _fin_html(self, options, additional_context=None):
        data = self._fin_build_data(options)
        if additional_context:
            data = dict(data, **additional_context)
        return self.env['ir.qweb']._render(
            'account_financial_statements_nc.report_financial_sage', data)

    def _fin_export_pdf(self, options):
        report = self.env['account.report'].browse(options['report_id'])
        base_url = report.get_base_url()
        rcontext = {'mode': 'print', 'base_url': base_url,
                    'company': self.env.company}
        action_report = self.env['ir.actions.report']
        footer = action_report._render_template(
            'account_reports.internal_layout', values=rcontext)
        footer = action_report._render_template(
            'web.minimal_layout',
            values=dict(rcontext, subst=True, body=Markup(footer.decode())))

        body = self._fin_html(options, {'base_url': base_url})

        pdf_stream = io.BytesIO(action_report._run_wkhtmltopdf(
            [body],
            footer=footer.decode(),
            landscape=self._fin_landscape(),
            specific_paperformat_args={
                'data-report-margin-top': 10,
                'data-report-header-spacing': 10,
                'data-report-margin-bottom': 15,
            },
        ))
        result = pdf_stream.getvalue()
        pdf_stream.close()
        return {
            'file_name': report.get_default_report_filename(options, 'pdf'),
            'file_content': result,
            'file_type': 'pdf',
        }

    # ------------------------------------------------------------------
    # Rendu XLSX
    # ------------------------------------------------------------------
    def _fin_inject_xlsx(self, options, workbook):
        data = self._fin_build_data(options)
        sheet = workbook.add_worksheet(self._fin_sheet_name())

        f_title = workbook.add_format(
            {'bold': True, 'font_size': 13, 'font_color': '#000000'})
        f_sub = workbook.add_format(
            {'italic': True, 'font_size': 9, 'font_color': '#595959'})
        f_head = workbook.add_format(
            {'bold': True, 'font_size': 9, 'border': 1, 'align': 'center',
             'valign': 'vcenter', 'text_wrap': True, 'bg_color': '#FFFFFF'})
        FMT = '#,##0'
        styles = {
            'detail': ('#FFFFFF', False),
            'sec': ('#EDEDED', True),
            'tot': ('#BDBDBD', True),
        }
        cache = {}

        def cell_formats(cls):
            if cls not in cache:
                bg, bold = styles.get(cls, ('#FFFFFF', False))
                txt = workbook.add_format(
                    {'font_size': 9, 'border': 1, 'bold': bold, 'bg_color': bg})
                num = workbook.add_format(
                    {'font_size': 9, 'border': 1, 'bold': bold, 'bg_color': bg,
                     'num_format': FMT, 'align': 'right'})
                cache[cls] = (txt, num)
            return cache[cls]

        sheet.set_column(0, 0, 50)
        for i in range(len(data['col_headers'])):
            sheet.set_column(1 + i, 1 + i, 16)

        sheet.write(0, 0, data['title'], f_title)
        sheet.write(1, 0, "%s — Période du %s au %s" % (
            data['company_name'], data['date_from_s'], data['date_to_s']), f_sub)

        r = 3
        if data['multi']:
            sheet.write(r, 0, '', f_head)
            c = 1
            for pc in data['period_cells']:
                if pc['colspan'] > 1:
                    sheet.merge_range(
                        r, c, r, c + pc['colspan'] - 1, pc['label'], f_head)
                else:
                    sheet.write(r, c, pc['label'], f_head)
                c += pc['colspan']
            r += 1
        sheet.write(r, 0, data['first_col_header'], f_head)
        for i, h in enumerate(data['col_headers']):
            sheet.write(r, 1 + i, h, f_head)
        r += 1

        for row in data['rows']:
            txt, num = cell_formats(row['cls'])
            sheet.write(r, 0, row['label'], txt)
            for i, (kind, v) in enumerate(row['raw']):
                if kind == 'num' and isinstance(v, (int, float)):
                    sheet.write_number(r, 1 + i, v, num)
                else:
                    sheet.write(r, 1 + i, v or '', txt)
            r += 1


class SyscohadaBSHandlerSage(models.AbstractModel):
    _inherit = ['l10n_syscohada.report.bs.custom.handler',
                'account.financial.sage.mixin']

    def _fin_title(self):
        return "BILAN (SYSCOHADA)"

    def _fin_orientation(self):
        return "A4 landscape"

    def _fin_landscape(self):
        return True

    def _fin_sheet_name(self):
        return "Bilan"

    def _get_pdf_export_html(self, options, lines=None, additional_context=None,
                             template=None, report=None):
        return self._fin_html(options, additional_context)

    def export_to_pdf(self, options):
        return self._fin_export_pdf(options)

    def _inject_report_into_xlsx_sheet(self, options, workbook):
        return self._fin_inject_xlsx(options, workbook)


class SyscohadaPLHandlerSage(models.AbstractModel):
    _inherit = ['l10n_syscohada.report.pl.custom.handler',
                'account.financial.sage.mixin']

    def _fin_title(self):
        return "COMPTE DE RÉSULTAT (SYSCOHADA)"

    def _fin_orientation(self):
        return "A4 portrait"

    def _fin_landscape(self):
        return False

    def _fin_sheet_name(self):
        return "Compte de résultat"

    def _get_pdf_export_html(self, options, lines=None, additional_context=None,
                             template=None, report=None):
        return self._fin_html(options, additional_context)

    def export_to_pdf(self, options):
        return self._fin_export_pdf(options)

    def _inject_report_into_xlsx_sheet(self, options, workbook):
        return self._fin_inject_xlsx(options, workbook)
