# -*- coding: utf-8 -*-
"""Échéanciers clients / fournisseurs au format Sage SOPAI.

Branche les rapports natifs « Aged Receivable » et « Aged Payable » pour que
leurs boutons PDF et Excel sortent une présentation Sage, avec en plus la
DATE D'ÉCHÉANCE (absente des colonnes natives) :

N° Pièce · Date facture · Échéance · Compte · Non échu · 1-30 j · 31-60 j ·
61-90 j · 91-120 j · > 120 j · Total — groupé par partenaire, avec
sous-totaux et total général.

IMPORTANT — héritage : la logique commune est définie sur le handler PARENT
``account.aged.partner.balance.report.handler`` (hérité par les handlers
receivable et payable), avec un ``_inherit`` en chaîne simple. La première
version utilisait ``_inherit = ['<handler natif>', '<mixin>']`` sans
``_name`` : Odoo créait alors un NOUVEAU modèle (nommé d'après la classe
Python) au lieu d'étendre le handler natif, et la surcharge n'était jamais
prise.
"""
import io
from datetime import date

from markupsafe import Markup

from odoo import _, fields, models


class AgedPartnerBalanceSage(models.AbstractModel):
    _inherit = 'account.aged.partner.balance.report.handler'

    # Libellés — surchargés par les handlers receivable / payable
    def _aged_title(self):
        return "ECHEANCIER"

    def _aged_account_type(self):
        return 'asset_receivable'

    def _aged_sheet_name(self):
        return "Echeancier"

    # ------------------------------------------------------------------
    # Colonne « Échéance » à l'écran : la colonne est déclarée en XML
    # (data/aged_report_columns.xml) ; ici on la repositionne juste après
    # « Date facture », quel que soit le sequence attribué en base.
    # ------------------------------------------------------------------
    def _custom_options_initializer(self, report, options, previous_options):
        super()._custom_options_initializer(
            report, options, previous_options=previous_options)
        columns = options['columns']
        due_cols = [c for c in columns
                    if c['expression_label'] == 'due_date']
        if due_cols:
            others = [c for c in columns
                      if c['expression_label'] != 'due_date']
            pos = next((i + 1 for i, c in enumerate(others)
                        if c['expression_label'] == 'invoice_date'), 0)
            options['columns'] = others[:pos] + due_cols + others[pos:]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @staticmethod
    def _aged_fmt(v):
        if not v:
            return ''
        return '{:,.0f}'.format(v).replace(',', ' ')

    def _aged_buckets(self, options):
        """Tranches d'antériorité (clé, libellé, borne basse, borne haute en
        jours de retard), alignées sur l'intervalle choisi dans l'UI
        (option native ``aging_interval``, 30 j par défaut)."""
        interval = options.get('aging_interval') or 30
        buckets = [('not_due', "Non échu", None, 0)]
        for i in range(4):
            low, high = interval * i + 1, interval * (i + 1)
            buckets.append(('b%d' % (i + 1), "%d - %d j" % (low, high),
                            low, high))
        buckets.append(('b5', "> %d j" % (interval * 4),
                        interval * 4 + 1, None))
        return buckets

    @staticmethod
    def _aged_bucket(buckets, due_date, ref_date):
        """Clé de la tranche d'antériorité d'une échéance par rapport à la
        date du rapport."""
        if not due_date:
            return 'not_due'
        days = (ref_date - due_date).days
        for key, _label, low, high in buckets:
            if low is None:
                if days <= (high or 0):
                    return key
            elif high is None:
                if days >= low:
                    return key
            elif low <= days <= high:
                return key
        return 'not_due'

    # ------------------------------------------------------------------
    # Données
    # ------------------------------------------------------------------
    def _aged_sage_data(self, options):
        report = self.env['account.report'].browse(options['report_id'])
        date_to = fields.Date.from_string(options['date']['date_to'])
        company_ids = report.get_report_company_ids(options)
        buckets = self._aged_buckets(options)
        bucket_keys = [b[0] for b in buckets]
        base_on_invoice = \
            options.get('aging_based_on') == 'base_on_invoice_date'

        domain = [
            ('account_id.account_type', '=', self._aged_account_type()),
            ('parent_state', '=', 'posted'),
            ('company_id', 'in', company_ids),
            ('date', '<=', date_to),
            ('amount_residual', '!=', 0.0),
        ]
        # Respecte le filtre « Partenaires » de la barre de filtres
        partner_ids = options.get('partner_ids')
        if partner_ids:
            domain.append(('partner_id', 'in', [int(p) for p in partner_ids]))
        partner_categories = options.get('partner_categories')
        if partner_categories:
            domain.append(('partner_id.category_id', 'in',
                           [int(c) for c in partner_categories]))

        lines = self.env['account.move.line'].search(
            domain, order='partner_id, date_maturity, id')

        partners = {}
        for line in lines:
            partner = line.partner_id
            key = partner.id or 0
            data = partners.setdefault(key, {
                'name': partner.display_name or _("(Sans partenaire)"),
                'lines': [],
                'totals': {k: 0.0 for k in bucket_keys},
                'total': 0.0,
            })
            amount = line.amount_residual
            if self._aged_account_type() == 'liability_payable':
                amount = -amount
            # Antériorité basée sur l'échéance (ou la date de facture si
            # l'option native « basé sur la date de facture » est active),
            # avec repli sur la date d'écriture comme le moteur natif.
            aging_ref = ((line.move_id.invoice_date if base_on_invoice
                          else line.date_maturity) or line.date)
            bucket = self._aged_bucket(buckets, aging_ref, date_to)
            row = {
                'piece': line.move_id.name or '',
                'date': line.date.strftime('%d/%m/%Y') if line.date else '',
                'due': line.date_maturity.strftime('%d/%m/%Y')
                       if line.date_maturity else '',
                'account': line.account_id.code or '',
                'label': line.name or '',
                'amounts': {k: (amount if k == bucket else 0.0)
                            for k in bucket_keys},
                'total': amount,
            }
            data['lines'].append(row)
            data['totals'][bucket] += amount
            data['total'] += amount

        grand = {k: 0.0 for k in bucket_keys}
        grand_total = 0.0
        out = []
        for data in sorted(partners.values(), key=lambda d: d['name'].upper()):
            for k in bucket_keys:
                grand[k] += data['totals'][k]
            grand_total += data['total']
            # chaînes pré-formatées
            for row in data['lines']:
                row['amounts_s'] = {k: self._aged_fmt(row['amounts'][k])
                                    for k in bucket_keys}
                row['total_s'] = self._aged_fmt(row['total'])
            data['totals_s'] = {k: self._aged_fmt(data['totals'][k])
                                for k in bucket_keys}
            data['total_s'] = self._aged_fmt(data['total'])
            out.append(data)

        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        return {
            'title': self._aged_title(),
            'buckets': [(k, lbl) for k, lbl, _lo, _hi in buckets],
            'bucket_keys': bucket_keys,
            'partners': out,
            'grand': grand,
            'grand_s': {k: self._aged_fmt(grand[k]) for k in bucket_keys},
            'grand_total': grand_total,
            'grand_total_s': self._aged_fmt(grand_total),
            'company_name': ', '.join(
                self.env['res.company'].browse(company_ids).mapped('name')),
            'date_to_s': date_to.strftime('%d/%m/%Y'),
            'exercice_start_s': date(date_to.year, 1, 1).strftime('%d/%m/%Y'),
            'exercice_end_s': date(date_to.year, 12, 31).strftime('%d/%m/%Y'),
            'edited_date': now.strftime('%d/%m/%Y'),
            'edited_time': now.strftime('%H:%M:%S'),
        }

    # ------------------------------------------------------------------
    # Export PDF (bouton natif — routé par dispatch_report_action)
    # ------------------------------------------------------------------
    def _aged_html(self, options, additional_context=None):
        data = self._aged_sage_data(options)
        if additional_context:
            data = dict(data, **additional_context)
        return self.env['ir.qweb']._render(
            'account_aged_partner_nc.report_aged_sage', data)

    def _get_pdf_export_html(self, options, lines=None, additional_context=None,
                             template=None, report=None):
        return self._aged_html(options, additional_context)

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
        body = self._aged_html(options, {'base_url': base_url})
        pdf_stream = io.BytesIO(action_report._run_wkhtmltopdf(
            [body], footer=footer.decode(), landscape=True,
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
    # Export XLSX (bouton natif)
    # ------------------------------------------------------------------
    def _inject_report_into_xlsx_sheet(self, options, workbook):
        data = self._aged_sage_data(options)
        bucket_keys = data['bucket_keys']
        sheet = workbook.add_worksheet(self._aged_sheet_name())

        f_title = workbook.add_format({'bold': True, 'font_size': 13})
        f_sub = workbook.add_format(
            {'italic': True, 'font_size': 9, 'font_color': '#595959'})
        f_head = workbook.add_format(
            {'bold': True, 'font_size': 9, 'border': 1, 'align': 'center',
             'valign': 'vcenter', 'text_wrap': True, 'bg_color': '#DDDDDD'})
        f_part = workbook.add_format(
            {'bold': True, 'font_size': 10, 'bg_color': '#EDEDED',
             'border': 1})
        FMT = '#,##0;-#,##0;""'
        f_txt = workbook.add_format({'font_size': 9, 'border': 1})
        f_num = workbook.add_format(
            {'font_size': 9, 'border': 1, 'num_format': FMT,
             'align': 'right'})
        f_txt_t = workbook.add_format(
            {'font_size': 9, 'border': 1, 'bold': True, 'bg_color': '#EDEDED'})
        f_num_t = workbook.add_format(
            {'font_size': 9, 'border': 1, 'bold': True, 'bg_color': '#EDEDED',
             'num_format': FMT, 'align': 'right'})
        f_txt_g = workbook.add_format(
            {'font_size': 9, 'border': 1, 'bold': True, 'bg_color': '#BDBDBD'})
        f_num_g = workbook.add_format(
            {'font_size': 9, 'border': 1, 'bold': True, 'bg_color': '#BDBDBD',
             'num_format': FMT, 'align': 'right'})

        widths = [16, 12, 12, 12, 30] + [14] * len(bucket_keys) + [15]
        for i, w in enumerate(widths):
            sheet.set_column(i, i, w)

        sheet.write(0, 0, data['title'], f_title)
        sheet.write(1, 0, "%s — Situation au %s" % (
            data['company_name'], data['date_to_s']), f_sub)

        headers = ["N° Pièce", "Date facture", "Échéance", "Compte",
                   "Libellé"] + [lbl for _k, lbl in data['buckets']] + ["Total"]
        r = 3
        for i, h in enumerate(headers):
            sheet.write(r, i, h, f_head)
        r += 1
        ncols = len(headers)

        for part in data['partners']:
            sheet.merge_range(r, 0, r, ncols - 1,
                              "Partenaire : %s" % part['name'], f_part)
            r += 1
            for row in part['lines']:
                sheet.write(r, 0, row['piece'], f_txt)
                sheet.write(r, 1, row['date'], f_txt)
                sheet.write(r, 2, row['due'], f_txt)
                sheet.write(r, 3, row['account'], f_txt)
                sheet.write(r, 4, row['label'], f_txt)
                for i, k in enumerate(bucket_keys):
                    sheet.write_number(r, 5 + i, row['amounts'][k], f_num)
                sheet.write_number(r, 5 + len(bucket_keys), row['total'],
                                   f_num)
                r += 1
            sheet.write(r, 0, '', f_txt_t)
            sheet.write(r, 1, '', f_txt_t)
            sheet.write(r, 2, '', f_txt_t)
            sheet.write(r, 3, '', f_txt_t)
            sheet.write(r, 4, "Total %s" % part['name'], f_txt_t)
            for i, k in enumerate(bucket_keys):
                sheet.write_number(r, 5 + i, part['totals'][k], f_num_t)
            sheet.write_number(r, 5 + len(bucket_keys), part['total'],
                               f_num_t)
            r += 2

        for i in range(5):
            sheet.write(r, i, "TOTAL GENERAL" if i == 4 else '', f_txt_g)
        for i, k in enumerate(bucket_keys):
            sheet.write_number(r, 5 + i, data['grand'][k], f_num_g)
        sheet.write_number(r, 5 + len(bucket_keys), data['grand_total'],
                           f_num_g)


class AgedReceivableSage(models.AbstractModel):
    _inherit = 'account.aged.receivable.report.handler'

    def _aged_title(self):
        return "ECHEANCIER CLIENTS"

    def _aged_account_type(self):
        return 'asset_receivable'

    def _aged_sheet_name(self):
        return "Echeancier clients"


class AgedPayableSage(models.AbstractModel):
    _inherit = 'account.aged.payable.report.handler'

    def _aged_title(self):
        return "ECHEANCIER FOURNISSEURS"

    def _aged_account_type(self):
        return 'liability_payable'

    def _aged_sheet_name(self):
        return "Echeancier fournisseurs"
