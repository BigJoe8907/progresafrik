# -*- coding: utf-8 -*-
"""Tableau d'amortissement au format Netpro.

Branche le « Tableau d'amortissement » natif (module Immobilisations) pour que
ses boutons PDF/Excel sortent la MÊME présentation Netpro que les autres états
(Grand Livre, Balance) : titre encadré, en-tête société / période / édité
répété à chaque page, tableau propre.

On RÉUTILISE les lignes déjà calculées par le rapport natif (pour ne pas
réécrire la logique d'amortissement) et on les rend dans notre propre template
Netpro. Générique : s'applique à toute société utilisant le module.
"""
import io
from datetime import date as _date

from markupsafe import Markup

from odoo import fields, models

# Ordre des 13 colonnes natives du Depreciation Schedule
#  0 acquisition_date  1 first_depreciation  2 method  3 duration_rate
#  4 assets_date_from  5 assets_plus  6 assets_minus  7 assets_date_to
#  8 depre_date_from   9 depre_plus  10 depre_minus  11 depre_date_to
# 12 balance (valeur résiduelle / VNC)


class AssetsReportHandlerNetpro(models.AbstractModel):
    _inherit = 'account.asset.report.handler'

    # ------------------------------------------------------------------
    # En-tête Netpro
    # ------------------------------------------------------------------
    def _netpro_header_values(self, options):
        dopt = options.get('date', {})
        date_to = fields.Date.from_string(dopt.get('date_to')) \
            if dopt.get('date_to') else fields.Date.context_today(self)
        date_from = fields.Date.from_string(dopt.get('date_from')) \
            if dopt.get('date_from') else date_to
        year = (date_from or date_to).year
        company_names = ', '.join(
            c['name'] for c in options.get('companies', []) if c.get('name'))
        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        return {
            'netpro_company': company_names or self.env.company.name,
            'netpro_date_from_s': date_from.strftime('%d/%m/%Y'),
            'netpro_date_to_s': date_to.strftime('%d/%m/%Y'),
            'netpro_exercice_start_s': _date(year, 1, 1).strftime('%d/%m/%Y'),
            'netpro_exercice_end_s': _date(year, 12, 31).strftime('%d/%m/%Y'),
            'netpro_edited_date': now.strftime('%d/%m/%Y'),
            'netpro_edited_time': now.strftime('%H:%M:%S'),
        }

    @staticmethod
    def _netpro_amount(value):
        """Formate un montant avec séparateur de milliers (espace).
        « 0 » si nul, vide si None/non numérique."""
        if value is None or value == '':
            return ''
        try:
            return '{:,.0f}'.format(float(value)).replace(',', ' ')
        except (TypeError, ValueError):
            return str(value)

    def _netpro_asset_data(self, options, lines):
        data = self._netpro_header_values(options)
        rows = []
        for line in (lines or []):
            cols = line.get('columns', [])
            cells = []
            for i, c in enumerate(cols):
                if i >= 4:
                    # Colonnes de MONTANTS : on reformate depuis la valeur
                    # brute (no_format) pour garantir le séparateur de
                    # milliers, quelle que soit la config devise.
                    raw = c.get('no_format')
                    if raw is None or raw == '':
                        cells.append(c.get('name') or '')
                    else:
                        cells.append(self._netpro_amount(raw))
                else:
                    # Caractéristiques (date, mode, durée) : texte natif
                    cells.append(c.get('name') or '')
            while len(cells) < 13:
                cells.append('')
            # Ligne de regroupement / sous-total : pas de caractéristiques
            is_group = not any(cells[:4])
            rows.append({
                'name': line.get('name') or '',
                'level': int(line.get('level') or 0),
                'cells': cells[:13],
                'is_group': is_group,
            })
        data['rows'] = rows
        return data

    # ------------------------------------------------------------------
    # Export PDF (bouton natif) — paysage, style Netpro
    # ------------------------------------------------------------------
    def _get_pdf_export_html(self, options, lines=None, additional_context=None,
                             template=None, report=None):
        data = self._netpro_asset_data(options, lines)
        if additional_context:
            data = dict(data, **additional_context)
        return self.env['ir.qweb']._render(
            'account_asset_report_netpro.report_asset_netpro', data)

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

        # Lignes calculées par le rapport natif (sans les enfants repliés)
        lines = report._filter_out_folded_children(report._get_lines(options))
        body = self._get_pdf_export_html(
            options, lines, additional_context={'base_url': base_url})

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
