# -*- coding: utf-8 -*-
"""Surcharge du Grand Livre Général natif (Odoo Enterprise / account_reports).

En définissant ``_get_pdf_export_html`` et ``_inject_report_into_xlsx_sheet``
sur le handler du Grand Livre, les boutons **PDF** et **XLSX** natifs du
rapport sortent directement le format « Grand Livre Général avec report »
type Sage SOPAI :

- ligne de REPORT (solde antérieur, contrepartie « ANTERIEUR »),
- écritures de la période avec solde cumulé,
- sous-totaux « Cumul du mois de … »,
- TOTAL par compte (report inclus),
- Contrepartie = code journal + n° d'écriture,
- CDV = code analytique (ou « NV » si non ventilé).

Le calcul réutilise les domaines du rapport (``_get_options_domain``) afin de
respecter exactement les filtres choisis dans l'UI (période, journaux,
société, écritures brouillon/comptabilisées, etc.).
"""
import io
from collections import OrderedDict
from datetime import timedelta

from markupsafe import Markup

from odoo import fields, models
from odoo.orm.domains import Domain

# Nombre de comptes par lot pour la génération PDF. On rend le PDF par
# petits paquets de comptes puis on fusionne le tout en UN seul fichier :
# wkhtmltopdf n'épuise jamais ses descripteurs (« Too many open files »),
# même pour un grand livre complet.
PDF_BATCH_SIZE = 40

_MOIS_FR = [
    '', 'Janvier', 'Février', 'Mars', 'Avril', 'Mai', 'Juin',
    'Juillet', 'Août', 'Septembre', 'Octobre', 'Novembre', 'Décembre',
]


