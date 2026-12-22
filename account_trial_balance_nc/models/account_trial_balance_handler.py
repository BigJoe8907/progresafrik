# -*- coding: utf-8 -*-
"""Balance Générale au format Sage SOPAI (SERICOMPTA-like).

Branche la Balance Générale native (Odoo Enterprise / account_reports) pour
que ses boutons PDF et Excel sortent la présentation Sage :

* 8 colonnes : N° Compte · Libellé · Débit/Crédit Ouverture ·
  Débit/Crédit Mvt Ann. · Solde Débiteur/Créditeur ;
* par compte détaillé, des sous-totaux à 3 chiffres puis à 2 chiffres ;
* une ligne « mouvement net » sous les sous-totaux dont le débit ET le
  crédit bougent ;
* un TOTAL GENERAL et la mention « Difference = … » ;
* en-tête (titre encadré, société, période, PAGE, édité) répété à chaque
  page, en paysage.

Les filtres du rapport (période, journaux, société, comptes, recherche)
sont respectés à l'écran comme à l'impression.
"""
import io
from datetime import date

from markupsafe import Markup

from odoo import fields, models
from odoo.orm.domains import Domain


class TrialBalanceHandlerSage(models.AbstractModel):
    _inherit = 'account.trial.balance.report.handler'

    # ==================================================================
    # Filtre « Comptes » (réutilise l'infrastructure du module GL)
    # ==================================================================
    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(report, options, previous_options)
        # Active le filtre « Comptes » (UI + restriction du domaine fournies
        # par le module account_general_ledger_nc).
        options['sage_account_ids'] = previous_options.get(
            'sage_account_ids', [])

    # ==================================================================
    # Helpers
    # ==================================================================
    @staticmethod
    def _bal_fmt(v):
        """Montant formaté : « 0 » si nul, vide si None."""
        if v is None:
            return ''
        return '{:,.0f}'.format(v).replace(',', ' ')

    @staticmethod
    def _bal_split_label(code, name):
        name = (name or '').strip()
        code = (code or '').strip()
        if code and name.upper().startswith(code.upper()):
            rest = name[len(code):].lstrip(' \t-:.–—')
            if rest:
                return rest
        return name

    @staticmethod
    def _bal_vals(net_open, mvt_d, mvt_c):
        net_final = net_open + mvt_d - mvt_c
        return {
            'ouv_d': net_open if net_open > 0 else 0.0,
            'ouv_c': -net_open if net_open < 0 else 0.0,
            'mvt_d': mvt_d, 'mvt_c': mvt_c,
            'sld_d': net_final if net_final > 0 else 0.0,
            'sld_c': -net_final if net_final < 0 else 0.0,
        }

    # ==================================================================
    # Calcul de la balance
    # ==================================================================
    def _sage_balance_data(self, options):
        report = self.env['account.report'].browse(options['report_id'])
        AML = self.env['account.move.line']
        date_from = fields.Date.from_string(options['date']['date_from'])
        date_to = fields.Date.from_string(options['date']['date_to'])

        opening_domain = report._get_options_domain(
            options, 'to_beginning_of_period')
        period_domain = report._get_options_domain(options, 'strict_range')

        # Réinitialisation des comptes de RÉSULTAT (classes 6/7) à l'ouverture
        # de l'exercice : leur report à nouveau doit être 0 en début
        # d'exercice. On reproduit le domaine natif d'Odoo : le report inclut
        # les écritures antérieures à la période UNIQUEMENT pour les comptes
        # de bilan (include_initial_balance = True) ; les comptes de résultat
        # ne cumulent que depuis le début de l'exercice courant.
        fy_start = self.env.company.compute_fiscalyear_dates(
            date_from)['date_from']
        opening_domain = opening_domain & Domain([
            '|',
            ('date', '>=', fy_start),
            ('account_id.include_initial_balance', '=', True),
        ])

        # Filtre par compte via la barre de recherche (non inclus dans
        # _get_options_domain).
        search = (options.get('filter_search_bar') or '').strip()
        if search:
            sd = Domain([('account_id', 'ilike', search)])
            opening_domain = opening_domain & sd
            period_domain = period_domain & sd

        open_by = {}
        for account, deb, cred in AML._read_group(
                opening_domain, groupby=['account_id'],
                aggregates=['debit:sum', 'credit:sum']):
            open_by[account.id] = (deb or 0.0) - (cred or 0.0)

        mvt_by = {}
        for account, deb, cred in AML._read_group(
                period_domain, groupby=['account_id'],
                aggregates=['debit:sum', 'credit:sum']):
            mvt_by[account.id] = (deb or 0.0, cred or 0.0)

        acc_ids = set(open_by) | set(mvt_by)
        accounts = self.env['account.account'].browse(
            list(acc_ids)).sorted(lambda a: a.code or '')

        def zeros():
            return {k: 0.0 for k in
                    ('ouv_d', 'ouv_c', 'mvt_d', 'mvt_c', 'sld_d', 'sld_c')}

        def add(acc, vals):
            for k in acc:
                acc[k] += vals[k]

        def detail_render(account, v):
            return {
                'cls': 'detail',
                'col_num': account.code or '',
                'col_lib': self._bal_split_label(account.code, account.name),
                'lib_align': 'left',
                **{k: v[k] for k in v},
            }

        def subtotal_render(prefix, acc, level):
            r = {
                'cls': 'sub%d' % level,
                'col_num': '',
                'col_lib': prefix,
                'lib_align': 'right',
                **{k: acc[k] for k in acc},
            }
            return r

        def netmvt_render(acc):
            # Ligne « mouvement net » sous un sous-total dont débit ET crédit
            # bougent : valeur = |mvt_d - mvt_c| sous la colonne Débit Mvt.
            net = abs(acc['mvt_d'] - acc['mvt_c'])
            if acc['mvt_d'] > 0.005 and acc['mvt_c'] > 0.005 and net > 0.005:
                return {
                    'cls': 'netmvt', 'col_num': '', 'col_lib': '',
                    'lib_align': 'left',
                    'ouv_d': None, 'ouv_c': None, 'mvt_d': net, 'mvt_c': None,
                    'sld_d': None, 'sld_c': None,
                }
            return None

        rows = []
        grand = zeros()
        acc2 = zeros()
        acc3 = zeros()
        prev2 = prev3 = None

        for account in accounts:
            code = account.code or ''
            p2, p3 = code[:2], code[:3]
            if prev3 is not None and p3 != prev3:
                rows.append(subtotal_render(prev3, acc3, 3))
                nm = netmvt_render(acc3)
                if nm:
                    rows.append(nm)
                acc3 = zeros()
            if prev2 is not None and p2 != prev2:
                rows.append(subtotal_render(prev2, acc2, 2))
                nm = netmvt_render(acc2)
                if nm:
                    rows.append(nm)
                acc2 = zeros()

            net_open = open_by.get(account.id, 0.0)
            md, mc = mvt_by.get(account.id, (0.0, 0.0))
            v = self._bal_vals(net_open, md, mc)
            rows.append(detail_render(account, v))
            add(acc3, v)
            add(acc2, v)
            add(grand, v)
            prev2, prev3 = p2, p3

        if prev3 is not None:
            rows.append(subtotal_render(prev3, acc3, 3))
            nm = netmvt_render(acc3)
            if nm:
                rows.append(nm)
        if prev2 is not None:
            rows.append(subtotal_render(prev2, acc2, 2))
            nm = netmvt_render(acc2)
            if nm:
                rows.append(nm)

        # Ligne TOTAL GENERAL
        rows.append({
            'cls': 'total', 'col_num': '', 'col_lib': 'TOTAL GENERAL',
            'lib_align': 'right', **{k: grand[k] for k in grand},
        })

        # Chaînes pré-formatées (pour le PDF)
        for r in rows:
            for k in ('ouv_d', 'ouv_c', 'mvt_d', 'mvt_c', 'sld_d', 'sld_c'):
                r[k + '_s'] = self._bal_fmt(r.get(k))

        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        difference = grand['sld_d'] - grand['sld_c']
        return {
            'company_name': ', '.join(
                self.env['res.company'].browse(
                    report.get_report_company_ids(options)).mapped('name')),
            'exercice_start_s': date(date_from.year, 1, 1).strftime('%d/%m/%Y'),
            'exercice_end_s': date(date_from.year, 12, 31).strftime('%d/%m/%Y'),
            'date_from_s': date_from.strftime('%d/%m/%Y'),
            'date_to_s': date_to.strftime('%d/%m/%Y'),
            'edited_date': now.strftime('%d/%m/%Y'),
            'edited_time': now.strftime('%H:%M:%S'),
            'difference_s': '{:,.2f}'.format(difference).replace(',', ' '),
            'rows': rows,
        }

    # ==================================================================
    # Export PDF (bouton natif) — paysage
    # ==================================================================
    def _get_pdf_export_html(self, options, lines=None, additional_context=None,
                             template=None, report=None):
        data = self._sage_balance_data(options)
        if additional_context:
            data = dict(data, **additional_context)
        return self.env['ir.qweb']._render(
            'account_trial_balance_nc.report_balance_sage', data)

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
            landscape=True,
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
        data = self._sage_balance_data(options)
        sheet = workbook.add_worksheet('Balance')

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
            'sub3': ('#EDEDED', True),
            'sub2': ('#CFCFCF', True),
            'netmvt': ('#FFFFFF', False),
            'total': ('#BDBDBD', True),
        }
        fmt_cache = {}

        def cell_formats(cls):
            if cls not in fmt_cache:
                bg, bold = styles[cls]
                txt = workbook.add_format(
                    {'font_size': 9, 'border': 1, 'bold': bold, 'bg_color': bg})
                num = workbook.add_format(
                    {'font_size': 9, 'border': 1, 'bold': bold, 'bg_color': bg,
                     'num_format': FMT, 'align': 'right'})
                fmt_cache[cls] = (txt, num)
            return fmt_cache[cls]

        widths = [13, 42, 15, 15, 15, 15, 15, 15]
        for i, w in enumerate(widths):
            sheet.set_column(i, i, w)

        sheet.write(0, 0, "BALANCE GENERALE", f_title)
        sheet.write(1, 0, "%s — Période du %s au %s" % (
            data['company_name'], data['date_from_s'], data['date_to_s']), f_sub)

        headers = ["N° COMPTE", "LIBELLE DE COMPTE", "DEBIT OUVERTURE",
                   "CREDIT OUVERTURE", "DEBIT MVT ANN.", "CREDIT MVT ANN.",
                   "SOLDE DEBITEUR", "SOLDE CREDITEUR"]
        r = 3
        for i, h in enumerate(headers):
            sheet.write(r, i, h, f_head)
        r += 1

        keys = ('ouv_d', 'ouv_c', 'mvt_d', 'mvt_c', 'sld_d', 'sld_c')
        for row in data['rows']:
            txt, num = cell_formats(row['cls'])
            sheet.write(r, 0, row['col_num'], txt)
            sheet.write(r, 1, row['col_lib'], txt)
            for i, k in enumerate(keys, start=2):
                v = row.get(k)
                if v is None:
                    sheet.write_blank(r, i, None, num)
                else:
                    sheet.write_number(r, i, v, num)
            r += 1

        sheet.write(r + 1, 1, "Difference = %s" % data['difference_s'],
                    workbook.add_format({'bold': True, 'font_size': 9}))
