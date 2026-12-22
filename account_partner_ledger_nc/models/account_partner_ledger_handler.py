# -*- coding: utf-8 -*-
"""Grand Livre des Partenaires au format Sage SOPAI.

Branche le Grand Livre des Partenaires natif (Odoo Enterprise) pour que ses
boutons PDF et Excel sortent la présentation Sage, identique au Grand Livre
Général mais groupée PAR PARTENAIRE : on choisit un partenaire (filtre natif)
et on voit toutes ses opérations, avec ligne de REPORT, solde cumulé, cumuls
mensuels et TOTAL — une page par partenaire.
"""
import io
from collections import OrderedDict
from datetime import timedelta

from markupsafe import Markup

from odoo import fields, models
from odoo.orm.domains import Domain

_MOIS_FR = [
    '', 'Janvier', 'Février', 'Mars', 'Avril', 'Mai', 'Juin',
    'Juillet', 'Août', 'Septembre', 'Octobre', 'Novembre', 'Décembre',
]


class PartnerLedgerHandlerSage(models.AbstractModel):
    _inherit = 'account.partner.ledger.report.handler'

    # ==================================================================
    # Helpers
    # ==================================================================
    @staticmethod
    def _pl_fmt(v):
        if not v:
            return ''
        return '{:,.0f}'.format(v).replace(',', ' ')

    @staticmethod
    def _pl_fmtz(v):
        if v is None:
            return ''
        if not v:
            return '0'
        return '{:,.0f}'.format(v).replace(',', ' ')

    @staticmethod
    def _pl_mois(d):
        return "%s %d" % (_MOIS_FR[d.month], d.year)

    def _pl_cdv(self, line):
        dist = line.analytic_distribution or {}
        if not dist:
            return 'NV'
        ids = []
        for key in dist.keys():
            for part in str(key).split(','):
                part = part.strip()
                if part.isdigit():
                    ids.append(int(part))
        if not ids:
            return 'NV'
        accs = self.env['account.analytic.account'].browse(ids).exists()
        codes = [(a.code or a.name or '').strip() for a in accs]
        codes = [c for c in codes if c]
        return ', '.join(codes) if codes else 'NV'

    def _pl_contrepartie(self, line):
        """Contrepartie = nom du journal + n° d'écriture (comme le GL)."""
        move = line.move_id
        jname = (move.journal_id.name or move.journal_id.code or '').strip()
        enum = ''
        if 'fec_ecriture_num' in move._fields:
            enum = (move.fec_ecriture_num or '').strip()
        if jname and enum:
            return "%s N°: %s" % (jname, enum)
        return jname or enum or ''

    @staticmethod
    def _pl_piece(line):
        return line.move_id.name or ''

    # ==================================================================
    # Calcul du grand livre partenaires
    # ==================================================================
    def _sage_pl_data(self, options):
        report = self.env['account.report'].browse(options['report_id'])
        AML = self.env['account.move.line']
        date_from = fields.Date.from_string(options['date']['date_from'])
        date_to = fields.Date.from_string(options['date']['date_to'])
        report_date = date_from - timedelta(days=1)
        report_month_label = self._pl_mois(report_date)

        # Le domaine inclut déjà : comptes de tiers (receivable/payable),
        # filtre partenaire, journaux, société, brouillons.
        opening_domain = report._get_options_domain(
            options, 'to_beginning_of_period')
        period_domain = report._get_options_domain(options, 'strict_range')

        # Report par partenaire
        opening_by = {}
        for partner, deb, cred in AML._read_group(
                opening_domain, groupby=['partner_id'],
                aggregates=['debit:sum', 'credit:sum']):
            opening_by[partner.id if partner else False] = \
                (deb or 0.0) - (cred or 0.0)

        # Opérations de la période, triées
        period_lines = AML.search(
            period_domain, order='partner_id, date, move_id, id')
        lines_by = OrderedDict()
        for line in period_lines:
            lines_by.setdefault(line.partner_id.id or False, []).append(line)

        pids = set(opening_by) | set(lines_by)
        partner_map = {p.id: p.name for p in
                       self.env['res.partner'].browse(
                           [p for p in pids if p])}

        def pname(pid):
            return partner_map.get(pid) or '(Sans partenaire)'

        keys = sorted(pids, key=lambda pid: pname(pid).upper())

        partners_out = []
        for pid in keys:
            opening_net = opening_by.get(pid, 0.0)
            plines = lines_by.get(pid, [])
            if abs(opening_net) < 0.005 and not plines:
                continue

            running = 0.0
            months = OrderedDict()

            report_debit = opening_net if opening_net > 0 else 0.0
            report_credit = -opening_net if opening_net < 0 else 0.0
            running += report_debit - report_credit
            report_line = {
                'date': report_date.strftime('%d/%m/%Y'),
                'piece': '', 'libelle': "REPORT MOIS DE %s" % report_month_label,
                'contrepartie': 'ANTERIEUR',
                'debit': report_debit, 'credit': report_credit, 'solde': running,
                'cdv': 'NV',
                'debit_s': self._pl_fmt(report_debit),
                'credit_s': self._pl_fmt(report_credit),
                'solde_s': self._pl_fmt(running),
            }
            months[report_month_label] = {
                'label': report_month_label, 'lines': [report_line],
                'tot_debit': report_debit, 'tot_credit': report_credit,
                'is_report': True,
            }
            tot_debit = report_debit
            tot_credit = report_credit

            for line in plines:
                mlabel = self._pl_mois(line.date)
                if mlabel not in months:
                    months[mlabel] = {
                        'label': mlabel, 'lines': [],
                        'tot_debit': 0.0, 'tot_credit': 0.0, 'is_report': False,
                    }
                running += line.debit - line.credit
                months[mlabel]['lines'].append({
                    'date': line.date.strftime('%d/%m/%Y'),
                    'piece': self._pl_piece(line),
                    'libelle': line.name or '',
                    'contrepartie': self._pl_contrepartie(line),
                    'debit': line.debit, 'credit': line.credit, 'solde': running,
                    'cdv': self._pl_cdv(line),
                    'debit_s': self._pl_fmtz(line.debit),
                    'credit_s': self._pl_fmtz(line.credit),
                    'solde_s': self._pl_fmtz(running),
                })
                months[mlabel]['tot_debit'] += line.debit
                months[mlabel]['tot_credit'] += line.credit
                tot_debit += line.debit
                tot_credit += line.credit

            months_list = list(months.values())
            for m in months_list:
                net = m['tot_debit'] - m['tot_credit']
                m['tot_debit_s'] = self._pl_fmt(m['tot_debit'])
                m['tot_credit_s'] = self._pl_fmt(m['tot_credit'])
                m['solde_s'] = '' if m.get('is_report') else self._pl_fmt(net)

            partners_out.append({
                'header': pname(pid),
                'months': months_list,
                'tot_debit': tot_debit, 'tot_credit': tot_credit,
                'final_solde': running,
                'tot_debit_s': self._pl_fmt(tot_debit),
                'tot_credit_s': self._pl_fmt(tot_credit),
                'final_solde_s': self._pl_fmt(running),
            })

        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        from datetime import date as _date
        return {
            'company_name': ', '.join(
                self.env['res.company'].browse(
                    report.get_report_company_ids(options)).mapped('name')),
            'date_from_s': date_from.strftime('%d/%m/%Y'),
            'date_to_s': date_to.strftime('%d/%m/%Y'),
            'exercice_start_s': _date(date_from.year, 1, 1).strftime('%d/%m/%Y'),
            'exercice_end_s': _date(date_from.year, 12, 31).strftime('%d/%m/%Y'),
            'edited_date': now.strftime('%d/%m/%Y'),
            'edited_time': now.strftime('%H:%M:%S'),
            'partners': partners_out,
        }

    # ==================================================================
    # Export PDF (bouton natif) — portrait, comme le GL
    # ==================================================================
    def _get_pdf_export_html(self, options, lines=None, additional_context=None,
                             template=None, report=None):
        data = self._sage_pl_data(options)
        if additional_context:
            data = dict(data, **additional_context)
        return self.env['ir.qweb']._render(
            'account_partner_ledger_nc.report_pl_sage', data)

    def export_to_pdf(self, options):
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

        body = self._get_pdf_export_html(
            options, additional_context={'base_url': base_url})

        pdf_stream = io.BytesIO(action_report._run_wkhtmltopdf(
            [body],
            footer=footer.decode(),
            landscape=False,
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

    # ==================================================================
    # Export XLSX (bouton natif)
    # ==================================================================
    def _inject_report_into_xlsx_sheet(self, options, workbook):
        data = self._sage_pl_data(options)
        sheet = workbook.add_worksheet('Grand Livre Partenaires')

        f_title = workbook.add_format(
            {'bold': True, 'font_size': 13, 'font_color': '#1F4E78'})
        f_sub = workbook.add_format(
            {'italic': True, 'font_size': 9, 'font_color': '#595959'})
        f_part = workbook.add_format(
            {'bold': True, 'font_size': 10, 'font_color': '#1F4E78',
             'bg_color': '#DCE6F1', 'border': 1})
        f_head = workbook.add_format(
            {'bold': True, 'font_size': 9, 'font_color': '#FFFFFF',
             'bg_color': '#1F4E78', 'border': 1, 'align': 'center',
             'valign': 'vcenter', 'text_wrap': True})
        f_txt = workbook.add_format({'font_size': 9, 'border': 1})
        f_num = workbook.add_format(
            {'font_size': 9, 'border': 1, 'num_format': '#,##0;-#,##0;""',
             'align': 'right'})
        f_txt_b = workbook.add_format(
            {'font_size': 9, 'border': 1, 'bold': True, 'bg_color': '#F2F2F2'})
        f_num_b = workbook.add_format(
            {'font_size': 9, 'border': 1, 'bold': True, 'bg_color': '#F2F2F2',
             'num_format': '#,##0;-#,##0;""', 'align': 'right'})
        f_txt_t = workbook.add_format(
            {'font_size': 9, 'border': 1, 'bold': True, 'bg_color': '#D9E1F2'})
        f_num_t = workbook.add_format(
            {'font_size': 9, 'border': 1, 'bold': True, 'bg_color': '#D9E1F2',
             'num_format': '#,##0;-#,##0;""', 'align': 'right'})

        widths = [12, 16, 42, 16, 14, 14, 15, 8]
        for i, w in enumerate(widths):
            sheet.set_column(i, i, w)
        headers = ["Date opér.", "N° Pièce", "Libellé écriture", "Contrepartie",
                   "Débit", "Crédit", "Solde", "CDV"]

        r = 0
        sheet.write(r, 0, "GRAND LIVRE DES PARTENAIRES", f_title)
        r += 1
        sheet.write(r, 0, "%s — Période du %s au %s" % (
            data['company_name'], data['date_from_s'], data['date_to_s']), f_sub)
        r += 2

        def write_row(row, vals, ftxt, fnum):
            for i, v in enumerate(vals):
                fmt = fnum if i in (4, 5, 6) else ftxt
                sheet.write(row, i, v, fmt)

        for part in data['partners']:
            sheet.merge_range(r, 0, r, 7, "Partenaire : %s" % part['header'],
                              f_part)
            r += 1
            for i, h in enumerate(headers):
                sheet.write(r, i, h, f_head)
            r += 1
            for month in part['months']:
                for ln in month['lines']:
                    write_row(r, [ln['date'], ln['piece'], ln['libelle'],
                                  ln['contrepartie'], ln['debit'], ln['credit'],
                                  ln['solde'], ln['cdv']], f_txt, f_num)
                    r += 1
                net = month['tot_debit'] - month['tot_credit']
                write_row(r, ['', '', "Cumul du mois de : %s" % month['label'],
                              '', month['tot_debit'], month['tot_credit'],
                              ('' if month.get('is_report') else net), ''],
                          f_txt_b, f_num_b)
                r += 1
            write_row(r, ['', '', 'TOTAL', '', part['tot_debit'],
                          part['tot_credit'], part['final_solde'], ''],
                      f_txt_t, f_num_t)
            r += 2