class GeneralLedgerHandlerSage(models.AbstractModel):
    _inherit = 'account.general.ledger.report.handler'

    # ==================================================================
    # Filtre « Comptes » (multi-sélection)
    # ==================================================================
    def _custom_options_initializer(self, report, options, previous_options):
        """Ajoute l'option ``sage_account_ids`` (liste d'ids de comptes).

        Sa présence dans ``options`` :
        - déclenche l'affichage du filtre « Comptes » dans la barre de
          filtres (cf. template OWL) ;
        - restreint le rapport (écran + PDF + Excel) aux comptes choisis,
          via la surcharge de ``_get_options_domain`` ci-dessous.
        """
        super()._custom_options_initializer(report, options, previous_options)
        options['sage_account_ids'] = previous_options.get(
            'sage_account_ids', [])

    # ==================================================================
    # Helpers de présentation
    # ==================================================================
    @staticmethod
    def _gl_fmt(v):
        """Montant formaté ; VIDE si nul (report, cumuls, totaux)."""
        if not v:
            return ''
        return '{:,.0f}'.format(v).replace(',', ' ')

    @staticmethod
    def _gl_fmtz(v):
        """Comme _gl_fmt mais « 0 » si nul (lignes d'écriture, maquette Sage)."""
        if v is None:
            return ''
        if not v:
            return '0'
        return '{:,.0f}'.format(v).replace(',', ' ')

    @staticmethod
    def _gl_split_label(code, name):
        """Sépare la référence (code) du libellé pur (le name peut contenir
        le code en préfixe dans la base SOPAI)."""
        name = (name or '').strip()
        code = (code or '').strip()
        if code and name.upper().startswith(code.upper()):
            rest = name[len(code):].lstrip(' \t-:.–—')
            if rest:
                return rest
        return name

    @staticmethod
    def _gl_mois(d):
        return "%s %d" % (_MOIS_FR[d.month], d.year)

    def _gl_cdv(self, line):
        """Code analytique (CDV) ; « NV » (Non Ventilé) si pas d'analytique."""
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

    def _gl_contrepartie(self, line):
        """Contrepartie = NOM (libellé) du journal + n° d'écriture
        (ex. « Opérations diverses N°: 02 »). On affiche le libellé du
        journal, pas son code."""
        move = line.move_id
        jname = (move.journal_id.name or move.journal_id.code or '').strip()
        enum = ''
        if 'fec_ecriture_num' in move._fields:
            enum = (move.fec_ecriture_num or '').strip()
        if jname and enum:
            return "%s N°: %s" % (jname, enum)
        return jname or enum or ''

    def _gl_piece(self, line):
        """N° Pièce = numéro de la pièce généré par Odoo à la
        comptabilisation (account.move.name, ex. « MISC/2025/06/0001 »)."""
        return line.move_id.name or ''

    # ==================================================================
    # Calcul des données du grand livre (format Sage)
    # ==================================================================
    def _sage_gl_data(self, options):
        report = self.env['account.report'].browse(options['report_id'])
        AML = self.env['account.move.line']

        date_from = fields.Date.from_string(options['date']['date_from'])
        date_to = fields.Date.from_string(options['date']['date_to'])
        report_date = date_from - timedelta(days=1)
        report_month_label = self._gl_mois(report_date)

        opening_domain = report._get_options_domain(
            options, 'to_beginning_of_period')
        period_domain = report._get_options_domain(options, 'strict_range')

        # Réinitialisation des comptes de RÉSULTAT (classes 6/7) à l'ouverture
        # de l'exercice : leur ligne de REPORT doit être 0 en début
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

        # IMPORTANT — filtre PAR COMPTE :
        # Dans le Grand Livre natif, le filtre par compte se fait via la barre
        # de recherche (on y saisit un code/nom de compte). Or ce critère
        # n'est PAS inclus dans _get_options_domain (le rapport l'applique
        # seulement dans son SQL interne). Sans cet ajout, l'impression
        # PDF/Excel ignorerait le filtre par compte et sortirait TOUS les
        # comptes. On le rajoute donc explicitement.
        # (Le filtre par partenaire, lui, est déjà inclus dans
        # _get_options_domain via _get_options_partner_domain.)
        search = (options.get('filter_search_bar') or '').strip()
        if search:
            search_dom = Domain([('account_id', 'ilike', search)])
            opening_domain = opening_domain & search_dom
            period_domain = period_domain & search_dom

        # Comptes de TIERS (auxiliaires) : un compte unique (401100, 411100…)
        # partagé par tous les partenaires → on décline le grand livre PAR
        # PARTENAIRE (une page par partenaire). Les autres comptes restent
        # édités globalement (une page par compte).
        TIERS_TYPES = ('liability_payable', 'asset_receivable')

        # Soldes antérieurs (report) par (compte, partenaire)
        opening_raw = {}
        for account, partner, deb, cred in AML._read_group(
                opening_domain, groupby=['account_id', 'partner_id'],
                aggregates=['debit:sum', 'credit:sum']):
            opening_raw[(account.id, partner.id if partner else False)] = \
                (deb or 0.0) - (cred or 0.0)

        # Écritures de la période
        period_lines = AML.search(
            period_domain, order='account_id, date, move_id, id')

        # Comptes concernés et leur type
        acc_ids = {k[0] for k in opening_raw} | set(
            period_lines.mapped('account_id').ids)
        acc_map = {a.id: a for a in
                   self.env['account.account'].browse(list(acc_ids))}

        def _is_tiers(acc):
            return bool(acc) and acc.account_type in TIERS_TYPES

        def _key(acc, partner_id):
            # tiers : clé (compte, partenaire) ; sinon (compte, False)
            return (acc.id, partner_id) if _is_tiers(acc) else (acc.id, False)

        # Report normalisé selon la clé (agrège les partenaires pour les
        # comptes non-tiers)
        opening_norm = {}
        for (acc_id, pid), net in opening_raw.items():
            acc = acc_map.get(acc_id)
            if not acc:
                continue
            k = _key(acc, pid)
            opening_norm[k] = opening_norm.get(k, 0.0) + net

        # Écritures regroupées par clé (l'ordre chronologique est conservé)
        lines_by_key = OrderedDict()
        for line in period_lines:
            k = _key(line.account_id, line.partner_id.id or False)
            lines_by_key.setdefault(k, []).append(line)

        # Libellés des partenaires (pour l'en-tête et le tri)
        partner_ids = {k[1] for k in
                       set(opening_norm) | set(lines_by_key) if k[1]}
        partner_map = {p.id: p.name for p in
                       self.env['res.partner'].browse(list(partner_ids))}

        def _sort_key(k):
            acc = acc_map.get(k[0])
            return ((acc.code or '') if acc else '',
                    partner_map.get(k[1], '') if k[1] else '')

        keys = sorted(set(opening_norm) | set(lines_by_key), key=_sort_key)

        accounts_out = []
        for (acc_id, pid) in keys:
            account = acc_map.get(acc_id)
            if not account:
                continue
            opening_net = opening_norm.get((acc_id, pid), 0.0)
            plines = lines_by_key.get((acc_id, pid), [])
            if abs(opening_net) < 0.005 and not plines:
                continue

            header = ("%s %s" % (
                account.code or '',
                self._gl_split_label(account.code, account.name))).strip()
            partner_label = False
            if _is_tiers(account):
                partner_label = partner_map.get(pid) or '(Sans partenaire)'

            running = 0.0
            months = OrderedDict()

            # Ligne de REPORT
            report_debit = opening_net if opening_net > 0 else 0.0
            report_credit = -opening_net if opening_net < 0 else 0.0
            running += report_debit - report_credit
            report_line = {
                'date': report_date.strftime('%d/%m/%Y'),
                'piece': '', 'libelle': "REPORT MOIS DE %s" % report_month_label,
                'contrepartie': 'ANTERIEUR',
                'debit': report_debit, 'credit': report_credit, 'solde': running,
                'cdv': 'NV',
                'debit_s': self._gl_fmt(report_debit),
                'credit_s': self._gl_fmt(report_credit),
                'solde_s': self._gl_fmt(running),
            }
            months[report_month_label] = {
                'label': report_month_label, 'lines': [report_line],
                'tot_debit': report_debit, 'tot_credit': report_credit,
                'is_report': True,
            }
            tot_debit = report_debit
            tot_credit = report_credit

            for line in plines:
                mlabel = self._gl_mois(line.date)
                if mlabel not in months:
                    months[mlabel] = {
                        'label': mlabel, 'lines': [],
                        'tot_debit': 0.0, 'tot_credit': 0.0, 'is_report': False,
                    }
                running += line.debit - line.credit
                months[mlabel]['lines'].append({
                    'date': line.date.strftime('%d/%m/%Y'),
                    'piece': self._gl_piece(line),
                    'libelle': line.name or '',
                    'contrepartie': self._gl_contrepartie(line),
                    'debit': line.debit, 'credit': line.credit, 'solde': running,
                    'cdv': self._gl_cdv(line),
                    'debit_s': self._gl_fmtz(line.debit),
                    'credit_s': self._gl_fmtz(line.credit),
                    'solde_s': self._gl_fmtz(running),
                })
                months[mlabel]['tot_debit'] += line.debit
                months[mlabel]['tot_credit'] += line.credit
                tot_debit += line.debit
                tot_credit += line.credit

            months_list = list(months.values())
            for m in months_list:
                net = m['tot_debit'] - m['tot_credit']
                m['tot_debit_s'] = self._gl_fmt(m['tot_debit'])
                m['tot_credit_s'] = self._gl_fmt(m['tot_credit'])
                m['solde_s'] = '' if m.get('is_report') else self._gl_fmt(net)

            accounts_out.append({
                'header': header,
                'partner': partner_label,
                'months': months_list,
                'tot_debit': tot_debit, 'tot_credit': tot_credit,
                'final_solde': running,
                'tot_debit_s': self._gl_fmt(tot_debit),
                'tot_credit_s': self._gl_fmt(tot_credit),
                'final_solde_s': self._gl_fmt(running),
            })

        now = fields.Datetime.context_timestamp(self, fields.Datetime.now())
        return {
            'company_name': ', '.join(
                self.env['res.company'].browse(
                    report.get_report_company_ids(options)).mapped('name')),
            'date_from_s': date_from.strftime('%d/%m/%Y'),
            'date_to_s': date_to.strftime('%d/%m/%Y'),
            'exercice_start_s': fields.Date.to_date(
                '%d-01-01' % date_from.year).strftime('%d/%m/%Y'),
            'exercice_end_s': fields.Date.to_date(
                '%d-12-31' % date_from.year).strftime('%d/%m/%Y'),
            'edited_date': now.strftime('%d/%m/%Y'),
            'edited_time': now.strftime('%H:%M:%S'),
            'accounts': accounts_out,
        }

    # ==================================================================
    # Export PDF (bouton natif)
    # ==================================================================
    def _get_pdf_export_html(self, options, lines=None, additional_context=None,
                             template=None, report=None):
        data = self._sage_gl_data(options)
        data = dict(data, page_base=0)
        if additional_context:
            data = dict(data, **additional_context)
        return self.env['ir.qweb']._render(
            'account_general_ledger_nc.report_gl_sage', data)

    def export_to_pdf(self, options):
        """Surcharge l'export PDF du Grand Livre pour forcer l'orientation
        PORTRAIT (le moteur natif force le paysage dès >5 colonnes).

        Routé automatiquement par ``account.report.dispatch_report_action``
        car le handler définit cette méthode.
        """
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

        footer = footer.decode()
        paper_args = {
            'data-report-margin-top': 10,
            'data-report-header-spacing': 10,
            'data-report-margin-bottom': 15,
        }

        # Génération PAR LOTS de comptes, puis fusion en UN seul PDF.
        # wkhtmltopdf est appelé sur de petits paquets (jamais d'épuisement
        # de descripteurs « Too many open files ») et Odoo fusionne le tout.
        data = self._sage_gl_data(options)
        accounts = data['accounts']
        streams = []
        for i in (range(0, len(accounts), PDF_BATCH_SIZE) or [0]):
            chunk = accounts[i:i + PDF_BATCH_SIZE]
            body = self.env['ir.qweb']._render(
                'account_general_ledger_nc.report_gl_sage',
                dict(data, accounts=chunk, base_url=base_url, page_base=i))
            streams.append(io.BytesIO(action_report._run_wkhtmltopdf(
                [body], footer=footer, landscape=False,
                specific_paperformat_args=paper_args)))

        if len(streams) == 1:
            result = streams[0].getvalue()
        else:
            merged = action_report._merge_pdfs(streams)
            result = merged.getvalue()
            merged.close()
        for stream in streams:
            stream.close()

        return {
            'file_name': report.get_default_report_filename(options, 'pdf'),
            'file_content': result,
            'file_type': 'pdf',
        }

    # ==================================================================
    # Export XLSX (bouton natif)
    # ==================================================================
    def _inject_report_into_xlsx_sheet(self, options, workbook):
        data = self._sage_gl_data(options)
        sheet = workbook.add_worksheet('Grand Livre')

        f_title = workbook.add_format(
            {'bold': True, 'font_size': 13, 'font_color': '#1F4E78'})
        f_sub = workbook.add_format(
            {'italic': True, 'font_size': 9, 'font_color': '#595959'})
        f_acc = workbook.add_format(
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
        sheet.write(r, 0, "GRAND LIVRE GÉNÉRAL AVEC REPORT", f_title)
        r += 1
        sheet.write(r, 0, "%s — Période du %s au %s" % (
            data['company_name'], data['date_from_s'], data['date_to_s']), f_sub)
        r += 2

        def write_row(row, vals, ftxt, fnum):
            for i, v in enumerate(vals):
                fmt = fnum if i in (4, 5, 6) else ftxt
                sheet.write(row, i, v, fmt)

        for acc in data['accounts']:
            acc_title = "Compte : %s" % acc['header']
            if acc.get('partner'):
                acc_title += "    —    Partenaire : %s" % acc['partner']
            sheet.merge_range(r, 0, r, 7, acc_title, f_acc)
            r += 1
            for i, h in enumerate(headers):
                sheet.write(r, i, h, f_head)
            r += 1
            for month in acc['months']:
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
            write_row(r, ['', '', 'TOTAL', '', acc['tot_debit'],
                          acc['tot_credit'], acc['final_solde'], ''],
                      f_txt_t, f_num_t)
            r += 2


class AccountReportSageAccountFilter(models.Model):
    _inherit = 'account.report'

    def _get_options_domain(self, options, date_scope):
        """Restreint le rapport aux comptes choisis dans le filtre
        « Comptes » (option ``sage_account_ids``).

        Comme cette méthode est utilisée à la fois par le rendu à l'écran du
        Grand Livre et par l'export Sage (PDF/Excel), la sélection force le
        rapport aux seuls comptes retenus, partout. L'option n'existe que sur
        le Grand Livre (initialisée par son handler), donc les autres
        rapports ne sont pas impactés.
        """
        domain = super()._get_options_domain(options, date_scope)
        account_ids = options.get('sage_account_ids')
        if account_ids:
            domain &= Domain([('account_id', 'in', [int(a) for a in account_ids])])
        return domain
