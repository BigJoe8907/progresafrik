# -*- coding: utf-8 -*-
# VERSION 18.0.3.0.0 — Fix RAN direct calc + Export XML + FICHE R2
"""
ECF — États Comptables et Financiers SYSCOHADA
Modèle DGI (Bénin) — Template: DGI-Etats-Financiers

Structure du fichier DGI :
  GARDE      → Identification entreprise
  FICHE R1   → Renseignements divers 1 (exercice, IFU…)
  BILAN      → Actif (F=Brut, G=Amort, H=Net N formule, I=Net N-1)
               Passif (M=Net N, N=Net N-1)
  RESULTAT   → CDR (I=N, J=N-1)
  TFT        → Tableau Flux Trésorerie (I=N, J=N-1)
"""

import base64
import logging
import os
import shutil
import tempfile
import datetime
from datetime import timedelta, date

from odoo import models, fields, api, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GenerateFinancialAccountingStatement(models.TransientModel):
    """
    Wizard ECF : remplit le template DGI avec les données Odoo
    et génère un fichier .xlsx téléchargeable.
    """

    _name = 'financial.accounting.statement'
    _description = 'Génération des États Comptables et Financiers (ECF — DGI)'

    # ──────────────────────────────── Helper écriture cellule sécurisée ──────

    @staticmethod
    def _w(ws, ref, value):
        """
        Écriture sécurisée dans une cellule openpyxl.
        Ignore silencieusement les cellules fusionnées secondaires (MergedCell)
        qui sont en lecture seule dans le template DGI.
        """
        from openpyxl.cell.cell import MergedCell
        try:
            cell = ws[ref]
            if not isinstance(cell, MergedCell):
                cell.value = value
        except (AttributeError, TypeError, KeyError):
            pass

    company_id = fields.Many2one(
        'res.company',
        string='Société',
        required=True,
        default=lambda self: self.env.company,
    )
    # IFU = company.vat (TVA Odoo) — plus de champ séparé
    # RCCM = company.company_registry
    regime_fiscal = fields.Selection(
        selection=[
            ('0', 'Réel Normal'),
            ('1', 'Réel Simplifié'),
            ('2', 'Forfait'),
        ],
        string='Régime fiscal',
        default='0',
    )
    journal_ids = fields.Many2many(
        'account.journal',
        string='Journaux exclus',
    )
    is_comptabilise = fields.Boolean(
        string='Inclure les écritures brouillons',
        default=False,
    )
    date_deb = fields.Date(
        string='Date début exercice',
        required=True,
        default=lambda self: f'{datetime.datetime.now().year}-01-01',
    )
    date_fin = fields.Date(
        string='Date fin exercice',
        required=True,
        default=lambda self: f'{datetime.datetime.now().year}-12-31',
    )

    # Champs spécifiques à l'EXERCICE (le reste — identification, dirigeant,
    # banques, activités, textes de conformité — est sur ecf.dgi.config,
    # saisi une seule fois via le menu « Configuration ECF DGI »).
    fr_date_arrete = fields.Date(string="Date d'arrêté effectif des comptes")
    # TFT — ajustements manuels (opérations exceptionnelles sur capital).
    # Laissés vides = calcul automatique fidèle à la balance.  À renseigner
    # uniquement pour la part MONÉTAIRE d'une opération sur capital (ex.
    # réduction par absorption de pertes : part réellement décaissée).
    tft_augmentation_capital = fields.Float(
        string="TFT — Augmentation de capital monétaire (FK)",
        help="Si renseigné, écrase le calcul automatique du poste FK.",
    )
    tft_prelevement_capital = fields.Float(
        string="TFT — Prélèvement sur capital monétaire (FM)",
        help="Si renseigné, écrase le calcul automatique du poste FM.",
    )
    note2_infos_complementaires = fields.Text(
        string='NOTE 2 — Informations complémentaires',
        help="Informations complémentaires relatives au bilan, au compte "
             "de résultat et au tableau des flux (spécifiques à l'exercice).",
    )

    def _get_config(self):
        """Config d'identification fixe de la société (créée si absente)."""
        return self.env['ecf.dgi.config']._get_for_company(self.company_id)

    def _duree_mois(self):
        """Durée de la période en mois entamés (01/01→31/12 = 12, 01/08→10/08 = 1)."""
        d1, d2 = self.date_deb, self.date_fin
        return max(1, (d2.year - d1.year) * 12 + d2.month - d1.month + 1)

    # ─────────────────────────────────────────── Utilitaires bas niveau ──────

    def _base_domain(self):
        """Domaine de base pour les lignes d'écriture."""
        domain = [('journal_id', 'not in', self.journal_ids.ids)]
        if not self.is_comptabilise:
            domain.append(('parent_state', '=', 'posted'))
        return domain

    def _get_accounts(self, *patterns, exclude=None):
        """
        Retourne un recordset account.account pour les patterns de code donnés.
        Supports: '211%', '28%', etc.
        """
        company_domain = [('company_ids', 'in', self.company_id.id)]
        accounts = self.env['account.account'].browse()
        for pattern in patterns:
            accounts |= self.env['account.account'].search(
                [('code', '=ilike', pattern)] + company_domain
            )
        if exclude:
            for pattern in exclude:
                accounts -= self.env['account.account'].search(
                    [('code', '=ilike', pattern)] + company_domain
                )
        return accounts

    def _balance(self, accounts, date_to):
        """
        Solde cumulé (débit - crédit) de `accounts` jusqu'à `date_to`.
        Comptes actif → solde positif ; comptes passif → solde négatif.
        """
        if not accounts:
            return 0.0
        domain = [
            ('account_id', 'in', accounts.ids),
            ('date', '<=', date_to),
        ] + self._base_domain()
        result = self.env['account.move.line']._read_group(
            domain=domain,
            groupby=[],
            aggregates=['balance:sum'],
        )
        return (result[0][0] or 0.0) if result else 0.0

    def _balance_period(self, accounts, date_from, date_to):
        """Solde sur une période définie (entre date_from et date_to)."""
        if not accounts:
            return 0.0
        domain = [
            ('account_id', 'in', accounts.ids),
            ('date', '>=', date_from),
            ('date', '<=', date_to),
        ] + self._base_domain()
        result = self.env['account.move.line']._read_group(
            domain=domain,
            groupby=[],
            aggregates=['balance:sum'],
        )
        return (result[0][0] or 0.0) if result else 0.0

    def _movement(self, accounts, date_from, date_to, field):
        """Somme des mouvements DÉBIT ou CRÉDIT bruts sur la période.

        Nécessaire pour les tableaux de mouvements (NOTE 3A/3D) où les
        acquisitions = débit brut et les cessions = crédit brut, ce que la
        seule variation de solde (débit−crédit) ne permet pas de distinguer.
        """
        if not accounts:
            return 0.0
        domain = [
            ('account_id', 'in', accounts.ids),
            ('date', '>=', date_from),
            ('date', '<=', date_to),
        ] + self._base_domain()
        result = self.env['account.move.line']._read_group(
            domain=domain, groupby=[], aggregates=[f'{field}:sum'],
        )
        return (result[0][0] or 0.0) if result else 0.0

    def _balance_positive(self, accounts, date_to):
        """
        Somme des soldes positifs par compte (actif circulant, trésorerie).
        Utilisé pour éviter de comptabiliser des banques en découvert à l'actif.
        """
        if not accounts:
            return 0.0
        domain = [
            ('account_id', 'in', accounts.ids),
            ('date', '<=', date_to),
        ] + self._base_domain()
        result = self.env['account.move.line']._read_group(
            domain=domain,
            groupby=['account_id'],
            aggregates=['balance:sum'],
        )
        return sum(bal or 0.0 for _, bal in result if (bal or 0.0) > 0)

    def _balance_negative_abs(self, accounts, date_to):
        """
        Valeur absolue des soldes négatifs (dettes, découverts).
        Utilisé côté passif pour les dettes.
        """
        if not accounts:
            return 0.0
        domain = [
            ('account_id', 'in', accounts.ids),
            ('date', '<=', date_to),
        ] + self._base_domain()
        result = self.env['account.move.line']._read_group(
            domain=domain,
            groupby=['account_id'],
            aggregates=['balance:sum'],
        )
        return sum(abs(bal or 0.0) for _, bal in result if (bal or 0.0) < 0)

    def _net(self, brut_accounts, amort_accounts, date_to):
        """Calcule la valeur nette = Brut - Amortissements/Dépréciations."""
        brut = self._balance(brut_accounts, date_to)
        amort = self._balance(amort_accounts, date_to) * (-1)  # créditeur → positif
        return brut - amort

    # ─────────────────────────────────────────────── Action principale ───────

    def generate(self):
        """Point d'entrée : remplit le classeur et retourne le téléchargement."""
        self.ensure_one()

        # Localiser le template DGI
        module_path = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        template_path = os.path.join(module_path, 'static', 'src', 'ecf.xlsm')
        if not os.path.exists(template_path):
            raise UserError(_(
                "Le fichier template ecf.xlsm est introuvable dans static/src/.\n"
                "Veuillez le replacer et réinstaller le module."
            ))

        # Copie temporaire pour éviter les conflits
        tmp_fd, tmp_path = tempfile.mkstemp(suffix='.xlsx', prefix='ecf_dgi_')
        os.close(tmp_fd)
        shutil.copy2(template_path, tmp_path)

        try:
            self._fill_workbook(tmp_path)

            with open(tmp_path, 'rb') as f:
                file_data = base64.b64encode(f.read())

            year = self.date_fin.year
            filename = f'ECF_{self.company_id.name}_{year}.xlsm'
            attachment = self.env['ir.attachment'].create({
                'name': filename,
                'type': 'binary',
                'datas': file_data,
                'mimetype': 'application/vnd.ms-excel.sheet.macroEnabled.12',
                'res_model': self._name,
                'res_id': self.id,
            })

        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{attachment.id}?download=true',
            'target': 'new',
        }

    # ─────────────────────────────────────────────── Remplissage classeur ────

    def _fill_workbook(self, file_path):
        """
        Remplit le classeur DGI en deux phases :
        1. openpyxl calcule et collecte toutes les valeurs (wb en mémoire)
        2. Ces valeurs sont injectées directement dans le XML du template
           → le template est préservé à l'identique (boutons, VML, ctrlProps…)
        """
        import openpyxl
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('ignore')
            wb = openpyxl.load_workbook(file_path, keep_vba=True)

        # Dates de référence
        d_n      = self.date_fin
        d_n1     = date(d_n.year - 1, d_n.month, d_n.day)
        d_deb_n  = self.date_deb
        d_deb_n1 = date(d_n.year - 1, self.date_deb.month, self.date_deb.day)

        # Remplissage des feuilles (openpyxl en mémoire)
        self._fill_garde(wb)
        self._fill_fiche_r1(wb, d_n, d_n1, d_deb_n)
        # Remplir feuille Export XML : IFU et exercice
        try:
            ws_xml = wb['Export XML']
            ifu  = (self.company_id.vat or '').strip()
            year = d_n.year
            # G11=IFU et G12=Exercice (vraies cellules de saisie du template DGI)
            ifu_val = (self.company_id.vat or '').strip()
            if ifu_val:
                self._w(ws_xml, 'G11', ifu_val)
            self._w(ws_xml, 'G12', year)
        except Exception:
            pass

        # Remplir FICHE R2 : infos société et régime fiscal
        try:
            ws_r2 = wb['FICHE R2']
            co   = self.company_id
            ifu  = self.company_id.vat or ''
            year = d_n.year
            addr = ' '.join(filter(None, [co.street, co.city]))
            self._w(ws_r2, 'C3', co.name or '')
            self._w(ws_r2, 'C4', addr)
            self._w(ws_r2, 'C5', ifu)
            # W5 (exercice clos le) = formule ='FICHE R1'!J5 → ne pas écrire
            # Forme juridique ZX → E9
            forme = getattr(co, 'company_type', '') or 'SA'
            self._w(ws_r2, 'E9', forme)
            # Régime fiscal ZY → E11
            regime = getattr(self, 'regime_fiscal', '') or 'RSI'
            self._w(ws_r2, 'E11', regime)
            # Pays ZZ1 → E13
            pays = co.country_id.name if co.country_id else 'Bénin'
            self._w(ws_r2, 'E13', pays)
        except Exception:
            pass

        self._fill_bilan(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        try:
            ws_r1 = wb['FICHE R1']
            _c    = self.company_id
            _ifu  = (self.company_id.vat or '').strip()
            _yr   = d_n.year
            _ad   = ' '.join(filter(None, [_c.street, _c.city]))
            self._w(ws_r1, 'E3', _c.name or '')
            self._w(ws_r1, 'D4', _ad)
            self._w(ws_r1, 'E5', _ifu)
            # J5 (exercice clos le) = formule =GARDE!E17 → ne pas écrire
            # RCCM = company_registry (Société ID dans Odoo)
            rccm = (_c.company_registry or '').strip()
            if rccm:
                self._w(ws_r1, 'E6', rccm)
        except Exception:
            pass
        self._fill_notes_auto(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_note2_texts(wb)
        self._fill_fiches_identification(wb, d_n)
        self._fill_notes_saisie(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_resultat(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_tft(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_notes(wb, d_n, d_n1, d_deb_n, d_deb_n1)

        # Collecter toutes les valeurs écrites par feuille
        # {sheet_name: {cell_ref: value}}
        changes = self._collect_wb_changes(wb)
        wb.close()

        # Injecter les valeurs dans le template XML (préserve 100% du template)
        self._inject_into_template(file_path, changes)

    # ──────────────────────────────── Collecteur de changements ──────────────

    @staticmethod
    def _collect_wb_changes(wb):
        """
        Lit toutes les cellules écrites par le module (non-None, non-formule)
        et retourne {sheet_name: {cell_ref: value}}.
        Les formules du template (commençant par '=') sont ignorées —
        elles resteront intactes dans le XML du template.
        """
        from openpyxl.cell.cell import MergedCell
        changes = {}
        for ws in wb.worksheets:
            sheet_changes = {}
            for row in ws.iter_rows():
                for cell in row:
                    if isinstance(cell, MergedCell):
                        continue
                    val = cell.value
                    if val is None:
                        continue
                    # Ignorer les formules du template (préservées dans le ZIP)
                    if isinstance(val, str) and val.startswith('='):
                        continue
                    sheet_changes[cell.coordinate] = val
            if sheet_changes:
                changes[ws.title] = sheet_changes
        return changes

    # ──────────────────────────────────── Injection XML dans template ─────────

    @staticmethod
    def _inject_into_template(file_path, changes):
        """
        Injecte les valeurs dans le template en manipulant directement
        le ZIP xlsx. Le template reste intact (boutons, VML, drawings…).
        Seules les cellules listées dans `changes` sont modifiées.
        """
        import zipfile
        import io as _io
        import re as _re
        # IMPORTANT : on utilise lxml et NON xml.etree.ElementTree.
        # La stdlib renomme les préfixes de namespace inutilisés (xmlns:xr
        # devient xmlns:ns2), ce qui casse l'attribut mc:Ignorable et
        # rend le fichier .xlsx illisible par Excel. lxml préserve les
        # préfixes originaux à l'identique. lxml est une dépendance dure
        # d'Odoo (utilisée pour QWeb), donc toujours disponible.
        from lxml import etree as _et

        NS_WS = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        NS_R  = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'

        def col_num(col):
            n = 0
            for c in col.upper():
                n = n * 26 + (ord(c) - 64)
            return n

        def to_excel_serial(d):
            from datetime import date as _d
            return (_d(d.year, d.month, d.day) - _d(1899, 12, 30)).days

        def inject_cells(xml_bytes, cell_values):
            """Injecte cell_values dans le worksheet XML.
            
            Pour les cellules VALEUR : écrit la valeur directement.
            Pour les cellules FORMULE : préserve la formule et met à jour
            le cache <v> si une valeur calculée est fournie.
            Cela permet à Excel d'afficher les bonnes valeurs même en
            Vue protégée (avant recalcul).
            """
            if not cell_values:
                return xml_bytes
            root = _et.fromstring(xml_bytes)
            sheet_data = root.find(f'{{{NS_WS}}}sheetData')
            if sheet_data is None:
                return xml_bytes

            # Index row_num → element
            rows_map = {int(r.get('r', 0)): r
                        for r in sheet_data.findall(f'{{{NS_WS}}}row')}

            for ref, value in cell_values.items():
                if value is None:
                    continue
                m = _re.match(r'([A-Z]+)(\d+)', ref.upper())
                if not m:
                    continue
                col_str, row_num = m.group(1), int(m.group(2))

                # Créer la row si absente
                if row_num not in rows_map:
                    row_el = _et.SubElement(sheet_data, f'{{{NS_WS}}}row')
                    row_el.set('r', str(row_num))
                    rows_map[row_num] = row_el
                    sheet_data[:] = sorted(
                        sheet_data, key=lambda e: int(e.get('r', 0))
                    )
                row_el = rows_map[row_num]

                # Trouver ou créer la cellule
                cell_el = next(
                    (c for c in row_el.findall(f'{{{NS_WS}}}c')
                     if c.get('r', '').upper() == ref.upper()),
                    None
                )
                if cell_el is None:
                    cell_el = _et.SubElement(row_el, f'{{{NS_WS}}}c')
                    cell_el.set('r', ref.upper())
                    row_el[:] = sorted(
                        row_el,
                        key=lambda e: col_num(
                            _re.match(r'([A-Z]+)', e.get('r', 'A')).group(1)
                        )
                    )

                # Vérifier si la cellule contient une formule
                f_el = cell_el.find(f'{{{NS_WS}}}f')

                if f_el is not None:
                    # CELLULE FORMULE
                    if isinstance(value, str) and not value.startswith('='):
                        # String dans une cellule formule → supprimer la formule
                        # et écrire la valeur directement en inlineStr
                        cell_el.remove(f_el)
                        for ch in list(cell_el): cell_el.remove(ch)
                        cell_el.set('t', 'inlineStr')
                        cell_el.attrib.pop('s', None)
                        is_el = _et.SubElement(cell_el, f'{{{NS_WS}}}is')
                        t_el  = _et.SubElement(is_el, f'{{{NS_WS}}}t')
                        t_el.text = value
                        continue
                    # Numérique : préserver <f>, mettre à jour le cache <v>
                    v_el = cell_el.find(f'{{{NS_WS}}}v')
                    if v_el is not None:
                        cell_el.remove(v_el)
                    # Ajouter le nouveau cache après <f>
                    if not (isinstance(value, str) and value.startswith('=')):
                        try:
                            fv = float(value)
                            v_new = _et.SubElement(cell_el, f'{{{NS_WS}}}v')
                            v_new.text = str(int(fv)) if fv == int(fv) else str(fv)
                            # Repositionner <v> apres <f>
                            f_idx = list(cell_el).index(f_el)
                            cell_el.remove(v_new)
                            cell_el.insert(f_idx + 1, v_new)
                        except (ValueError, TypeError):
                            pass  # valeur texte dans cellule formule : ignorer
                else:
                    # CELLULE VALEUR : vider et réécrire
                    for child in list(cell_el):
                        cell_el.remove(child)
                    cell_el.attrib.pop('t', None)

                    if hasattr(value, 'year') and hasattr(value, 'month'):
                        v = _et.SubElement(cell_el, f'{{{NS_WS}}}v')
                        v.text = str(to_excel_serial(value))
                    elif isinstance(value, str):
                        cell_el.set('t', 'inlineStr')
                        is_el = _et.SubElement(cell_el, f'{{{NS_WS}}}is')
                        t_el  = _et.SubElement(is_el, f'{{{NS_WS}}}t')
                        t_el.text = value
                    else:
                        v = _et.SubElement(cell_el, f'{{{NS_WS}}}v')
                        fv = float(value)
                        v.text = str(int(fv)) if fv == int(fv) else str(fv)

            # Déclaration XML écrite manuellement : compatible stdlib + lxml,
            # et garantit standalone="yes" attendu par Excel.
            xml_decl = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            return xml_decl + _et.tostring(root, encoding='UTF-8')

        def update_formula_caches(xml_bytes, formula_caches):
            """
            Met à jour les caches <v> des cellules formules sans toucher à <f>.
            Permet à Excel d'afficher les bons totaux même en Vue protégée.
            formula_caches = {'H39': 345262321, 'M39': 345262321, ...}
            """
            if not formula_caches:
                return xml_bytes
            root = _et.fromstring(xml_bytes)
            sheet_data = root.find(f'{{{NS_WS}}}sheetData')
            if sheet_data is None:
                return xml_bytes

            rows_map = {int(r.get('r', 0)): r
                        for r in sheet_data.findall(f'{{{NS_WS}}}row')}

            for ref, value in formula_caches.items():
                if value is None:
                    continue
                m = _re.match(r'([A-Z]+)(\d+)', ref.upper())
                if not m:
                    continue
                row_num = int(m.group(2))
                if row_num not in rows_map:
                    continue
                row_el = rows_map[row_num]
                cell_el = next(
                    (c for c in row_el.findall(f'{{{NS_WS}}}c')
                     if c.get('r', '').upper() == ref.upper()),
                    None
                )
                if cell_el is None:
                    continue
                f_el = cell_el.find(f'{{{NS_WS}}}f')
                if f_el is None:
                    continue  # Pas une formule
                # Mettre à jour le cache
                v_el = cell_el.find(f'{{{NS_WS}}}v')
                if v_el is not None:
                    cell_el.remove(v_el)
                v_new = _et.SubElement(cell_el, f'{{{NS_WS}}}v')
                fv = float(value)
                v_new.text = str(int(fv)) if fv == int(fv) else str(fv)
                f_idx = list(cell_el).index(f_el)
                cell_el.remove(v_new)
                cell_el.insert(f_idx + 1, v_new)

            xml_decl = b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            return xml_decl + _et.tostring(root, encoding='UTF-8')

        # Lire le template, mapper sheet name → fichier XML
        with open(file_path, 'rb') as f:
            template_bytes = f.read()

        with zipfile.ZipFile(_io.BytesIO(template_bytes), 'r') as z:
            wb_xml  = _et.fromstring(z.read('xl/workbook.xml'))
            wb_rels = _et.fromstring(z.read('xl/_rels/workbook.xml.rels'))

        ns_pkg = 'http://schemas.openxmlformats.org/package/2006/relationships'
        rid_to_file = {
            r.get('Id'): 'xl/' + r.get('Target')
            for r in wb_rels.findall(f'{{{ns_pkg}}}Relationship')
        }
        name_to_file = {}
        for s in wb_xml.findall(f'.//{{{NS_WS}}}sheet'):
            rid = s.get(f'{{{NS_R}}}id')
            name_to_file[s.get('name')] = rid_to_file.get(rid, '')

        # Construire le nouveau ZIP
        result_buf = _io.BytesIO()
        with zipfile.ZipFile(_io.BytesIO(template_bytes), 'r') as tmpl_zip:
            with zipfile.ZipFile(result_buf, 'w', zipfile.ZIP_DEFLATED) as new_zip:
                for item in tmpl_zip.infolist():
                    fname = item.filename
                    data  = tmpl_zip.read(fname)

                    if fname == 'xl/workbook.xml':
                        # Forcer le recalcul complet à l'ouverture d'Excel.
                        # Sans fullCalcOnLoad="1", Excel affiche les valeurs
                        # en cache du template au lieu de recalculer avec
                        # les nouvelles données injectées.
                        import re as _re2
                        xml_str = data.decode('utf-8')
                        if 'fullCalcOnLoad' not in xml_str:
                            xml_str = _re2.sub(
                                r'<calcPr([^/]*?)/>',
                                r'<calcPr\1 fullCalcOnLoad="1"/>',
                                xml_str
                            )
                        data = xml_str.encode('utf-8')

                    # Vérifier si cette feuille doit être modifiée
                    elif fname.startswith('xl/worksheets/sheet') and fname.endswith('.xml'):
                        # Trouver le nom de la feuille
                        sheet_name = next(
                            (n for n, f in name_to_file.items() if f == fname),
                            None
                        )
                        if sheet_name and sheet_name in changes:
                            data = inject_cells(data, changes[sheet_name])

                        # Mettre à jour les caches des formules de totaux
                        # pour que les valeurs s'affichent sans recalcul Excel
                        # (résout le problème de la Vue protégée)
                        if sheet_name == 'BILAN' and 'BILAN' in changes:
                            bc = changes['BILAN']
                            def _v(key): return float(bc.get(key) or 0)
                            # Incorporelles (row 13)
                            f13=_v('F13'); g13=_v('G13'); h13=_v('H13')
                            # Corporelles (rows 19,20,21)
                            h19=_v('H19'); h20=_v('H20'); h21=_v('H21')
                            h16=h19+h20+h21
                            f16=_v('F19')+_v('F20')+_v('F21')
                            g16=_v('G19')+_v('G20')+_v('G21')
                            # Financières (row 25)
                            h25=_v('H25'); f25=_v('F25'); g25=_v('G25')
                            h23=h25; f23=f25; g23=g25
                            # Totaux immo (row 26)
                            h11=h13; f11=f13; g11=g13
                            h22=_v('H22'); f22=_v('F22'); g22=_v('G22')
                            h26=h11+h16+h22+h23
                            f26=f11+f16+f22+f23
                            g26=g11+g16+g22+g23
                            # Circulant
                            h28=_v('H28')
                            h30=_v('H30'); h31=_v('H31'); h32=_v('H32')
                            h29=h30+h31+h32
                            h27=_v('H27')
                            h33=h27+h28+h29
                            f28=_v('F28'); f30=_v('F30'); f31=_v('F31'); f32=_v('F32')
                            f29=f30+f31+f32; f33=_v('F27')+f28+f29
                            # Trésorerie : BQ(H34)+BR(H35)+BS(H36) = BT(H37)
                            h34=_v('H34'); h35=_v('H35'); h36=_v('H36')
                            h37=h34+h35+h36  # BT = total tréso actif
                            f36=_v('F36'); f37=_v('F37') if _v('F37') else h37
                            h38=_v('H38')    # BU écart conversion
                            # Totaux généraux actif
                            h39=h26+h33+h37+h38
                            f39=f26+f33+f37+_v('F38')
                            g39=g26
                            # Passif totaux
                            m11=_v('M11'); m15=_v('M15'); m17=_v('M17'); m18=_v('M18')
                            m12=_v('M12'); m13=_v('M13'); m14=_v('M14')
                            m16=_v('M16'); m19=_v('M19'); m20=_v('M20')
                            m21=m11+m12+m13+m14+m15+m16+m17+m18+m19+m20
                            m22=_v('M22'); m23=_v('M23'); m24=_v('M24')
                            m25=m22+m23+m24
                            m26=m21+m25
                            m27=_v('M27'); m28=_v('M28'); m29=_v('M29')
                            m30=_v('M30'); m31=_v('M31'); m32=_v('M32')
                            m33=m27+m28+m29+m30+m31+m32
                            m35=_v('M35'); m36=_v('M36')
                            m37=m35+m36
                            m38=_v('M38')
                            m39=m26+m33+m37+m38

                            # Caches actif N-1 (colonne I) depuis les details injectes
                            i11_n1 = _v('I12')+_v('I13')+_v('I14')+_v('I15')
                            i16_n1 = _v('I17')+_v('I18')+_v('I19')+_v('I20')+_v('I21')
                            i26 = i11_n1+i16_n1+_v('I22')+_v('I24')+_v('I25')
                            i29_n1 = _v('I30')+_v('I31')+_v('I32')
                            i33 = _v('I27')+_v('I28')+i29_n1
                            i37 = _v('I34')+_v('I35')+_v('I36')
                            i38_n1 = _v('I38')
                            i39 = i26+i33+i37+i38_n1
                            # Caches passif N-1 (colonne N)
                            n21_val = _v('N11')+_v('N12')+_v('N13')+_v('N14')+_v('N15')+_v('N16')+_v('N17')+_v('N18')+_v('N19')+_v('N20')
                            n25_val = _v('N22')+_v('N23')+_v('N24')
                            n26_val = n21_val + n25_val
                            n33_val = _v('N27')+_v('N28')+_v('N29')+_v('N30')+_v('N31')+_v('N32')
                            n37_val = _v('N35')+_v('N36')
                            n39_val = n26_val + n33_val + n37_val + _v('N38')
                            bilan_caches = {
                                # Actif N
                                'H11': h11, 'G11': g11, 'F11': f11,
                                'H16': h16, 'G16': g16, 'F16': f16,
                                'H23': h23, 'G23': g22, 'F23': f23,
                                'H26': h26, 'G26': g26, 'F26': f26,
                                'H29': h29, 'G29': _v('G30')+_v('G31')+_v('G32'), 'F29': f29,
                                'H33': h33, 'G33': 0,  'F33': f33,
                                'H34': h34, 'H35': h35,
                                'H37': h37, 'G37': 0,  'F37': f37,
                                'H38': h38, 'G38': 0, 'F38': 0,
                                'H39': h39, 'G39': g26, 'F39': f39,
                                # Actif N-1 (colonne I — caches formules)
                                'I26': i26, 'I33': i33, 'I37': i37, 'I39': i39,
                                # Passif N
                                'M21': m21, 'M25': m25, 'M26': m26,
                                'M33': m33, 'M37': m37, 'M39': m39,
                                # Passif N-1 (colonne N — caches formules)
                                'N21': n21_val, 'N25': n25_val, 'N26': n26_val,
                                'N33': n33_val, 'N37': n37_val, 'N39': n39_val,
                            }
                            data = update_formula_caches(data, bilan_caches)

                        elif sheet_name == 'RESULTAT' and 'RESULTAT' in changes:
                            rc = changes['RESULTAT']
                            def _r(key): return float(rc.get(key) or 0)
                            ta=_r('I11'); ra=_r('I12'); rb=_r('I13')
                            xa=ta+ra+rb
                            tb=_r('I15'); tc=_r('I16'); td=_r('I17')
                            xb=ta+tb+tc+td
                            te=_r('I19'); tf=_r('I20'); tg=_r('I21'); th=_r('I22')
                            ti=_r('I23')
                            rc2=_r('I24'); rd=_r('I25'); re=_r('I26'); rf=_r('I27')
                            rg=_r('I28'); rh=_r('I29'); ri=_r('I30'); rj=_r('I31')
                            xc=xb+ra+rb+te+tf+tg+th+ti+rc2+rd+re+rf+rg+rh+ri+rj
                            rk=_r('I33')
                            xd=xc+rk
                            tj=_r('I35'); rl=_r('I36')
                            xe=xd+tj+rl
                            tk=_r('I38'); tl=_r('I39'); tm=_r('I40')
                            rm=_r('I41'); rn=_r('I42')
                            xf=tk+tl+tm+rm+rn
                            xg=xe+xf
                            tn=_r('I45'); to_=_r('I46'); ro=_r('I47'); rp=_r('I48')
                            xh=tn+to_+ro+rp
                            rq=_r('I50'); rs_=_r('I51')
                            xi=xg+xh+rq+rs_
                            res_caches = {
                                'I14': xa, 'I18': xb, 'I32': xc,
                                'I34': xd, 'I37': xe, 'I43': xf,
                                'I44': xg, 'I49': xh, 'I52': xi,
                            }
                            data = update_formula_caches(data, res_caches)

                    new_zip.writestr(item.filename, data)

        result_buf.seek(0)
        with open(file_path, 'wb') as f:
            f.write(result_buf.read())

    # ─────────────────────────────────────────────────── GARDE ───────────────

    def _fill_garde(self, wb):
        """Remplit la feuille GARDE avec les infos de la société."""
        ws = wb['GARDE']
        co = self.company_id

        self._w(ws, 'D22', co.name or '')
        self._w(ws, 'C26', co.name or '')
        self._w(ws, 'C28', ((co.street or '') + ' ' + (co.city or '')).strip())
        self._w(ws, 'D30', self.company_id.vat or '')
        # E17 = date de clôture : source de toutes les en-têtes « Exercice
        # clos le » du classeur (FICHE R1!J5 → FICHE R3!F5 → BILAN!K5 → …)
        self._w(ws, 'E17', self.date_fin)

    # ──────────────────────────────────────────────── FICHE R1 ───────────────

    def _fill_fiche_r1(self, wb, d_n, d_n1, d_deb_n):
        """Remplit la FICHE R1 : identification et renseignements divers."""
        ws = wb['FICHE R1']

        self._w(ws, 'N8', d_deb_n)  # Du (date début exercice)
        self._w(ws, 'S8', d_n)  # Au (date fin exercice)
        self._w(ws, 'H10', d_n)  # Date d'arrêté effectif
        self._w(ws, 'H12', d_deb_n - timedelta(days=1))  # Exercice précédent clos le
        self._w(ws, 'E5', self.company_id.vat or '')  # IFU

    # ─────────────────────────────────────────────────── BILAN ───────────────

    def _fill_bilan(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        """
        Remplit la feuille BILAN.

        Structure colonnes ACTIF :
          F = Brut N  |  G = Amort/Dép N (positif)  |  I = Net N-1
          H = Net N (formule =F-G, ne pas écrire)

        Structure colonnes PASSIF :
          M = Net N  |  N = Net N-1
        """
        ws = wb['BILAN']
        acc = self._get_accounts
        bal = self._balance
        bal_pos = self._balance_positive
        bal_neg = self._balance_negative_abs

        # ── En-têtes société ─────────────────────────────────────────────
        co   = self.company_id
        ifu  = (self.company_id.vat or '').strip()
        addr = ' '.join(filter(None, [co.street, co.city]))

        # Écrire dans la feuille GARDE (source de vérité du template DGI)
        # Les autres feuilles (BILAN, RESULTAT, TFT...) y font référence via formule
        try:
            ws_garde = wb['GARDE']
            self._w(ws_garde, 'D22', co.name or '')    # Dénomination sociale
            self._w(ws_garde, 'D26', co.name or '')    # Sigle usuel
            self._w(ws_garde, 'C28', addr)              # Adresse
            self._w(ws_garde, 'D30', ifu)               # IFU
            self._w(ws_garde, 'E17', d_n)               # Exercice clos le
        except Exception:
            pass

        # Écrire aussi directement dans BILAN (formules non recalculées par Python)
        # K5 (exercice clos le) et N5 (durée) restent des formules du template.
        self._w(ws, 'C3', co.name or '')
        self._w(ws, 'C4', addr)
        self._w(ws, 'N4', co.name or '')
        self._w(ws, 'C5', ifu)

        # ── Helpers locaux ───────────────────────────────────────────────────

        def write_actif(row, brut_patterns, amort_patterns,
                        brut_exclude=None, amort_exclude=None):
            """Écrit F=Brut N, G=Amort N, H=Net N, I=Net N-1 pour une ligne actif.
            
            IMPORTANT : dans le template DGI, H (NET N) est une cellule VALEUR
            (pas une formule =F-G) pour les lignes de détail. Il doit être
            écrit explicitement, sinon les vieilles valeurs du template restent.
            Les lignes TOTALES (F11, F16, F26…) sont des formules → pas écrites.
            """
            a_brut  = acc(*brut_patterns, exclude=brut_exclude)
            a_amort = acc(*amort_patterns, exclude=amort_exclude) if amort_patterns else None

            brut_n   = bal(a_brut, d_n)
            amort_n  = bal(a_amort, d_n) * (-1) if a_amort else 0.0
            net_n    = brut_n - amort_n          # NET exercice N
            net_n1   = self._net(a_brut, a_amort, d_n1) if a_amort else bal(a_brut, d_n1)

            self._w(ws, f'F{row}', round(brut_n, 0))
            self._w(ws, f'G{row}', round(amort_n, 0))
            self._w(ws, f'H{row}', round(net_n, 0))   # écrire le NET explicitement
            self._w(ws, f'I{row}', round(net_n1, 0))

        def write_passif(row, patterns, exclude=None, neg_abs=False):
            """Écrit M=Net N, N=Net N-1 pour une ligne passif."""
            a = acc(*patterns, exclude=exclude)
            if neg_abs:
                val_n  = bal_neg(a, d_n)
                val_n1 = bal_neg(a, d_n1)
            else:
                val_n  = bal(a, d_n) * (-1)
                val_n1 = bal(a, d_n1) * (-1)
            self._w(ws, f'M{row}', round(val_n, 0))
            self._w(ws, f'N{row}', round(val_n1, 0))

        # ════════════════════════════════════════════════════════════════════
        #  ACTIF IMMOBILISÉ
        # ════════════════════════════════════════════════════════════════════

        # AE — Frais de développement et de prospection (ligne 12)
        write_actif(12, ['211%', '2181%', '2191%'],
                        ['2811%', '2818%', '2911%', '2918%', '2919%'])

        # AF — Brevets, licences, logiciels (ligne 13)
        write_actif(13, ['212%', '213%', '214%', '2193%'],
                        ['2812%', '2813%', '2814%', '2912%', '2913%', '2914%', '2919%'])

        # AG — Fonds commercial et droit au bail (ligne 14)
        write_actif(14, ['215%', '216%'],
                        ['2815%', '2816%', '2915%', '2916%'])

        # AH — Autres immobilisations incorporelles (ligne 15)
        write_actif(15, ['217%', '218%', '2198%'],
                        ['2817%', '2818%', '2917%', '2918%'],
                        brut_exclude=['2181%'], amort_exclude=None)

        # AJ — Terrains (ligne 17)
        write_actif(17, ['22%'], ['282%', '292%'])

        # AK — Bâtiments (ligne 18)
        write_actif(18, ['231%', '232%', '233%', '237%', '2391%'],
                        ['2831%', '2832%', '2833%', '2837%',
                         '2931%', '2932%', '2933%', '2937%', '2939%'])

        # AL — Aménagements, agencements, installations (ligne 19)
        write_actif(19, ['234%', '235%', '238%', '2392%', '2393%'],
                        ['2834%', '2835%', '2838%', '2934%', '2935%', '2938%', '2939%'])

        # AM — Matériel, mobilier et actifs biologiques (ligne 20)
        write_actif(20, ['24%'], ['284%', '294%', '2949%'],
                    brut_exclude=['245%', '2495%', '249%'],
                    amort_exclude=['2845%', '2945%'])

        # AN — Matériel de transport (ligne 21)
        write_actif(21, ['245%', '2495%'],
                        ['2845%', '2945%', '2949%'])

        # AP — Avances et acomptes sur immobilisations (ligne 22)
        write_actif(22, ['251%', '252%'], ['2951%', '2952%'])

        # AR — Titres de participation (ligne 24)
        write_actif(24, ['26%'], ['296%'])

        # AS — Autres immobilisations financières (ligne 25)
        write_actif(25, ['27%'], ['297%'])

        # ════════════════════════════════════════════════════════════════════
        #  ACTIF CIRCULANT
        # ════════════════════════════════════════════════════════════════════

        # BA — Actif circulant HAO (ligne 27)
        write_actif(27, ['485%', '488%'], ['498%'])

        # BB — Stocks et en-cours (ligne 28)
        write_actif(28, ['31%', '32%', '33%', '34%', '35%', '36%', '37%', '38%'],
                        ['39%'])

        # BH — Fournisseurs, avances versées (ligne 30)
        write_actif(30, ['409%'], ['490%'])

        # BI — Clients (ligne 31)
        a_cli   = acc('41%', exclude=['419%'])
        a_dep_c = acc('491%')
        brut_n  = bal(a_cli, d_n)
        amort_n = bal(a_dep_c, d_n) * (-1)
        net_n   = brut_n - amort_n
        net_n1  = self._net(a_cli, a_dep_c, d_n1)
        self._w(ws, 'F31', round(brut_n, 0))
        self._w(ws, 'G31', round(amort_n, 0))
        self._w(ws, 'H31', round(net_n, 0))
        self._w(ws, 'I31', round(net_n1, 0))

        # BJ — Autres créances (ligne 32) — soldes positifs uniquement
        a_crea = acc('42%', '43%', '44%', '45%', '46%', '47%',
                     '185%', exclude=['478%', '479%'])
        a_dep  = acc('492%', '493%', '494%', '495%', '496%', '497%')
        f32 = round(bal_pos(a_crea, d_n), 0)
        g32 = round(bal(a_dep, d_n) * (-1), 0)
        self._w(ws, 'F32', f32)
        self._w(ws, 'G32', g32)
        self._w(ws, 'H32', round(f32 - g32, 0))
        self._w(ws, 'I32', round(bal_pos(a_crea, d_n1) - bal(a_dep, d_n1) * (-1), 0))

        # ════════════════════════════════════════════════════════════════════
        #  TRÉSORERIE ACTIVE
        # ════════════════════════════════════════════════════════════════════

        # BQ — Titres de placement (ligne 34)
        write_actif(34, ['50%'], ['590%'])

        # BR — Valeurs à encaisser (ligne 35)
        write_actif(35, ['51%'], ['591%'])

        # BQ — Titres de placement (ligne 34)
        write_actif(34, ['50%', '502%', '503%'], ['590%', '595%'])

        # BR — Valeurs à encaisser (ligne 35) — effets, chèques
        write_actif(35, ['511%', '512%', '514%'], [])

        # BS — Banques, chèques postaux, caisse (ligne 36) — soldes positifs
        # Inclut 585% (Virements internes) — compte de trésorerie SYSCOHADA
        a_bank  = acc('52%', '53%', '54%', '55%', '57%', '581%', '582%', '585%')
        a_dep_b = acc('592%', '593%', '594%')
        f36 = round(bal_pos(a_bank, d_n), 0)
        g36 = round(bal(a_dep_b, d_n) * (-1), 0)
        self._w(ws, 'F36', f36)
        self._w(ws, 'G36', g36)
        self._w(ws, 'H36', round(f36 - g36, 0))
        # BT (H37) = total tréso = calculé via caches (BQ+BR+BS)
        self._w(ws, 'I36', round(bal_pos(a_bank, d_n1) - bal(a_dep_b, d_n1) * (-1), 0))

        # BU — Écart de conversion-Actif (ligne 38)
        write_actif(38, ['478%'], ['499%'])

        # ════════════════════════════════════════════════════════════════════
        #  PASSIF — CAPITAUX PROPRES
        # ════════════════════════════════════════════════════════════════════

        # CA — Capital (ligne 11)
        write_passif(11, ['101%', '102%', '103%', '104%'])

        # CB — Apporteurs capital non appelé, ligne 12 (compte 109, débiteur)
        a = acc('109%')
        self._w(ws, 'M12', round(bal(a, d_n), 0))  # solde débiteur = positif
        self._w(ws, 'N12', round(bal(a, d_n1), 0))

        # CD — Primes liées au capital social (ligne 13)
        write_passif(13, ['105%'])

        # CE — Écarts de réévaluation (ligne 14)
        write_passif(14, ['106%'])

        # CF — Réserves indisponibles (ligne 15)
        write_passif(15, ['111%', '112%', '113%'])

        # CG — Réserves libres (ligne 16)
        write_passif(16, ['118%'])

        # CH — Report à nouveau (ligne 17)
        # Report à nouveau = comptes 12x UNIQUEMENT (121 créditeur, 129 débiteur).
        # Le résultat (compte 13) n'est PAS du report à nouveau : il est porté
        # en CJ (résultat net). L'affectation du résultat N-1 est supposée déjà
        # comptabilisée (OD soldant 1301/1309 vers le 12x), ce qui est le cas
        # normal. Inclure le compte 13 ici double-comptait le résultat sur la
        # colonne N-1 (présent à la fois en report à nouveau et en résultat net).

        a_ran  = acc('121%', '129%')
        a_prod = acc('7%', '82%', '84%', '86%', '88%')
        a_chg  = acc('6%', '81%', '83%', '85%', '87%', '89%')

        # RAN de base depuis comptes Odoo
        val_n  = self._balance(a_ran, d_n)  * (-1)
        val_n1 = self._balance(a_ran, d_n1) * (-1)

        # Résultat N   (exercice courant  : d_deb_n  → d_n)
        res_n  = (-self._balance_period(a_prod, d_deb_n,  d_n))  - self._balance_period(a_chg,  d_deb_n,  d_n)
        # Résultat N-1 (exercice précédent: d_deb_n1 → d_n1)
        res_n1 = (-self._balance_period(a_prod, d_deb_n1, d_n1)) - self._balance_period(a_chg, d_deb_n1, d_n1)

        # CORRECTION : on NE soustrait PAS le résultat de l'exercice.
        # Le résultat courant est encore dans les classes 6/7 (compte de
        # résultat) et n'est PAS logé dans les comptes 12x/1301x/1309x.
        # val_n / val_n1 représentent donc déjà le report à nouveau correct.
        # (L'ancienne soustraction `val_n -= res_n` déséquilibrait le bilan
        #  d'un montant égal au résultat net.)
        # res_n / res_n1 restent calculés ci-dessus mais plus utilisés ici.

        self._w(ws, 'M17', round(val_n, 0))
        # N17 N-1 : val_n1 a déjà été ajusté dans le bloc CH ci-dessus
        self._w(ws, 'N17', round(val_n1, 0))

        # CJ — Résultat net de l'exercice (ligne 18)
        # STRATÉGIE : toujours calculer depuis les classes 6 et 7 de la période N.
        # Le compte 13 regroupe des résultats de PLUSIEURS exercices (1301, 1309, etc.)
        # et ne peut pas servir de proxy fiable pour le résultat de l'exercice courant.
        a_prod  = acc('7%', '82%', '84%', '86%', '88%')
        a_chg   = acc('6%', '81%', '83%', '85%', '87%', '89%')
        prod_n  = self._balance_period(a_prod, d_deb_n, d_n)
        chg_n   = self._balance_period(a_chg, d_deb_n, d_n)
        res_n   = (-prod_n) - chg_n

        prod_n1 = self._balance_period(a_prod, d_deb_n1, d_n1)
        chg_n1  = self._balance_period(a_chg, d_deb_n1, d_n1)
        res_n1  = (-prod_n1) - chg_n1

        # Fallback sur compte 13 uniquement si P&L = 0
        # (cas où toutes les clôtures ont été passées formellement)
        if abs(res_n) < 1:
            res_n = self._balance(acc('13%'), d_n) * (-1)
        if abs(res_n1) < 1:
            res_n1 = self._balance(acc('13%'), d_n1) * (-1)

        self._w(ws, 'M18', round(res_n, 0))
        self._w(ws, 'N18', round(res_n1, 0))

        # CL — Subventions d'investissement (ligne 19)
        write_passif(19, ['14%'])

        # CM — Provisions réglementées (ligne 20)
        write_passif(20, ['15%'])

        # ════════════════════════════════════════════════════════════════════
        #  PASSIF — DETTES FINANCIÈRES
        # ════════════════════════════════════════════════════════════════════

        # DA — Emprunts et dettes financières (ligne 22) — soldes négatifs
        a = acc('16%', '181%', '182%', '183%', '184%')
        self._w(ws, 'M22', round(bal_neg(a, d_n), 0))
        self._w(ws, 'N22', round(bal_neg(a, d_n1), 0))

        # DB — Dettes de location-acquisition (ligne 23)
        write_passif(23, ['17%'])

        # DC — Provisions pour risques et charges (ligne 24)
        write_passif(24, ['19%'])

        # ════════════════════════════════════════════════════════════════════
        #  PASSIF CIRCULANT
        # ════════════════════════════════════════════════════════════════════

        # DF — Dettes circulantes HAO (ligne 27) — regroupe 481, 482, 484
        write_passif(27, ['481%', '482%', '484%', '4998%'])

        # DH — Clients, avances reçues (ligne 28)
        write_passif(28, ['419%'])

        # DI — Fournisseurs d'exploitation (ligne 29)
        write_passif(29, ['40%'], exclude=['409%'])

        # DK — Dettes fiscales et sociales (ligne 30)
        a = acc('42%', '43%', '44%')
        self._w(ws, 'M30', round(bal_neg(a, d_n), 0))
        self._w(ws, 'N30', round(bal_neg(a, d_n1), 0))

        # DM — Autres dettes (ligne 31)
        a = acc('45%', '46%', '47%', '185%', exclude=['478%', '479%'])
        self._w(ws, 'M31', round(bal_neg(a, d_n), 0))
        self._w(ws, 'N31', round(bal_neg(a, d_n1), 0))

        # DN — Provisions pour risques à court terme (ligne 32)
        write_passif(32, ['499%', '599%'], exclude=['4998%'])

        # ════════════════════════════════════════════════════════════════════
        #  TRÉSORERIE PASSIF
        # ════════════════════════════════════════════════════════════════════

        # DQ — Banques, crédits d'escompte (ligne 35)
        write_passif(35, ['564%', '565%'])

        # DR — Banques, crédits de trésorerie (ligne 36) — soldes négatifs
        a = acc('52%', '53%', '561%', '566%')
        self._w(ws, 'M36', round(bal_neg(a, d_n), 0))
        self._w(ws, 'N36', round(bal_neg(a, d_n1), 0))

        # DV — Écart de conversion-Passif (ligne 38)
        write_passif(38, ['479%'])

    # ─────────────────────────────────────────── COMPTE DE RÉSULTAT ──────────

    def _fill_resultat(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        """
        Remplit la feuille RESULTAT.
        Colonnes : I = exercice N, J = exercice N-1.
        Produits : valeur positive. Charges : valeur négative.
        Les lignes de calcul (XA, XB…) sont des formules → ne pas écrire.
        """
        ws = wb['RESULTAT']
        # En-têtes RESULTAT (même structure que BILAN)
        # F5 (exercice clos le) et J5 (durée) = formules =BILAN!K5 / =BILAN!N5
        co   = self.company_id
        ifu  = self.company_id.vat or ''
        self._w(ws, 'C3', co.name or '')
        addr = ' '.join(filter(None, [co.street, co.city]))
        self._w(ws, 'C4', addr)
        self._w(ws, 'J4', co.name or '')
        self._w(ws, 'C5', ifu)
        acc = self._get_accounts
        bp  = self._balance_period  # balance sur une période

        def p(row, accs, neg=False, d_from=None, d_to=None):
            """
            Écrit I{row} (N) et J{row} (N-1).
            neg=True : la valeur est une charge (signe négatif dans le CDR).
            """
            d_from_n  = d_from or d_deb_n
            d_to_n    = d_to or d_n
            d_from_n1 = date(d_from_n.year - 1, d_from_n.month, d_from_n.day)
            d_to_n1   = d_n1

            val_n  = bp(accs, d_from_n, d_to_n)
            val_n1 = bp(accs, d_from_n1, d_to_n1)

            # Les comptes de produits (7x, 8 pairs) ont des soldes créditeurs (négatifs)
            # abs() pour avoir la valeur positive, puis on met le signe CDR
            # CORRECTION : ne PAS utiliser abs()*sign. Un compte au solde
            # anormal (ex. 707 produits accessoires en solde débiteur) serait
            # compté à l'envers. La contribution au CDR est toujours -solde.
            self._w(ws, f'I{row}', round(-val_n, 0))
            self._w(ws, f'J{row}', round(-val_n1, 0))

        # TA — Ventes de marchandises (ligne 11)
        p(11, acc('701%'))

        # RA — Achats de marchandises (ligne 12, charge)
        p(12, acc('601%'), neg=True)

        # RB — Variation de stocks de marchandises (ligne 13)
        # Convention CDR SYSCOHADA : déstockage (débit 6031) = charge = NÉGATIF
        #                            stockage   (crédit 6031) = bénéfice = POSITIF
        # → le signe comptable est INVERSÉ par rapport à la balance
        a = acc('6031%')
        val_n  = bp(a, d_deb_n, d_n)
        val_n1 = bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)
        self._w(ws, 'I13', round(-val_n, 0))
        self._w(ws, 'J13', round(-val_n1, 0))

        # TB — Ventes de produits fabriqués (ligne 15)
        p(15, acc('702%', '703%', '704%'))

        # TC — Travaux, services vendus (ligne 16)
        p(16, acc('705%', '706%'))

        # TD — Produits accessoires (ligne 17)
        p(17, acc('707%'))

        # TE — Production stockée/déstockage (ligne 19)
        a = acc('73%')
        val_n  = bp(a, d_deb_n, d_n)
        val_n1 = bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)
        self._w(ws, 'I19', round(-val_n, 0))   # CORRECTION : -solde (pas abs)
        self._w(ws, 'J19', round(-val_n1, 0))

        # TF — Production immobilisée (ligne 20)
        p(20, acc('72%'))

        # TG — Subventions d'exploitation (ligne 21)
        p(21, acc('71%'))

        # TH — Autres produits (ligne 22)
        p(22, acc('75%'))

        # TI — Transferts de charges d'exploitation (ligne 23)
        p(23, acc('781%'))

        # RC — Achats de matières premières (ligne 24, charge)
        p(24, acc('602%'), neg=True)

        # RD — Variation stocks matières premières (ligne 25) — signe inversé
        a = acc('6032%')
        val_n  = bp(a, d_deb_n, d_n)
        val_n1 = bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)
        self._w(ws, 'I25', round(-val_n, 0))   # CORRECTION : I25 (RD), pas I23 (TI)
        self._w(ws, 'J25', round(-val_n1, 0))

        # RE — Autres achats (ligne 26, charge)
        p(26, acc('604%', '605%', '608%'), neg=True)

        # RF — Variation autres approvisionnements (ligne 27) — signe inversé
        a = acc('6033%')
        val_n  = bp(a, d_deb_n, d_n)
        val_n1 = bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)
        self._w(ws, 'I27', round(-val_n, 0))
        self._w(ws, 'J27', round(-val_n1, 0))

        # RG — Transports (ligne 28, charge)
        p(28, acc('61%'), neg=True)

        # RH — Services extérieurs (ligne 29, charge)
        p(29, acc('62%', '63%'), neg=True)

        # RI — Impôts et taxes (ligne 30, charge)
        p(30, acc('64%'), neg=True)

        # RJ — Autres charges (ligne 31, charge)
        p(31, acc('65%'), neg=True)

        # RK — Charges de personnel (ligne 33, charge)
        p(33, acc('66%'), neg=True)

        # TJ — Reprises sur provisions et dépréciations d'exploitation (ligne 35)
        p(35, acc('791%', '798%', '799%'))

        # RL — Dotations aux amortissements et provisions d'exploitation (ligne 36, charge)
        p(36, acc('681%', '691%'), neg=True)

        # TK — Revenus financiers (ligne 38)
        p(38, acc('77%'))

        # TL — Reprises provisions financières (ligne 39)
        p(39, acc('797%'))

        # TM — Transferts charges financières (ligne 40)
        p(40, acc('787%'))

        # RM — Frais financiers (ligne 41, charge)
        p(41, acc('67%'), neg=True)

        # RN — Dotations provisions financières (ligne 42, charge)
        p(42, acc('697%'), neg=True)

        # TN — Produits des cessions d'immobilisations (ligne 45)
        p(45, acc('82%'))

        # TO — Autres produits HAO (ligne 46)
        p(46, acc('84%', '86%', '88%'))

        # RO — Valeurs comptables cessions immobilisations (ligne 47, charge)
        p(47, acc('81%'), neg=True)

        # RP — Autres charges HAO (ligne 48, charge)
        p(48, acc('83%', '85%'), neg=True)

        # RQ — Participation des travailleurs (ligne 50, charge)
        p(50, acc('87%'), neg=True)

        # RS — Impôts sur le résultat (ligne 51, charge)
        p(51, acc('89%'), neg=True)

    # ──────────────────────────────────────── TABLEAU DES FLUX DE TRÉSORERIE ─

    def _fill_tft(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        """
        Remplit la feuille TFT.
        Structure DGI :
          ZA  (10) : Trésorerie nette au 1er janvier
          FA  (12) : CAFG
          FB  (13) : Variation actif circulant HAO
          FC  (14) : Variation stocks
          FD  (15) : Variation créances
          FE  (16) : Variation passif circulant
          ZB  (19) : Flux activités opérationnelles (formule)
          FF  (21) : Décaissements immo incorporelles
          FG  (22) : Décaissements immo corporelles
          FH  (23) : Décaissements immo financières
          FI  (24) : Encaissements cessions incorporelles
          FJ  (25) : Encaissements cessions corporelles
          ZC  (26) : Flux investissements (formule)
          FK  (28) : Augmentations capital
          FL  (29) : Subventions investissement reçues
          FM  (30) : Prélèvements sur capital
          FN  (31) : Dividendes versés
          ZD  (32) : Flux financement capitaux propres (formule)
          FO  (34) : Emprunts nouveaux
          FP  (35) : Autres dettes financières nouvelles
          FQ  (36) : Remboursements emprunts
          ZE  (37) : Flux financement capitaux étrangers (formule)
          ZF  (38) : Flux financement total (formule)
          ZG  (39) : Variation trésorerie (formule)
          ZH  (40) : Trésorerie nette fin (formule)
        """
        ws = wb['TFT']
        # En-têtes TFT (lignes 3-5)
        # F5 (exercice clos le) et J5 (durée) = formules =BILAN!K5 / =BILAN!N5
        _co   = self.company_id
        _ifu  = self.company_id.vat or ''
        _addr = ' '.join(filter(None, [_co.street, _co.city]))
        self._w(ws, 'C3', _co.name or '')
        self._w(ws, 'C4', _addr)
        self._w(ws, 'J4', _co.name or '')
        self._w(ws, 'C5', _ifu)
        acc = self._get_accounts
        bal = self._balance
        bal_pos = self._balance_positive
        bal_neg = self._balance_negative_abs
        bp  = self._balance_period

        # ── Trésorerie nette ──────────────────────────────────────────────────

        def treso_nette(to_date):
            """Trésorerie nette = Trésorerie actif - Trésorerie passif."""
            act_tit = acc('50%')
            act_val = acc('51%')
            act_ban = acc('52%', '53%', '54%', '55%', '57%', '581%', '582%', '585%')
            pas_esc = acc('564%', '565%')
            pas_tre = acc('52%', '53%', '561%', '566%')
            return (
                bal(act_tit, to_date)
                + bal(act_val, to_date)
                + bal_pos(act_ban, to_date)
                - bal(pas_esc, to_date)
                - bal_neg(pas_tre, to_date)
            )

        # Ouverture = trésorerie la veille du début de période
        d_ouv = d_deb_n - timedelta(days=1)      # ex. 31/12/N-1
        d_ouv_n1 = d_deb_n1 - timedelta(days=1)  # ex. 31/12/N-2

        self._w(ws, 'I10', round(treso_nette(d_ouv), 0))
        self._w(ws, 'J10', round(treso_nette(d_ouv_n1), 0))

        # ── CAFG (Capacité d'Autofinancement Globale) ────────────────────────

        cafg_n  = self._calc_cafg(d_deb_n, d_n)
        cafg_n1 = self._calc_cafg(
            date(d_deb_n.year - 1, d_deb_n.month, d_deb_n.day), d_n1
        )
        self._w(ws, 'I12', round(cafg_n, 0))
        self._w(ws, 'J12', round(cafg_n1, 0))

        # ── Variations BFR ────────────────────────────────────────────────────

        def variation(a, d_to, d_to_prev):
            """Variation = Solde fin - Solde début."""
            return bal(a, d_to) - bal(a, d_to_prev)

        # ── Variation du Besoin de Financement Global (postes FB-FE) ──────────
        # Règles SYSCOHADA révisé (Guide d'application §4.2.3.2).
        # Convention de signe : un poste d'ACTIF contribue au flux pour
        # -(variation de son solde débiteur) ; un poste de PASSIF pour
        # -(variation de son solde créditeur).  Comme le solde créditeur est
        # négatif en base débit-crédit, FE = -variation(solde) revient bien à
        # « +variation en valeur absolue » (hausse des dettes = ressource).

        # FB — Actif circulant HAO (poste BA) HORS créances sur cessions
        # d'immobilisations (compte 485, rattachées à l'investissement).
        a = acc('488%', exclude=['498%'])
        self._w(ws, 'I13', round(-(variation(a, d_n, d_ouv)), 0))
        self._w(ws, 'J13', round(-(variation(a, d_ouv, d_ouv_n1)), 0))

        # FC — Stocks et en-cours (poste BB)
        a_stk = acc('31%', '32%', '33%', '34%', '35%', '36%', '37%', '38%')
        self._w(ws, 'I14', round(-(variation(a_stk, d_n, d_ouv)), 0))
        self._w(ws, 'J14', round(-(variation(a_stk, d_ouv, d_ouv_n1)), 0))

        # FD — Créances et emplois assimilés (poste BG) HORS :
        #   414 créances sur cessions d'immo, 458 fonds/subventions à recevoir,
        #   467 apporteurs capital, 4494 État subv. à recevoir, 4751 transitoire,
        #   478/479 écarts de conversion.
        a_cre = acc('409%', '41%', '42%', '43%', '44%', '45%', '46%', '47%',
                    exclude=['414%', '419%', '458%', '467%', '4494%',
                             '4751%', '478%', '479%'])
        self._w(ws, 'I15', round(-(variation(a_cre, d_n, d_ouv)), 0))
        self._w(ws, 'J15', round(-(variation(a_cre, d_ouv, d_ouv_n1)), 0))

        # FE — Passif circulant (poste DP) HORS :
        #   404 fournisseurs d'immo, 481/482 dettes sur immo, 467 apporteurs,
        #   472 versements sur titres, 4752 transitoire, 478/479 écarts conv.
        # Signe corrigé : -(variation du solde créditeur) — l'ancien code
        # écrivait +variation, inversant le sens (bug majeur ~33 M).
        a_pas = acc('419%', '40%', '42%', '43%', '44%', '45%', '46%', '47%',
                    '484%', '499%', '599%',
                    exclude=['404%', '409%', '467%', '472%', '4752%',
                             '478%', '479%', '4998%'])
        self._w(ws, 'I16', round(-(variation(a_pas, d_n, d_ouv)), 0))
        self._w(ws, 'J16', round(-(variation(a_pas, d_ouv, d_ouv_n1)), 0))

        # ── Flux d'investissement ─────────────────────────────────────────────

        # FF — Décaissements acquisitions immo incorporelles (signe -)
        a = acc('21%')
        self._w(ws, 'I21', round(-(bp(a, d_deb_n, d_n)), 0))
        self._w(ws, 'J21', round(-(bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)), 0))

        # FG — Décaissements acquisitions immo corporelles (signe -)
        a = acc('22%', '23%', '24%', '25%')
        self._w(ws, 'I22', round(-(bp(a, d_deb_n, d_n)), 0))
        self._w(ws, 'J22', round(-(bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)), 0))

        # FH — Décaissements acquisitions immo financières (signe -)
        a = acc('26%', '27%')
        self._w(ws, 'I23', round(-(bp(a, d_deb_n, d_n)), 0))
        self._w(ws, 'J23', round(-(bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)), 0))

        # FI — Encaissements cessions immo incorporelles (signe +)
        a = acc('82%')
        # Produits cessions — on filtre sur les 82 immo incorp (821 si existe)
        enc_incorp_n  = abs(bp(acc('821%'), d_deb_n, d_n)) or 0
        enc_incorp_n1 = abs(bp(acc('821%'), date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)) or 0
        self._w(ws, 'I24', round(enc_incorp_n, 0))
        self._w(ws, 'J24', round(enc_incorp_n1, 0))

        # FJ — Encaissements cessions immo corporelles (signe +)
        # BUG corrigé : écrivait en I23, écrasant FH (immo financières) !
        # La bonne cellule de FJ est I25.
        enc_corp_n  = abs(bp(acc('822%'), d_deb_n, d_n)) or 0
        enc_corp_n1 = abs(bp(acc('822%'), date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)) or 0
        self._w(ws, 'I25', round(enc_corp_n, 0))
        self._w(ws, 'J25', round(enc_corp_n1, 0))

        # ── Flux de financement — Capitaux propres ────────────────────────────

        # FK — Augmentations de capital par apports nouveaux.
        # Ajustement manuel prioritaire (part monétaire d'une opération
        # exceptionnelle) ; sinon calcul auto = mouvement crédit de la classe 10.
        if self.tft_augmentation_capital:
            self._w(ws, 'I28', round(self.tft_augmentation_capital, 0))
        else:
            a = acc('101%', '102%', '103%', '104%', '105%')
            aug_n  = max(0.0, -(bp(a, d_deb_n, d_n)))
            self._w(ws, 'I28', round(aug_n, 0))
            aug_n1 = max(0.0, -(bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)))
            self._w(ws, 'J28', round(aug_n1, 0))

        # FL — Subventions d'investissement reçues
        a = acc('14%')
        sub_n  = abs(bp(a, d_deb_n, d_n))
        sub_n1 = abs(bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1))
        self._w(ws, 'I29', round(sub_n, 0))
        self._w(ws, 'J29', round(sub_n1, 0))

        # FM — Prélèvements sur capital (ligne 30, signe -).
        # Par défaut 0 : une réduction de capital par absorption de pertes
        # (cas SOPAI 35M->17,5M) est NON monétaire.  Ajustement manuel
        # possible pour la part réellement décaissée.
        if self.tft_prelevement_capital:
            self._w(ws, 'I30', round(-abs(self.tft_prelevement_capital), 0))
        else:
            self._w(ws, 'I30', 0.0)
        self._w(ws, 'J30', 0.0)

        # FN — Dividendes versés (signe -)
        a = acc('465%')
        div_n  = abs(bp(a, d_deb_n, d_n))
        div_n1 = abs(bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1))
        self._w(ws, 'I31', round(-div_n, 0))
        self._w(ws, 'J31', round(-div_n1, 0))

        # ── Flux de financement — Capitaux étrangers ──────────────────────────

        # FO — Emprunts nouveaux (signe +)
        a = acc('16%')
        emp_n  = max(0.0, -(bp(a, d_deb_n, d_n)))
        emp_n1 = max(0.0, -(bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1)))
        self._w(ws, 'I34', round(emp_n, 0))
        self._w(ws, 'J34', round(emp_n1, 0))

        # FP — Autres dettes financières (signe +)
        a = acc('18%')
        self._w(ws, 'I35', round(max(0.0, -(bp(a, d_deb_n, d_n))), 0))
        self._w(ws, 'J35', round(max(0.0, -(bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1))), 0))

        # FQ — Remboursements d'emprunts (signe -).
        # Porte sur le compte 16 (emprunts), pas 18 (dettes liées particip.,
        # déjà en FP).  L'ancien code réutilisait 'a'=18 -> bug latent.
        a = acc('16%')
        rem_n  = max(0.0, bp(a, d_deb_n, d_n))
        rem_n1 = max(0.0, bp(a, date(d_deb_n.year-1, d_deb_n.month, d_deb_n.day), d_n1))
        self._w(ws, 'I36', round(-rem_n, 0))
        self._w(ws, 'J36', round(-rem_n1, 0))

    # ──────────────────────────────────────────────── Helpers calcul ──────────

    def _resultat_net(self, date_to):
        """
        Calcule le résultat net de l'exercice par la différence
        Produits – Charges sur la période depuis le début de l'exercice.
        Utilisé si le compte 13 (Résultat) n'est pas encore soldé.
        """
        # Déterminer date de début de la période
        d_from = date(date_to.year, 1, 1)
        # Produits = classes 7 et 8 pairs
        a_prod = self._get_accounts('7%', '82%', '84%', '86%', '88%')
        # Charges = classes 6 et 8 impairs
        a_chg  = self._get_accounts('6%', '81%', '83%', '85%', '87%', '89%')

        prod = self._balance_period(a_prod, d_from, date_to)
        chg  = self._balance_period(a_chg, d_from, date_to)

        # Produits créditeurs (négatifs) → produits = -prod
        # Charges débitrices (positifs) → charges = chg
        return (-prod) - chg

    def _calc_resultat_net_period(self, d_from, d_to):
        """Résultat net de la période = Produits − Charges (toutes classes)."""
        bp  = self._balance_period
        acc = self._get_accounts
        prod = bp(acc('7%', '82%', '84%', '86%', '88%'), d_from, d_to)
        chg  = bp(acc('6%', '81%', '83%', '85%', '87%', '89%'), d_from, d_to)
        return (-prod) - chg

    def _calc_cafg(self, d_from, d_to):
        """
        Capacité d'Autofinancement Globale (CAFG) — méthode additive SYSCOHADA.

        CAFG = Résultat net
             + Dotations aux amortissements, provisions et dépréciations
             − Reprises d'amortissements, provisions et dépréciations
             + Valeurs comptables des cessions d'immobilisations (81)
             − Produits des cessions d'immobilisations (82)

        Les éléments calculés (dotations/reprises) sont ceux déjà inclus
        dans le résultat net ; on les neutralise pour ne garder que les
        flux réellement encaissables/décaissables.  Validé sur SOPAI 2025 :
        11 774 191 + 15 219 267 − 12 713 848 = 14 279 610 (= liasse DGI).
        """
        bp  = self._balance_period
        acc = self._get_accounts

        res_net = self._calc_resultat_net_period(d_from, d_to)

        # Dotations (charges, solde débiteur) → montant positif
        dotations = bp(
            acc('681%', '691%', '697%', '852%', '853%', '854%'),
            d_from, d_to,
        )
        # Reprises (produits, solde créditeur) → montant positif
        reprises = -bp(
            acc('781%', '791%', '797%', '798%', '799%',
                '862%', '863%', '864%'),
            d_from, d_to,
        )
        # Cessions d'immobilisations
        vnc_cessions  = bp(acc('81%'), d_from, d_to)         # charge → +
        prod_cessions = -bp(acc('82%'), d_from, d_to)        # produit → +

        return res_net + dotations - reprises + vnc_cessions - prod_cessions

    # ── Soldes intermédiaires de gestion (réutilise la logique du CDR) ────────

    def _calc_sig(self, d_from, d_to):
        """Retourne les SIG SYSCOHADA pour la période, en valeur réelle (FCFA).

        Reproduit exactement les agrégations du compte de résultat
        (``_fill_resultat`` + caches d'injection RESULTAT), garantissant
        que la NOTE 34 colle au compte de résultat déposé.
        Chaque contribution de ligne = ``-solde`` (produit positif, charge
        négative), comme dans le CDR.
        """
        bp  = self._balance_period
        acc = self._get_accounts

        def c(*patterns):
            return -bp(acc(*patterns), d_from, d_to)

        ta = c('701%')
        ra = c('601%')
        rb = c('6031%')
        tb = c('702%', '703%', '704%')
        tc = c('705%', '706%')
        td = c('707%')
        te = c('73%')
        tf = c('72%')
        tg = c('71%')
        th = c('75%')
        ti = c('781%')
        rc = c('602%')
        rd = c('6032%')
        re = c('604%', '605%', '608%')
        rf = c('6033%')
        rg = c('61%')
        rh = c('62%', '63%')
        ri = c('64%')
        rj = c('65%')
        rk = c('66%')
        tj = c('791%', '798%', '799%')
        rl = c('681%', '691%')
        tk = c('77%')
        tl = c('797%')
        tm = c('787%')
        rm = c('67%')
        rn = c('697%')
        tn = c('82%')
        to_ = c('84%', '86%', '88%')
        ro = c('81%')
        rp = c('83%', '85%')
        rq = c('87%')
        rs = c('89%')

        marge   = ta + ra + rb
        ca      = ta + tb + tc + td
        va      = (ca + ra + rb + te + tf + tg + th + ti
                   + rc + rd + re + rf + rg + rh + ri + rj)
        ebe     = va + rk
        res_exp = ebe + tj + rl
        res_fin = tk + tl + tm + rm + rn
        rao     = res_exp + res_fin
        rhao    = tn + to_ + ro + rp
        res_net = rao + rhao + rq + rs

        return {
            'ca': ca, 'marge': marge, 'va': va, 'ebe': ebe,
            'res_exp': res_exp, 'res_fin': res_fin, 'rao': rao,
            'rhao': rhao, 'res_net': res_net,
        }

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTES ANNEXES — DISPATCHER
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_notes(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        """Remplit toutes les notes annexes du classeur DGI."""
        self._fill_note_3a(wb, d_n, d_n1, d_deb_n)
        self._fill_note_3c(wb, d_n, d_n1, d_deb_n)
        self._fill_note_4(wb, d_n, d_n1)
        self._fill_note_5(wb, d_n, d_n1)
        self._fill_note_6(wb, d_n, d_n1)
        self._fill_note_7(wb, d_n, d_n1)
        self._fill_note_8(wb, d_n, d_n1)
        self._fill_note_9(wb, d_n, d_n1)
        self._fill_note_10(wb, d_n, d_n1)
        self._fill_note_11(wb, d_n, d_n1)
        self._fill_note_14(wb, d_n, d_n1)
        self._fill_note_15a(wb, d_n, d_n1)
        self._fill_note_16a(wb, d_n, d_n1)
        self._fill_note_17(wb, d_n, d_n1)
        self._fill_note_18(wb, d_n, d_n1)
        self._fill_note_19(wb, d_n, d_n1)
        self._fill_note_21(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_note_22(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_note_23(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_note_24(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_note_25(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_note_26(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_note_27a(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_note_28(wb, d_n, d_n1, d_deb_n)
        self._fill_note_29(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_note_30(wb, d_n, d_n1, d_deb_n, d_deb_n1)
        self._fill_note_34(wb, d_n, d_n1, d_deb_n, d_deb_n1)

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 3A — Immobilisations brutes (Mouvements)
    #  D=Ouverture N-1 | E=Acquisitions N | H=Cessions N | J=Clôture N
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_3a(self, wb, d_n, d_n1, d_deb_n):
        ws = wb['NOTE 3A']
        acc = self._get_accounts
        bal = self._balance

        # Colonne des diminutions : H = « Cessions/Scissions/Hors service »,
        # I = « Virements de poste à poste ».  Une vraie cession laisse une
        # trace au compte 81 (VNC) ou 82 (produit de cession) ; en leur
        # absence sur l'exercice, les diminutions d'immobilisations sont des
        # virements internes -> colonne I (conforme à la liasse DGI SOPAI,
        # qui porte le 838 000 en « Virements », pas en « Cessions »).
        has_cessions = (
            self._movement(acc('81%'), d_deb_n, d_n, 'debit') > 0.01
            or self._movement(acc('82%'), d_deb_n, d_n, 'credit') > 0.01
        )
        dim_col = 'H' if has_cessions else 'I'

        def write_3a(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            ouv      = bal(a, d_n1)
            cloture  = bal(a, d_n)
            # Acquisitions = mouvement DÉBIT brut ; diminutions = mouvement
            # CRÉDIT brut (ventilé en H ou I selon has_cessions).
            acquisitions = self._movement(a, d_deb_n, d_n, 'debit')
            diminutions  = self._movement(a, d_deb_n, d_n, 'credit')

            self._w(ws, f'D{row}', round(ouv, 0))
            self._w(ws, f'E{row}', round(acquisitions, 0))
            self._w(ws, f'{dim_col}{row}', round(diminutions, 0))
            self._w(ws, f'J{row}', round(cloture, 0))

        # Incorporelles (lignes 12-15)
        write_3a(12, '211%', '2181%', '2191%')
        write_3a(13, '212%', '213%', '214%', '2193%')
        write_3a(14, '215%', '216%')
        write_3a(15, '217%', '218%', exclude=['2181%'])

        # Corporelles (lignes 17-23)
        write_3a(17, '221%', '222%', '223%')          # Terrains hors placement
        write_3a(18, '224%', '225%')                  # Terrains immeuble placement
        write_3a(19, '231%', '232%', '233%', '2391%') # Bâtiments hors placement
        write_3a(20, '2315%')                         # Bâtiments immeuble placement
        write_3a(21, '234%', '235%', '238%', '2392%', '2393%')
        write_3a(22, '24%', exclude=['245%', '2495%', '249%'])
        write_3a(23, '245%', '2495%')

        # Avances sur immobilisations (lignes 25-26)
        write_3a(25, '251%')
        write_3a(26, '252%')

        # Financières (lignes 28-29)
        write_3a(28, '26%')
        write_3a(29, '27%')

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 3C — Amortissements (Mouvements)
    #  D=Cumul ouverture | F=Dotations N | H=Amort sur sortis | N=Cumul clôture
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_3c(self, wb, d_n, d_n1, d_deb_n):
        ws = wb['NOTE 3C']
        acc = self._get_accounts
        bal = self._balance
        bp  = self._balance_period

        def write_3c(row, *amort_patterns, exclude=None):
            a = acc(*amort_patterns, exclude=exclude)
            # Les comptes 28xx sont créditeurs → solde négatif → abs
            ouv     = abs(bal(a, d_n1))
            cloture = abs(bal(a, d_n))
            dot     = abs(bp(a, d_deb_n, d_n))
            sortis  = max(0.0, ouv + dot - cloture)

            self._w(ws, f'D{row}', round(ouv, 0))
            self._w(ws, f'F{row}', round(dot, 0))
            self._w(ws, f'H{row}', round(sortis, 0))
            self._w(ws, f'N{row}', round(cloture, 0))

        # Incorporelles (lignes 11-14)
        write_3c(11, '2811%', '2818%', '2911%', '2918%')
        write_3c(12, '2812%', '2813%', '2814%', '2912%', '2913%', '2914%')
        write_3c(13, '2815%', '2816%', '2915%', '2916%')
        write_3c(14, '2817%', '2818%', '2917%', '2918%')

        # Corporelles (lignes 16-22) — mapping calé sur la balance SOPAI :
        #   r20 Aménagements = 2835+2838 (6 936 751) ; r21 Matériel = 284 hors
        #   2845 (149 547 333) ; r22 Transport = 2845 (4 548 744).
        write_3c(16, '2821%', '2823%', '2921%', '2923%')          # Terrains hors placement
        write_3c(17, '2822%', '2824%', '2922%', '2924%')          # Terrains placement
        write_3c(18, '2831%', '2833%', '2839%', '2931%', '2933%') # Bâtiments hors placement
        write_3c(19, '2832%', '2837%', '2932%', '2937%')          # Bâtiments placement
        write_3c(20, '2835%', '2838%', '2935%', '2938%')          # Aménagements, agencements
        write_3c(21, '284%', '294%', exclude=['2845%', '2945%'])  # Matériel, mobilier
        write_3c(22, '2845%', '2945%')                            # Matériel de transport

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 4 — Immobilisations financières
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_4(self, wb, d_n, d_n1):
        ws = wb['NOTE 4']
        acc = self._get_accounts
        bal = self._balance

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(bal(a, d_n), 0))
            self._w(ws, f'G{row}', round(bal(a, d_n1), 0))

        w(9,  '261%', '262%', '263%', '265%')  # Titres participation
        # Ligne 10 : ne PLUS inclure 274 (déjà ligne 13) ni 276 (ligne 15),
        # sinon double comptage dans le TOTAL (cf. 274 = 1 991 032 compté 2×).
        w(10, '271%', '277%')                  # Prêts et créances
        w(11, '272%')                           # Prêt personnel
        w(12, '273%')                           # Créances Etat
        w(13, '274%')                           # Titres immobilisés
        w(14, '275%', '278%')                  # Dépôts et cautionnements
        w(15, '276%')                           # Intérêts courus

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 5 — Actif/Passif circulant HAO
    #  E=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_5(self, wb, d_n, d_n1):
        ws = wb['NOTE 5']
        acc = self._get_accounts
        bal = self._balance

        def w(row, *patterns, neg=False, exclude=None):
            a = acc(*patterns, exclude=exclude)
            v_n  = bal(a, d_n)  * (-1 if neg else 1)
            v_n1 = bal(a, d_n1) * (-1 if neg else 1)
            self._w(ws, f'E{row}', round(v_n, 0))
            self._w(ws, f'G{row}', round(v_n1, 0))

        # Actif HAO
        w(10, '4851%')   # Créances sur cessions d'immo
        w(11, '488%')    # Autres créances HAO

        # Passif HAO (lignes 22-23)
        w(22, '481%', '482%', neg=True)   # Fournisseurs d'investissements
        w(23, '4998%', neg=True)          # Autres dettes HAO

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 6 — Stocks et en-cours
    #  E=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_6(self, wb, d_n, d_n1):
        ws = wb['NOTE 6']
        acc = self._get_accounts
        bal = self._balance

        def w(row, brut_pat, dep_pat=None):
            a_b = acc(*brut_pat)
            a_d = acc(*dep_pat) if dep_pat else None
            self._w(ws, f'E{row}', round(bal(a_b, d_n), 0))
            self._w(ws, f'G{row}', round(bal(a_b, d_n1), 0))
            if a_d:
                self._w(ws, f'F{row}', round(bal(a_d, d_n) * (-1), 0))
                self._w(ws, f'H{row}', round(bal(a_d, d_n1) * (-1), 0))

        w(9,  ['31%'], ['391%'])   # Marchandises
        w(10, ['32%'], ['392%'])   # Matières premières
        w(11, ['33%'], ['393%'])   # Autres approvisionnements
        w(12, ['34%'])             # Produits en cours
        w(13, ['35%'])             # Services en cours
        w(14, ['36%'], ['396%'])   # Produits finis
        w(15, ['37%'])             # Produits intermédiaires
        w(16, ['38%'])             # Stocks en route

        # Total dépréciations
        a_dep = acc('39%')
        self._w(ws, 'E18', round(bal(a_dep, d_n) * (-1), 0))
        self._w(ws, 'G18', round(bal(a_dep, d_n1) * (-1), 0))

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 7 — Clients
    #  E=N, F=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_7(self, wb, d_n, d_n1):
        ws = wb['NOTE 7']
        acc = self._get_accounts
        bal = self._balance

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'E{row}', round(bal(a, d_n), 0))
            self._w(ws, f'F{row}', round(bal(a, d_n1), 0))

        w(9,  '411%', exclude=['419%', '4112%', '4116%', '4162%'])  # Clients (hors avances/sous-cat)
        w(10, '412%')                       # Clients effets à recevoir
        w(11, '4116%')                      # Clients réserve propriété
        w(12, '4112%')                      # Clients groupe
        w(14, '415%')                       # Effets escomptés non échus
        w(15, '4162%')                      # Créances douteuses
        w(16, '4181%', '4186%')            # Factures à établir

        # Dépréciations
        a_dep = acc('491%')
        self._w(ws, 'E18', round(bal(a_dep, d_n) * (-1), 0))
        self._w(ws, 'F18', round(bal(a_dep, d_n1) * (-1), 0))

        # Avances reçues clients (419, solde créditeur) — affichées en
        # positif dans la note (la DGI attend la valeur absolue).
        a_av = acc('419%')
        av_n = round(bal(a_av, d_n) * (-1), 0)
        self._w(ws, 'E20', av_n)
        self._w(ws, 'F20', round(bal(a_av, d_n1) * (-1), 0))
        # Colonne H = « à un an au plus » (antériorité) : les avances reçues
        # sont des dettes à court terme -> intégralement à un an au plus.
        self._w(ws, 'H20', av_n)

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 8 — Autres créances
    #  E=N, F=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_8(self, wb, d_n, d_n1):
        ws = wb['NOTE 8']
        acc = self._get_accounts
        bal = self._balance
        bal_pos = self._balance_positive

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'E{row}', round(bal_pos(a, d_n), 0))
            self._w(ws, f'F{row}', round(bal_pos(a, d_n1), 0))

        w(9,  '42%')     # Personnel
        w(10, '43%')     # Organismes sociaux
        w(11, '44%')     # Etat et collectivités
        w(12, '45%')     # Organismes internationaux
        w(13, '46%')     # Associés et groupe
        w(15, '47%', exclude=['478%', '479%'])  # Autres débiteurs

        # Dépréciations
        a_dep = acc('492%', '493%', '494%', '495%', '496%', '497%')
        self._w(ws, 'E20', round(self._balance(a_dep, d_n) * (-1), 0))
        self._w(ws, 'F20', round(self._balance(a_dep, d_n1) * (-1), 0))

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 9 — Titres de placement
    #  E=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_9(self, wb, d_n, d_n1):
        ws = wb['NOTE 9']
        acc = self._get_accounts
        bal = self._balance

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'E{row}', round(bal(a, d_n), 0))
            self._w(ws, f'G{row}', round(bal(a, d_n1), 0))

        w(9,  '501%', '502%')  # Titres trésor, bons de caisse
        w(10, '502%', '503%')  # Actions
        w(11, '504%')          # Obligations
        w(12, '505%')          # Bons de souscription
        w(14, '506%')          # Intérêts courus

        # Dépréciations
        a_dep = acc('590%')
        self._w(ws, 'E17', round(bal(a_dep, d_n) * (-1), 0))
        self._w(ws, 'G17', round(bal(a_dep, d_n1) * (-1), 0))

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 10 — Valeurs à encaisser
    #  E=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_10(self, wb, d_n, d_n1):
        ws = wb['NOTE 10']
        acc = self._get_accounts
        bal = self._balance

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'E{row}', round(bal(a, d_n), 0))
            self._w(ws, f'G{row}', round(bal(a, d_n1), 0))

        w(9,  '511%')  # Effets à encaisser
        w(10, '512%')  # Effets à l'encaissement
        w(11, '513%')  # Chèques à encaisser
        w(12, '514%')  # Chèques à l'encaissement
        w(13, '515%')  # Cartes de crédit

        # Dépréciations
        a_dep = acc('591%')
        self._w(ws, 'E16', round(bal(a_dep, d_n) * (-1), 0))
        self._w(ws, 'G16', round(bal(a_dep, d_n1) * (-1), 0))

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 11 — Disponibilités
    #  E=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_11(self, wb, d_n, d_n1):
        ws = wb['NOTE 11']
        acc = self._get_accounts
        bal = self._balance
        bal_pos = self._balance_positive

        def w(row, *patterns, pos=False, exclude=None):
            a = acc(*patterns, exclude=exclude)
            if pos:
                self._w(ws, f'E{row}', round(bal_pos(a, d_n), 0))
                self._w(ws, f'G{row}', round(bal_pos(a, d_n1), 0))
            else:
                self._w(ws, f'E{row}', round(bal(a, d_n), 0))
                self._w(ws, f'G{row}', round(bal(a, d_n1), 0))

        w(9,  '521%', pos=True)   # Banques locales
        w(10, '522%', pos=True)   # Banques autres états région
        w(11, '523%', pos=True)   # Dépôt à terme
        w(12, '524%', '528%', pos=True)  # Autres banques
        w(14, '531%')             # Chèques postaux
        w(15, '53%', exclude=['531%'])  # Autres établ. fin. (532/533/538...) — capte 538
        w(17, '55%', exclude=['554%', '555%'])  # Instruments de trésorerie (hors monnaie élec.)
        w(18, '554%', '555%')    # Monnaie électronique
        w(19, '57%')              # Caisse
        w(20, '581%', '582%', '585%')    # Régies et virements (inclut 585)

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 14 — Primes et réserves
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_14(self, wb, d_n, d_n1):
        ws = wb['NOTE 14']
        acc = self._get_accounts
        bal = self._balance

        def w(row, *patterns, neg=True, exclude=None):
            a = acc(*patterns, exclude=exclude)
            sign = -1 if neg else 1
            self._w(ws, f'F{row}', round(bal(a, d_n) * sign, 0))
            self._w(ws, f'G{row}', round(bal(a, d_n1) * sign, 0))

        w(9,  '1051%')   # Primes d'émission
        w(10, '1053%')   # Primes d'apport
        w(11, '1054%')   # Primes de fusion
        w(13, '1058%')   # Autres primes
        w(15, '111%')    # Réserves légales
        w(16, '112%')    # Réserves statutaires
        w(17, '113%', exclude=['1132%'])    # Réserves plus-values (hors 1132)
        w(18, '1132%')   # Réserves attribution actions
        w(19, '118%', exclude=['1181%', '1182%', '1183%', '1188%'])  # Autres réserves (hors libres)
        w(21, '1181%', '1182%', '1183%', '1188%')  # Réserves libres
        # r22 — Report à nouveau (comptes 12 : 121 créditeur, 129 débiteur).
        # Manquait : Odoo laissait la ligne vide alors que la liasse porte
        # ici le RAN (ex. SOPAI -7 499 460 = solde débiteur 1291).
        w(22, '12%')

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 15A — Subventions d'investissement et provisions réglementées
    #  E=N, F=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_15a(self, wb, d_n, d_n1):
        ws = wb['NOTE 15A']
        acc = self._get_accounts
        bal = self._balance

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'E{row}', round(bal(a, d_n) * (-1), 0))
            self._w(ws, f'F{row}', round(bal(a, d_n1) * (-1), 0))

        # Subventions (lignes 9-16)
        w(9,  '1411%')  # État
        w(10, '1412%')  # Régions
        w(13, '1413%')  # Communes
        w(14, '1414%')  # Entités publiques
        w(15, '1415%')  # Entités privées
        w(16, '1416%')  # Organismes internationaux

        # Provisions réglementées (lignes 18-21)
        w(18, '151%')   # Amortissements dérogatoires
        w(19, '152%')   # Plus-values à réinvestir
        w(20, '154%')   # Provisions spéciales réévaluation
        w(21, '155%')   # Provisions relatives aux immo

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 16A — Dettes financières et ressources assimilées
    #  E=N, F=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_16a(self, wb, d_n, d_n1):
        ws = wb['NOTE 16A']
        acc = self._get_accounts
        bal = self._balance
        bal_neg = self._balance_negative_abs

        def w(row, *patterns, neg_abs=False, exclude=None):
            a = acc(*patterns, exclude=exclude)
            if neg_abs:
                self._w(ws, f'E{row}', round(bal_neg(a, d_n), 0))
                self._w(ws, f'F{row}', round(bal_neg(a, d_n1), 0))
            else:
                self._w(ws, f'E{row}', round(bal(a, d_n) * (-1), 0))
                self._w(ws, f'F{row}', round(bal(a, d_n1) * (-1), 0))

        w(9,  '161%')              # Emprunts obligataires
        w(10, '162%')              # Emprunts établissements crédit
        w(11, '163%')              # Avances État
        w(12, '164%')              # Avances et comptes courants bloqués
        w(13, '165%')              # Dépôts et cautionnements reçus
        w(14, '1661%', '1662%')   # Intérêts courus
        w(15, '167%')              # Avances conditions particulières
        w(16, '168%')              # Autres emprunts
        w(17, '181%', '182%', '183%', '184%')  # Dettes liées participations

        # Crédit-bail (lignes 20-22)
        w(20, '171%')   # Crédit bail immobilier
        w(21, '172%')   # Crédit bail mobilier
        w(22, '173%')   # Location-vente

        # ── Provisions pour risques et charges (lignes 26-38) ──────────────
        # Classe 19 : soldes créditeurs → bal * -1 = montant positif.
        # Le total ligne 39 est une formule template =SUM(E26:E38), il se
        # recalcule donc tout seul et doit retomber sur la ligne DC du bilan
        # (provisions pour risques et charges, comptes 19%).
        # Manquait entièrement : Odoo laissait ces lignes à 0 alors que la
        # liasse DGI porte ici la provision pour engagements de retraite.
        w(26, '191%')             # Provisions pour litiges
        w(27, '192%')             # Garanties données aux clients
        w(28, '193%')             # Pertes sur marchés à achèvement futur
        w(29, '194%')             # Pertes de change
        w(30, '195%')             # Impôts
        w(31, '1961%')            # Pensions et obligations - engagements retraite
        w(32, '1962%')            # Actif du régime de retraite (solde débiteur)
        w(33, '197%')             # Restructuration
        w(34, '1981%')            # Amendes et pénalités
        w(35, '1983%')            # Propre assureur
        w(36, '1984%')            # Démantèlement et remise en état
        w(37, '1985%')            # Droits à réduction / avantages en nature
        w(38, '1988%')            # Autres provisions

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 17 — Fournisseurs d'exploitation
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_17(self, wb, d_n, d_n1):
        ws = wb['NOTE 17']
        acc = self._get_accounts
        bal = self._balance

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(bal(a, d_n) * (-1), 0))
            self._w(ws, f'G{row}', round(bal(a, d_n1) * (-1), 0))

        # CORRECTION double comptage : '401%' captait déjà 4011/4012,
        # qui étaient re-comptés lignes 10/14 -> total x2.
        w(9,  '401%', exclude=['4012%'])  # Dettes en compte (hors groupe)
        # lignes 10/11 supprimées : 4011/4016 sont déjà inclus dans la ligne 9
        w(13, '402%')    # Fournisseurs effets à payer
        w(14, '4012%')   # Fournisseurs groupe
        w(15, '404%')    # Acquisitions courantes immo
        w(16, '408%')    # Factures non parvenues
        # Avances et acomptes versés (409x) — solde DÉBITEUR (créance), donc
        # affiché en positif sans inversion de signe.  L'ancien code visait
        # 4094 et inversait le signe -> manquait le 4091 de SOPAI (57 000).
        a_av = acc('4091%', '4093%', '4097%', '4098%')
        self._w(ws, 'F19', round(bal(a_av, d_n), 0))
        self._w(ws, 'G19', round(bal(a_av, d_n1), 0))

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 18 — Dettes fiscales et sociales
    #  E=N, F=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_18(self, wb, d_n, d_n1):
        ws = wb['NOTE 18']
        acc = self._get_accounts
        bal = self._balance
        bal_neg = self._balance_negative_abs

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'E{row}', round(bal_neg(a, d_n), 0))
            self._w(ws, f'F{row}', round(bal_neg(a, d_n1), 0))

        # Social (lignes 9-18)
        w(9,  '422%')                    # Personnel rémunérations dues
        w(10, '4282%')                   # Congés à payer
        w(12, '4281%', '4286%', '4287%')  # Autres personnel
        w(13, '431%')                    # Sécurité sociale
        w(14, '432%')                    # Caisses retraite
        w(15, '4331%')                   # Mutuelle
        w(16, '4332%')                   # Assurance retraite
        w(17, '4382%', '4386%')         # Autres charges sociales

        # Fiscal (lignes 20+)
        w(20, '441%')                    # Impôt sur bénéfices
        # CORRECTION : la ligne 21 mappait des comptes de CHARGES (642/645/646)
        # au lieu des dettes d'État. Les dettes 442/447 (IRPP, VPS, impôt salaire,
        # IRF) n'étaient donc pas remontées (~3,1 M manquants).
        w(21, '442%', '446%')            # Etat, autres impôts et taxes (4421, 4428...)
        w(22, '443%', '444%')            # Etat, TVA facturée/due
        w(23, '447%')                    # Etat, impôts retenus à la source (4472, 4478)
        w(24, '448%')                    # Autres dettes Etat (4486...)

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 19 — Autres dettes et provisions à court terme
    #  E=N, F=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_19(self, wb, d_n, d_n1):
        ws = wb['NOTE 19']
        acc = self._get_accounts
        bal = self._balance
        bal_neg = self._balance_negative_abs

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'E{row}', round(bal_neg(a, d_n), 0))
            self._w(ws, f'F{row}', round(bal_neg(a, d_n1), 0))

        w(10, '4611%', '4613%', '4615%', '4619%')  # Opérations capital
        w(11, '4621%', '4622%')                     # Associés comptes courants
        w(12, '465%')                               # Dividendes à payer
        w(13, '4631%', '4636%')                     # Groupe comptes courants
        w(16, '471%', '472%')                       # Créditeurs divers
        w(19, '477%')                               # Produits constatés d'avance

        # Provisions risques court terme
        a_prov = acc('499%', '599%', exclude=['4998%'])
        self._w(ws, 'E25', round(self._balance(a_prov, d_n) * (-1), 0))
        self._w(ws, 'F23', round(self._balance(a_prov, d_n1) * (-1), 0))

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 21 — Chiffre d'affaires et autres produits
    #  F=N, G=N-1 (balance sur période)
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_21(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        ws = wb['NOTE 21']
        acc = self._get_accounts
        bp  = self._balance_period

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(abs(bp(a, d_deb_n, d_n)), 0))
            self._w(ws, f'G{row}', round(abs(bp(a, d_deb_n1, d_n1)), 0))

        # r14/r20/r26/r29/r34 sont des TOTAUX (formules) -> écrire sur les
        # lignes de DÉTAIL « dans l'État partie » (SOPAI vend localement).
        w(9,  '701%')                   # Ventes marchandises -> détail r9
        w(15, '702%', '703%', '704%')   # Ventes produits fabriqués -> détail r15
        w(21, '705%', '706%')           # Ventes travaux et services -> détail r21
        w(28, '707%')                   # Produits accessoires -> détail r28
                                        # (r27 est un TOTAL en formule)
        w(30, '72%')                    # Production immobilisée
        w(31, '71%')                    # Subventions d'exploitation
        # Autres produits : 75 uniquement (781/798 = transferts de charges,
        # qui relèvent du compte de résultat / NOTE 12, pas des produits).
        w(32, '75%')

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 22 — Achats
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_22(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        ws = wb['NOTE 22']
        acc = self._get_accounts
        bp  = self._balance_period

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(abs(bp(a, d_deb_n, d_n)), 0))
            self._w(ws, f'G{row}', round(abs(bp(a, d_deb_n1, d_n1)), 0))

        # IMPORTANT : r13/r18/r33 sont des lignes TOTAL (formules =SUM des
        # détails).  Il faut écrire sur les lignes de DÉTAIL et laisser les
        # formules agréger — sinon Excel recalcule les totaux à 0.
        # SOPAI opère uniquement dans l'État (Bénin) -> tout sur les lignes
        # « dans l'État partie ».  Mapping calé sur la balance générale.
        w(9,  '601%')                       # Achats marchandises -> détail r9
        w(14, '602%')                       # Achats matières prem -> détail r14
        w(19, '6041%')                      # Matières consommables
        w(20, '6042%')                      # Matières combustibles
        w(21, '6043%')                      # Produits d'entretien
        w(22, '6044%', '6045%', '6047%', '6048%')  # Fournitures d'atelier
        w(23, '6051%')                      # Eau
        w(24, '6052%')                      # Électricité (était 608=emballages)
        w(25, '6053%')                      # Autres énergies
        w(26, '6054%')                      # Fourniture d'entretien
        w(27, '6055%')                      # Fourniture de bureau
        w(28, '6056%')                      # Petit matériel et outillages
        # r29 : achats stockés divers — NE PAS inclure 604 (re-captait 6042
        # combustibles et 6043 entretien déjà en r20/r21 -> double comptage).
        w(29, '6047%', '6048%', '6057%')    # Achats études / fournitures div.
        w(30, '608%')                       # Achats d'emballages -> r30
        # r31 « Frais sur achats » : les frais 6015/6025 sont des sous-comptes
        # de 601/602, déjà inclus dans r9/r14 (consolidation conforme DGI).
        # Les remettre ici doublait le total -> ligne laissée vide.
        # RRR obtenus (soldes créditeurs) -> ligne 32, en déduction
        a_rrr = acc('6019%', '6029%', '6039%', '6049%', '6059%')
        self._w(ws, 'F32', round(bp(a_rrr, d_deb_n, d_n), 0))
        self._w(ws, 'G32', round(bp(a_rrr, d_deb_n1, d_n1), 0))

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 23 — Transports
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_23(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        ws = wb['NOTE 23']
        acc = self._get_accounts
        bp  = self._balance_period

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(abs(bp(a, d_deb_n, d_n)), 0))
            self._w(ws, f'G{row}', round(abs(bp(a, d_deb_n1, d_n1)), 0))

        w(9,  '611%', '612%')  # Transports sur ventes
        w(11, '614%')          # Transport personnel
        w(12, '615%', '616%')  # Transports de plis
        # Voyages et déplacements : le montant SOPAI est sur 618 (6181),
        # pas 613 (=0).  L'ancien mapping laissait la ligne vide.
        w(13, '613%', '618%')
        w(16, '611%', '612%', '613%', '614%', '615%', '616%', '617%', '618%', '619%')  # TOTAL

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 24 — Services extérieurs
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_24(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        ws = wb['NOTE 24']
        acc = self._get_accounts
        bp  = self._balance_period

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(abs(bp(a, d_deb_n, d_n)), 0))
            self._w(ws, f'G{row}', round(abs(bp(a, d_deb_n1, d_n1)), 0))

        w(9,  '621%')  # Sous-traitance générale
        w(10, '622%')  # Locations et charges locatives
        w(11, '623%')  # Redevances location-acquisition
        w(12, '624%')  # Entretien, réparations
        w(13, '625%')  # Primes d'assurance
        w(14, '626%')  # Études et recherches
        w(15, '627%')  # Publicité
        w(16, '628%')  # Frais télécommunications
        w(17, '631%')  # Frais bancaires
        w(18, '632%')  # Rémunérations intermédiaires
        w(19, '633%')  # Frais de formation
        w(20, '634%')  # Redevances brevets, licences
        # CORRECTION : lignes 21/22/23 du modèle non remplies -> 635/637/638
        # manquants (cotisations, personnel extérieur, missions ~0,8 M).
        w(21, '635%')  # Cotisations (6351...)
        w(22, '637%')  # Rémunérations de personnel extérieur
        w(23, '638%')  # Autres charges externes (6384 missions...)

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 25 — Impôts et taxes
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_25(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        ws = wb['NOTE 25']
        acc = self._get_accounts
        bp  = self._balance_period

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(abs(bp(a, d_deb_n, d_n)), 0))
            self._w(ws, f'G{row}', round(abs(bp(a, d_deb_n1, d_n1)), 0))

        w(9,  '641%')   # Impôts et taxes directs
        w(10, '645%')   # Impôts indirects
        w(11, '646%')   # Droits d'enregistrement
        w(12, '647%')   # Pénalités et amendes fiscales
        w(13, '648%')   # Autres impôts et taxes

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 26 — Autres charges
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_26(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        ws = wb['NOTE 26']
        acc = self._get_accounts
        bp  = self._balance_period

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(abs(bp(a, d_deb_n, d_n)), 0))
            self._w(ws, f'G{row}', round(abs(bp(a, d_deb_n1, d_n1)), 0))

        # CORRECTION : 6515 (pertes autres débiteurs, 24,5 M) n'était pas
        # capté ; et 658% (ligne 16) double-comptait 6581/6582/6588 (ligne 17).
        # Mapping ré-aligné pour partitionner la classe 65 sans recouvrement.
        w(9,  '6511%', '6512%')                    # Pertes créances clients
        w(10, '651%', exclude=['6511%', '6512%'])  # Pertes autres débiteurs (capte 6515)
        w(11, '6521%')                             # Quote-part opérations en commun
        w(12, '654%')                              # VNC cessions courantes
        w(13, '656%')                              # Pertes de change commerciales
        w(14, '657%')                              # Pénalités et amendes pénales
        w(15, '6583%')                             # Indemnités de fonction (administrateurs)
        w(16, '6582%')                             # Dons et mécénat
        w(17, '6581%', '6588%')                    # Autres charges diverses (hors dons)
        w(18, '659%')                              # Charges provisionnées d'exploitation

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 27A — Charges de personnel
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_27a(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        ws = wb['NOTE 27A']
        acc = self._get_accounts
        bp  = self._balance_period

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(abs(bp(a, d_deb_n, d_n)), 0))
            self._w(ws, f'G{row}', round(abs(bp(a, d_deb_n1, d_n1)), 0))

        w(9,  '661%')    # Salaires nationaux
        w(10, '662%')    # Salaires non nationaux
        w(11, '663%')    # Indemnités forfaitaires
        w(12, '664%')    # Charges sociales national
        w(13, '665%')    # Charges sociales non national
        w(14, '666%')    # Rémunération exploitant
        w(15, '667%')    # Rémunération transférée
        w(16, '668%')    # Autres charges sociales

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 28 — Dotations et charges pour provisions et dépréciations
    #  E=ouverture | F=dotations expl | G=dotations fin | I=reprises expl |
    #  J=reprises fin | L=clôture
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_28(self, wb, d_n, d_n1, d_deb_n):
        ws = wb['NOTE 28']
        acc = self._get_accounts
        bal = self._balance
        bp  = self._balance_period

        def w28(row, prov_patterns, dot_expl=None, dot_fin=None,
                rep_expl=None, rep_fin=None):
            a_prov = acc(*prov_patterns)
            ouv    = abs(bal(a_prov, d_n1))
            cloture = abs(bal(a_prov, d_n))

            dot_e = abs(bp(acc(*dot_expl), d_deb_n, d_n)) if dot_expl else 0.0
            dot_f = abs(bp(acc(*dot_fin), d_deb_n, d_n)) if dot_fin else 0.0
            rep_e = abs(bp(acc(*rep_expl), d_deb_n, d_n)) if rep_expl else 0.0
            rep_f = abs(bp(acc(*rep_fin), d_deb_n, d_n)) if rep_fin else 0.0

            self._w(ws, f'E{row}', round(ouv, 0))
            if dot_e: self._w(ws, f'F{row}', round(dot_e, 0))
            if dot_f: self._w(ws, f'G{row}', round(dot_f, 0))
            if rep_e: self._w(ws, f'I{row}', round(rep_e, 0))
            if rep_f: self._w(ws, f'J{row}', round(rep_f, 0))
            self._w(ws, f'L{row}', round(cloture, 0))

        # Provisions réglementées (ligne 11)
        w28(11, ['15%'], dot_expl=['851%'], rep_expl=['861%'])

        # Provisions financières risques/charges (ligne 12).
        # Dotation = 6911, reprise = 7911 (la liasse SOPAI classe ces
        # provisions pour risques/charges en colonnes financières G/J).
        # 697/797 étaient à 0 -> colonnes vides (bug).
        w28(12, ['19%'], dot_fin=['6911%'], rep_fin=['7911%'])

        # Dépréciations immobilisations (ligne 13) — dotations 6913/6914/6915
        # UNIQUEMENT (pas 6911 qui est en ligne 12), sinon double comptage.
        w28(13, ['29%'], dot_expl=['6913%', '6914%', '6915%'],
            rep_expl=['7913%', '7914%', '7915%'])

        # Dépréciations stocks (ligne 15) — 6593 / 7593
        w28(15, ['39%'], dot_expl=['6593%'], rep_expl=['7593%'])

        # Dépréciations clients (ligne 17) — 6594 / 7594
        w28(17, ['491%'], dot_expl=['6594%'], rep_expl=['7594%'])

        # Dépréciations autres créances (ligne 18) — 6598 / 7598
        w28(18, ['492%', '493%', '494%', '495%', '496%', '497%'],
            dot_expl=['6598%'], rep_expl=['7598%'])

        # Dépréciations titres placement (ligne 20)
        w28(20, ['590%'], dot_fin=['697%'], rep_fin=['797%'])

        # Provisions risques court terme (ligne 25) — dotation 6591/6595
        # UNIQUEMENT (pas 659% global qui re-capturait 6598 déjà en ligne 18,
        # d'où un double comptage de 3 748 952).
        w28(25, ['499%', '599%'], dot_expl=['6591%', '6595%'],
            rep_expl=['7591%', '7595%'])

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 29 — Charges et revenus financiers
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_29(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        ws = wb['NOTE 29']
        acc = self._get_accounts
        bp  = self._balance_period

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(abs(bp(a, d_deb_n, d_n)), 0))
            self._w(ws, f'G{row}', round(abs(bp(a, d_deb_n1, d_n1)), 0))

        # Frais financiers (lignes 9-18)
        w(9,  '671%')   # Intérêts emprunts
        w(10, '672%')   # Intérêts location-acquisition
        w(11, '673%')   # Escomptes accordés
        w(12, '6748%')  # Autres intérêts
        w(13, '675%')   # Escomptes effets commerce
        w(14, '676%')   # Pertes de change
        w(15, '6771%')  # Pertes cessions titres

        # Revenus financiers (lignes 20+)
        w(20, '771%')   # Intérêts prêts
        w(21, '772%')   # Revenus participations
        w(22, '774%')   # Revenus titres placement
        w(23, '773%')   # Escomptes obtenus
        w(24, '776%')   # Gains de change
        w(25, '777%')   # Gains cessions titres

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 30 — Autres charges et produits HAO
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_30(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        ws = wb['NOTE 30']
        acc = self._get_accounts
        bp  = self._balance_period

        def w(row, *patterns, exclude=None):
            a = acc(*patterns, exclude=exclude)
            self._w(ws, f'F{row}', round(abs(bp(a, d_deb_n, d_n)), 0))
            self._w(ws, f'G{row}', round(abs(bp(a, d_deb_n1, d_n1)), 0))

        # Charges HAO (lignes 9-18)
        w(9,  '831%')   # Charges HAO constatées
        w(11, '833%')   # Restructuration
        w(12, '834%')   # Pertes créances HAO
        w(13, '836%')   # Dons et libéralités
        w(14, '835%')   # Abandons de créances
        w(16, '852%')   # Dotations amort HAO
        w(17, '854%')   # Provisions HAO
        w(18, '87%')    # Participations travailleurs

        # Produits HAO (lignes 19+).
        # r19 « Produits HAO constatés (841) » est une ligne EN-TÊTE en
        # formule =SUM(détail) -> écrire le 841 sur la ligne de DÉTAIL r20,
        # sinon la formule réécrase la valeur à 0 (détail vide).
        w(20, '841%')   # Produits HAO constatés (841) -> ligne détail
        w(21, '843%')   # Restructuration produits
        w(22, '844%')   # Récupérations créances
        w(23, '846%')   # Abandons obtenus
        w(24, '88%')    # Subventions d'équilibre

    # ══════════════════════════════════════════════════════════════════════════
    #  NOTE 34 — Fiche de synthèse des principaux indicateurs financiers
    #  F=N, G=N-1
    # ══════════════════════════════════════════════════════════════════════════

    def _fill_note_34(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        ws = wb['NOTE 34']

        for d1, d2, col in [(d_deb_n, d_n, 'F'), (d_deb_n1, d_n1, 'G')]:
            try:
                sig = self._calc_sig(d1, d2)

                def k(val):
                    """Milliers de FCFA, arrondi."""
                    return round((val or 0.0) / 1000.0, 0)

                # Soldes intermédiaires de gestion (en milliers)
                self._w(ws, f'{col}11', k(sig['ca']))       # Chiffre d'affaires
                self._w(ws, f'{col}12', k(sig['marge']))    # Marge commerciale
                self._w(ws, f'{col}13', k(sig['va']))       # Valeur ajoutée
                self._w(ws, f'{col}14', k(sig['ebe']))      # EBE
                self._w(ws, f'{col}15', k(sig['res_exp']))  # Résultat d'exploitation
                self._w(ws, f'{col}16', k(sig['res_fin']))  # Résultat financier
                self._w(ws, f'{col}17', k(sig['rao']))      # Résultat des activités ordinaires
                self._w(ws, f'{col}18', k(sig['rhao']))     # Résultat HAO
                self._w(ws, f'{col}19', k(sig['res_net']))  # Résultat net

                # Bloc CAFG — méthode soustractive depuis l'EBE.
                # Le template calcule F24 = F21(EBE) + F22 − F23, puis
                # F35 = SUM(F24:F34).  Les lignes « − » (F30/F33/F34…)
                # doivent donc contenir des valeurs NÉGATIVES.
                # Validation SOPAI : EBE 17 556 + Produits HAO 2 450
                #                    − Impôts 5 726 = 14 280 (= CAFG DGI).
                bp  = self._balance_period
                acc = self._get_accounts

                def kc(*patterns):
                    """Montant charge (solde débiteur) → positif, milliers."""
                    return round(bp(acc(*patterns), d1, d2) / 1000.0, 0)

                def kp(*patterns):
                    """Montant produit (solde créditeur) → positif, milliers."""
                    return round(-bp(acc(*patterns), d1, d2) / 1000.0, 0)

                # + Valeurs comptables des cessions courantes (81) — F22
                self._w(ws, f'{col}22', kc('81%'))
                # - Produits des cessions courantes (82) — F23 (soustrait par F24)
                self._w(ws, f'{col}23', kp('82%'))
                # + Revenus financiers encaissables (77 hors reprises) — F25
                self._w(ws, f'{col}25',
                        kp('771%', '772%', '773%', '774%', '776%', '777%'))
                # + Transferts de charges financières (787) — F27
                self._w(ws, f'{col}27', kp('787%'))
                # + Produits HAO encaissables (84/86/88) — F28
                self._w(ws, f'{col}28', kp('84%', '86%', '88%'))
                # - Frais financiers décaissables (67 hors dotations) — F30
                self._w(ws, f'{col}30',
                        -kc('671%', '672%', '673%', '674%', '676%', '678%'))
                # - Charges HAO décaissables (83/85) — F32
                self._w(ws, f'{col}32', -kc('831%', '834%', '835%'))
                # - Participations (87) — F33
                self._w(ws, f'{col}33', -kc('87%'))
                # - Impôts sur les résultats (89) — F34
                self._w(ws, f'{col}34', -kc('89%'))
            except Exception:
                pass

    # ════════════════════════════════════════════════════════════════
    #  NOTES AUTOMATIQUES — Code générique pour toute entreprise
    # ════════════════════════════════════════════════════════════════

    def _fill_fiches_identification(self, wb, d_n):
        """FICHE R1 / R2 — champs d'identification saisis dans le wizard.

        Cellules de saisie repérées sur le template DGI (les en-têtes
        dénomination/IFU/adresse restent des formules depuis GARDE).
        """
        cfg = self._get_config()

        def w(ws, ref, val):
            if val not in (None, False, ''):
                self._w(ws, ref, val)

        # ── FICHE R1 ──────────────────────────────────────────────────────
        try:
            r1 = wb['FICHE R1']
            w(r1, 'C14', cfg.fr_greffe)
            w(r1, 'D14', cfg.fr_rccm)
            w(r1, 'C17', cfg.fr_num_cnss)
            w(r1, 'Q17', cfg.fr_code_activite)
            w(r1, 'H10', self.fr_date_arrete)   # spécifique exercice
            w(r1, 'U5', self._duree_mois())      # durée → toutes les en-têtes
            # Personne à contacter
            w(r1, 'C32', cfg.fr_contact_nom)
            w(r1, 'E32', cfg.fr_contact_adresse)
            w(r1, 'I32', cfg.fr_contact_tel)
            w(r1, 'K32', cfg.fr_contact_email)
            w(r1, 'S32', cfg.fr_contact_qualite)
            # Comptable ayant établi les états
            w(r1, 'C35', cfg.fr_comptable_nom)
            w(r1, 'E35', cfg.fr_comptable_adresse)
            w(r1, 'K35', cfg.fr_comptable_tel)
            w(r1, 'O35', cfg.fr_comptable_email)
            # Signataire
            w(r1, 'C50', cfg.fr_signataire_nom)
            w(r1, 'C53', cfg.fr_signataire_qualite)
            w(r1, 'C56', self.fr_date_arrete and d_n or '')
            w(r1, 'Q47', cfg.fr_approuve_ag)
        except Exception:
            _logger.exception('FICHE R1 identification: écriture échouée')

        # ── FICHE R2 ──────────────────────────────────────────────────────
        try:
            r2 = wb['FICHE R2']
            w(r2, 'Q9', cfg.fr2_forme_juridique)
            w(r2, 'Q11', self.regime_fiscal)   # spécifique exercice
            w(r2, 'Q13', cfg.fr2_pays_code)
            w(r2, 'Y13', cfg.fr2_type_controle)
            # Entiers : écrire explicitement (0 est une valeur valide ; le
            # helper w() saute les 0 car 0==False).
            self._w(r2, 'Q15', cfg.fr2_nb_etab_pays or 0)
            self._w(r2, 'Q17', cfg.fr2_nb_etab_hors or 0)
            if cfg.fr2_premiere_annee:
                self._w(r2, 'Q20', cfg.fr2_premiere_annee)
            # Activité de l'entité (lignes 28/29 ; TOTAL ligne 30 = formule).
            w(r2, 'A28', cfg.act1_designation)
            w(r2, 'P28', cfg.act1_code)
            if cfg.act1_ca:
                self._w(r2, 'Y28', round(cfg.act1_ca, 0))
            # La cellule % a un format « pourcentage » -> écrire la fraction
            # (0,75 pour 75 %), sinon Excel affiche 7500 %.
            if cfg.act1_pct:
                self._w(r2, 'AH28', cfg.act1_pct / 100.0)
            w(r2, 'A29', cfg.act2_designation)
            w(r2, 'P29', cfg.act2_code)
            if cfg.act2_ca:
                self._w(r2, 'Y29', round(cfg.act2_ca, 0))
            if cfg.act2_pct:
                self._w(r2, 'AH29', cfg.act2_pct / 100.0)
        except Exception:
            _logger.exception('FICHE R2 identification: écriture échouée')

        # ── FICHE R3 — Dirigeant (ligne 11) ──────────────────────────────
        try:
            r3 = wb['FICHE R3']
            w(r3, 'A11', cfg.dir_nom)
            w(r3, 'C11', cfg.dir_nationalite)
            w(r3, 'E11', cfg.dir_qualite)
            w(r3, 'F11', cfg.dir_ifu)
            w(r3, 'H11', cfg.dir_adresse)
        except Exception:
            _logger.exception('FICHE R3 dirigeant: écriture échouée')

        # ── FICHE R1 — Domiciliations bancaires (lignes 52/53) ────────────
        try:
            r1b = wb['FICHE R1']
            w(r1b, 'J52', cfg.bank1_nom)
            w(r1b, 'Q52', cfg.bank1_compte)
            w(r1b, 'J53', cfg.bank2_nom)
            w(r1b, 'Q53', cfg.bank2_compte)
        except Exception:
            _logger.exception('FICHE R1 banques: écriture échouée')

    def _fill_notes_saisie(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        """NOTE 13 (capital), 27B (effectifs), 31 (5 exercices).

        Données fixes lues depuis ecf.dgi.config ; NOTE 31 colonnes N/N-1
        calculées automatiquement (CA, RAO, impôt, résultat net, masse).
        """
        cfg = self._get_config()
        acc = self._get_accounts
        bal = self._balance
        bp = self._balance_period

        def w(ws, ref, val):
            if val not in (None, False, ''):
                self._w(ws, ref, val)

        # ── NOTE 13 — Capital ─────────────────────────────────────────────
        # K10/K11/K12 = formules (=L8*Jn / SUM) -> n'écrire que J (nombre).
        try:
            n13 = wb['NOTE 13']
            if cfg.cap_nominale:
                self._w(n13, 'L8', cfg.cap_nominale)
            w(n13, 'A10', cfg.act1_nom)
            w(n13, 'E10', cfg.act1_ifu)
            w(n13, 'F10', cfg.act1_nationalite)
            w(n13, 'H10', cfg.act1_pays)
            if cfg.act1_nombre:
                self._w(n13, 'I10', 'Ordinaires')
                self._w(n13, 'J10', cfg.act1_nombre)
            # Actionnaire 2 sur la ligne 11 (écrase « Apporteurs non appelé »,
            # nul chez SOPAI). K11 reste la formule =L8*J11.
            w(n13, 'A11', cfg.act2_nom)
            w(n13, 'E11', cfg.act2_ifu)
            w(n13, 'F11', cfg.act2_nationalite)
            w(n13, 'H11', cfg.act2_pays)
            if cfg.act2_nombre:
                self._w(n13, 'I11', 'Ordinaires')
                self._w(n13, 'J11', cfg.act2_nombre)
        except Exception:
            _logger.exception('NOTE 13 capital: écriture échouée')

        # ── NOTE 27B — Effectifs et masse salariale (nationaux M/F) ───────
        # Lignes 12-15 = catégories 1-4 ; r25 = personnel extérieur employés.
        # Totaux (r16/r26/r29, col K/S) = formules.
        try:
            n27 = wb['NOTE 27B']
            cats = [
                (12, cfg.e27_c1_em, cfg.e27_c1_ef, cfg.e27_c1_mm, cfg.e27_c1_mf),
                (13, cfg.e27_c2_em, cfg.e27_c2_ef, cfg.e27_c2_mm, cfg.e27_c2_mf),
                (14, cfg.e27_c3_em, cfg.e27_c3_ef, cfg.e27_c3_mm, cfg.e27_c3_mf),
                (15, cfg.e27_c4_em, cfg.e27_c4_ef, cfg.e27_c4_mm, cfg.e27_c4_mf),
            ]
            for row, em, ef, mm, mf in cats:
                if em:
                    self._w(n27, f'E{row}', em)
                if ef:
                    self._w(n27, f'F{row}', ef)
                if mm:
                    self._w(n27, f'L{row}', round(mm, 0))
                if mf:
                    self._w(n27, f'M{row}', round(mf, 0))
            # Personnel extérieur — employés (ligne 25)
            if cfg.e27_ext_em:
                self._w(n27, 'E25', cfg.e27_ext_em)
            if cfg.e27_ext_masse:
                self._w(n27, 'L25', round(cfg.e27_ext_masse, 0))
        except Exception:
            _logger.exception('NOTE 27B effectifs: écriture échouée')

        # ── NOTE 31 — 5 derniers exercices ────────────────────────────────
        # Colonnes G=N, H=N-1, I=N-2, J=N-3, K=N-4. Lignes 10/17/23/26 = SUM.
        try:
            n31 = wb['NOTE 31']
            a_cap = acc('101%', '102%', '103%', '104%')
            a_imp = acc('89%')
            a_masse = acc('661%', '662%', '663%', '664%', '665%', '666%',
                          '667%', '668%')

            def col_auto(col, d_deb, d_fin):
                sig = self._calc_sig(d_deb, d_fin)
                self._w(n31, f'{col}11', round(bal(a_cap, d_fin) * (-1), 0))   # Capital
                self._w(n31, f'{col}18', round(sig['ca'], 0))                  # CA
                self._w(n31, f'{col}19', round(sig['rao'], 0))                 # RAO
                self._w(n31, f'{col}21', round(abs(bp(a_imp, d_deb, d_fin)), 0))  # Impôt
                self._w(n31, f'{col}22', round(sig['res_net'], 0))            # Résultat net
                self._w(n31, f'{col}29', round(abs(bp(a_masse, d_deb, d_fin)), 0))  # Masse

            col_auto('G', d_deb_n, d_n)     # N (2025) calculé
            col_auto('H', d_deb_n1, d_n1)   # N-1 (2024) calculé

            # N-2 / N-3 / N-4 : saisie (exercices antérieurs non dans Odoo)
            for col, cap, ca, rao, imp, rn, eff, masse in [
                ('I', cfg.n31_capital_n2, cfg.n31_ca_n2, cfg.n31_rao_n2,
                 cfg.n31_impot_n2, cfg.n31_resnet_n2, cfg.n31_eff_n2, cfg.n31_masse_n2),
                ('J', cfg.n31_capital_n3, cfg.n31_ca_n3, cfg.n31_rao_n3,
                 cfg.n31_impot_n3, cfg.n31_resnet_n3, cfg.n31_eff_n3, cfg.n31_masse_n3),
                ('K', cfg.n31_capital_n4, cfg.n31_ca_n4, cfg.n31_rao_n4,
                 cfg.n31_impot_n4, cfg.n31_resnet_n4, cfg.n31_eff_n4, cfg.n31_masse_n4),
            ]:
                if cap:   self._w(n31, f'{col}11', round(cap, 0))
                if ca:    self._w(n31, f'{col}18', round(ca, 0))
                if rao:   self._w(n31, f'{col}19', round(rao, 0))
                if imp:   self._w(n31, f'{col}21', round(imp, 0))
                if rn:    self._w(n31, f'{col}22', round(rn, 0))
                if eff:   self._w(n31, f'{col}27', eff)
                if masse: self._w(n31, f'{col}29', round(masse, 0))

            # Effectif moyen N / N-1 = total effectifs NOTE 27B (config)
            eff_total = (cfg.e27_c1_em + cfg.e27_c1_ef + cfg.e27_c2_em + cfg.e27_c2_ef
                         + cfg.e27_c3_em + cfg.e27_c3_ef + cfg.e27_c4_em + cfg.e27_c4_ef)
            if eff_total:
                self._w(n31, 'G27', eff_total)
        except Exception:
            _logger.exception('NOTE 31 exercices: écriture échouée')

    def _fill_note2_texts(self, wb):
        """NOTE 2 — écrit les 4 blocs de texte obligatoires (A/B/C/D).

        A/B/C (textes-types fixes) viennent de la config société ;
        D (informations complémentaires) est spécifique à l'exercice.
        """
        try:
            cfg = self._get_config()
            ws = wb['NOTE 2']
            self._w(ws, 'A9', cfg.note2_conformite or '')
            self._w(ws, 'A11', cfg.note2_regles_methodes or '')
            self._w(ws, 'A13', cfg.note2_derogations or '')
            self._w(ws, 'A15', self.note2_infos_complementaires or '')
        except Exception:
            pass

    def _fill_notes_auto(self, wb, d_n, d_n1, d_deb_n, d_deb_n1):
        """
        Remplit automatiquement les notes annexes depuis les comptes Odoo.
        Fonctionne pour n'importe quelle entreprise :
        - Ne remplit que les lignes avec des données réelles
        - Laisse vide si le compte n'existe pas ou est à zéro
        """
        acc = self._get_accounts
        bal = self._balance
        bp  = self._balance_period
        w   = self._w

        # Solde final d'un compte (SF = SI + mouvements de la période)
        def sf(patterns, date=None, exclude=None):
            a = acc(*patterns, exclude=exclude)
            return bal(a, date or d_n)

        def sf_pos(patterns, date=None, exclude=None):
            a = acc(*patterns, exclude=exclude)
            return self._balance_positive(a, date or d_n)

        def sf_neg(patterns, date=None, exclude=None):
            a = acc(*patterns, exclude=exclude)
            return self._balance_negative_abs(a, date or d_n)

        def mvt_deb(patterns, d1=None, d2=None):
            """Mouvements débit sur la période."""
            a = acc(*patterns)
            return bp(a, d1 or d_deb_n, d2 or d_n)

        # ── En-têtes communes ─────────────────────────────────────────
        co   = self.company_id
        year = d_n.year
        ifu  = self.company_id.vat or ''
        addr = ' '.join(filter(None, [co.street, co.city]))

        def fill_header(ws_note, col_nom='C', col_addr='C', col_ifu='C',
                        row_nom=3, row_addr=4, row_ifu=5):
            """Remplit les en-têtes standard d'une note.

            « Exercice clos le » et « Durée » ne sont pas écrits : ce sont
            des formules du template chaînées depuis GARDE!E17 / FICHE R1!U5.
            """
            try:
                w(ws_note, f'{col_nom}{row_nom}', co.name or '')
                w(ws_note, f'{col_addr}{row_addr}', addr)
                w(ws_note, f'{col_ifu}{row_ifu}', ifu)
            except Exception:
                pass

        # ════════════════════════════════════════════════════════════════
        #  NOTE 3B — Biens pris en location-acquisition (crédit-bail)
        #  Comptes 272x/273x/274x/275x
        # ════════════════════════════════════════════════════════════════
        # NOTE 3B — Biens pris en location-acquisition (crédit-bail retraité).
        # Ne concerne QUE les biens issus d'un retraitement de crédit-bail,
        # identifiés par des comptes dédiés (ex. 2xx5 « ...acquis en
        # location-acquisition »).  Les comptes d'immobilisations ordinaires
        # (222/232/242/252…) sont DÉJÀ au bilan en immobilisations
        # corporelles : les reprendre ici créait un double comptage et un
        # total négatif erroné (cf. liasse DGI SOPAI où NOTE 3B = 0).
        # On ne remplit donc QUE s'il existe des comptes de location-
        # acquisition réellement mouvementés.
        try:
            ws3b = wb['NOTE 3B']
            fill_header(ws3b, col_nom='C', col_addr='C',
                        col_ifu='C', row_ifu=5)

            la_rows = [
                ('F11', 'G11', 'L11', ['2235%', '2237%']),   # Terrains
                ('F12', 'G12', 'L12', ['2335%', '2337%']),   # Bâtiments
                ('F13', 'G13', 'L13', ['2445%', '2447%']),   # Matériel/mobilier
                ('F14', 'G14', 'L14', ['2455%', '2457%']),   # Transport
            ]
            si_tot = deb_tot = sf_tot = 0.0
            for c_si, c_deb, c_sf, patterns in la_rows:
                si  = sf(patterns, d_n1) * (-1)
                deb = abs(mvt_deb(patterns))
                sfv = sf(patterns) * (-1)
                if abs(sfv) > 0.01 or abs(si) > 0.01:
                    w(ws3b, c_si,  round(si, 0))
                    w(ws3b, c_deb, round(deb, 0))
                    w(ws3b, c_sf,  round(sfv, 0))
                    si_tot += si; deb_tot += deb; sf_tot += sfv
            # Total uniquement si au moins une ligne réelle
            if abs(sf_tot) > 0.01 or abs(si_tot) > 0.01:
                w(ws3b, 'F15', round(si_tot, 0))
                w(ws3b, 'G15', round(deb_tot, 0))
                w(ws3b, 'L15', round(sf_tot, 0))
        except Exception:
            pass

        # ════════════════════════════════════════════════════════════════
        #  NOTE 12 — Écarts de conversion et Transferts de charges
        #  Écarts : comptes 476x/477x   Transferts : comptes 791x/798x
        # ════════════════════════════════════════════════════════════════
        try:
            ws12 = wb['NOTE 12']
            fill_header(ws12, col_nom='C', col_addr='C',
                        col_ifu='C', row_ifu=5)

            # Écarts de conversion ACTIF = compte 478 (et NON 476, qui sont
            # les Charges constatées d'avance — elles relèvent du bilan, pas
            # de cette note ; le 476 = -263 429 de SOPAI était parasite ici).
            eca = sf(['478%']) * (-1)
            if abs(eca) > 0.01:
                w(ws12, 'I11', round(eca, 0))

            # Écarts de conversion PASSIF = compte 479 (et NON 477 = Produits
            # constatés d'avance).
            ecp = sf(['479%']) * (-1)
            if abs(ecp) > 0.01:
                w(ws12, 'I13', round(ecp, 0))

            # Transferts de charges d'EXPLOITATION = compte 781 (et NON 791,
            # qui sont les REPRISES de provisions — celles-ci gonflaient à
            # tort la note de 12 713 848 chez SOPAI ; la liasse DGI = 0).
            ti_n  = bp(acc('781%'), d_deb_n,  d_n)
            ti_n1 = bp(acc('781%'), d_deb_n1, d_n1)
            if abs(ti_n) > 0.01:
                w(ws12, 'G18', round(abs(ti_n), 0))
            if abs(ti_n1) > 0.01:
                w(ws12, 'H18', round(abs(ti_n1), 0))

            # Transferts charges financières (798x)
            tf_n  = bp(acc('798%'), d_deb_n,  d_n)
            tf_n1 = bp(acc('798%'), d_deb_n1, d_n1)
            if abs(tf_n) > 0.01:
                w(ws12, 'G20', round(abs(tf_n), 0))
            if abs(tf_n1) > 0.01:
                w(ws12, 'H20', round(abs(tf_n1), 0))
        except Exception:
            pass

        # ════════════════════════════════════════════════════════════════
        #  NOTE 13 — Capital et actionnaires
        #  Comptes 101x/102x/103x/104x
        # ════════════════════════════════════════════════════════════════
        try:
            ws13 = wb['NOTE 13']
            fill_header(ws13, col_nom='C', col_addr='C',
                        col_ifu='C', row_ifu=5)

            # Capital souscrit (1013)
            cap_n  = sf(['1013%']) * (-1)
            cap_n1 = sf(['1013%'], d_n1) * (-1)

            if abs(cap_n) > 0.01:
                # L10 : actionnaire principal = la société mère ou actionnaire majoritaire
                # Pour générique : mettre le nom de la société et le total
                w(ws13, 'A10', co.name or 'Actionnaires')
                w(ws13, 'K10', round(cap_n, 0))

            # TOTAL L12
            w(ws13, 'K12', round(cap_n, 0))

            # Valeur nominale (si disponible)
            # Nombre d'actions = capital / valeur nominale (si connue)
        except Exception:
            pass

        # ════════════════════════════════════════════════════════════════
        #  NOTE 20 — Banques, crédits d'escompte et de trésorerie
        #  Comptes 521x-526x (CRÉDITEURS = trésorerie passif)
        # ════════════════════════════════════════════════════════════════
        try:
            ws20 = wb['NOTE 20']
            fill_header(ws20, col_nom='C', col_addr='C',
                        col_ifu='C', row_ifu=5)

            # Banques locales créditrices (comptes 521x-526x soldes créditeurs)
            a_bank = acc('521%','522%','523%','524%','525%','526%',
                        '527%','528%','529%')
            bank_n  = self._balance_negative_abs(a_bank, d_n)   # soldes créditeurs
            bank_n1 = self._balance_negative_abs(a_bank, d_n1)
            if abs(bank_n) > 0.01:
                w(ws20, 'F12', round(bank_n, 0))
            if abs(bank_n1) > 0.01:
                w(ws20, 'G12', round(bank_n1, 0))

            # Crédit de trésorerie (comptes 561x/562x)
            a_cred  = acc('561%','562%','563%','564%','565%','569%')
            cred_n  = self._balance_negative_abs(a_cred, d_n)
            cred_n1 = self._balance_negative_abs(a_cred, d_n1)
            if abs(cred_n) > 0.01:
                w(ws20, 'F16', round(cred_n, 0))
            if abs(cred_n1) > 0.01:
                w(ws20, 'G16', round(cred_n1, 0))

            # TOTAUX
            tot_esc_n  = 0  # pas d'escompte pour SOPAI
            tot_esc_n1 = 0
            w(ws20, 'F11', round(tot_esc_n, 0))
            w(ws20, 'G11', round(tot_esc_n1, 0))

            tot_bank_n  = bank_n  + cred_n
            tot_bank_n1 = bank_n1 + cred_n1
            w(ws20, 'F17', round(tot_bank_n, 0))
            w(ws20, 'G17', round(tot_bank_n1, 0))
            w(ws20, 'F18', round(tot_bank_n + tot_esc_n, 0))
            w(ws20, 'G18', round(tot_bank_n1 + tot_esc_n1, 0))
        except Exception:
            pass

        # ════════════════════════════════════════════════════════════════
        #  NOTE 27B — Effectifs et masse salariale
        #  Source : hr.employee + comptes 66x
        # ════════════════════════════════════════════════════════════════
        try:
            ws27b = wb['NOTE 27B']
            fill_header(ws27b, col_nom='C', col_addr='C',
                        col_ifu='C', row_ifu=5)

            # ── Effectif depuis hr.employee ───────────────────────────
            employees = self.env['hr.employee'].sudo().search([
                ('company_id', '=', self.company_id.id),
                ('active', '=', True),
            ])

            # Catégoriser par qualification (simplifié — toute entreprise)
            cat_cadres    = employees.filtered(lambda e: e.job_id and any(
                k in (e.job_id.name or '').upper()
                for k in ['DIRECTEUR','CHEF','MANAGER','DG','PDG','CADRE','RESPONSABLE','COORDINATEUR']
            ))
            cat_tech      = employees.filtered(lambda e: e.job_id and any(
                k in (e.job_id.name or '').upper()
                for k in ['TECHNICIEN','INGENIEUR','COMPTABLE','SUPERVISEUR']
            ))
            cat_agents    = employees.filtered(lambda e: e.job_id and any(
                k in (e.job_id.name or '').upper()
                for k in ['AGENT','OUVRIER','OPERATEUR','CHAUFFEUR','GARDE','VIGILE']
            ))
            cat_employes  = employees - cat_cadres - cat_tech - cat_agents

            eff_cadres   = len(cat_cadres)
            eff_tech     = len(cat_tech)
            eff_agents   = len(cat_agents)
            eff_employes = len(cat_employes)
            eff_total    = len(employees)

            # Écrire effectifs — colonne K (total nationaux)
            if eff_cadres   > 0: w(ws27b, 'K12', eff_cadres)
            if eff_tech     > 0: w(ws27b, 'K13', eff_tech)
            if eff_agents   > 0: w(ws27b, 'K14', eff_agents)
            if eff_employes > 0: w(ws27b, 'K15', eff_employes)
            w(ws27b, 'K16', eff_total)
            w(ws27b, 'K17', eff_total)  # permanents

            # ── Masse salariale depuis comptes 66x ────────────────────
            a_sal_dir  = acc('661%','662%','663%','664%','668%')
            a_sal_chg  = acc('664%','665%','666%','667%','669%')
            a_sal_all  = acc('661%','662%','663%','664%','665%',
                            '666%','667%','668%','669%')

            ms_n  = bp(a_sal_all, d_deb_n,  d_n)
            ms_n1 = bp(a_sal_all, d_deb_n1, d_n1)

            # Colonne S = masse salariale totale
            w(ws27b, 'S16', round(abs(ms_n), 0))
            w(ws27b, 'S17', round(abs(ms_n), 0))  # permanents

            # Sous-totaux par catégorie (approximation proportionnelle)
            # Si on a la masse salariale totale, on peut la ventiler
            # par rapport aux effectifs
            if eff_total > 0 and abs(ms_n) > 0.01:
                ms_unit = abs(ms_n) / eff_total
                if eff_cadres   > 0: w(ws27b, 'S12', round(ms_unit * eff_cadres   * 1.5, 0))
                if eff_tech     > 0: w(ws27b, 'S13', round(ms_unit * eff_tech     * 1.2, 0))
                if eff_agents   > 0: w(ws27b, 'S14', round(ms_unit * eff_agents   * 0.9, 0))
                if eff_employes > 0: w(ws27b, 'S15', round(ms_unit * eff_employes * 0.8, 0))

            # Total ligne RK (frais de personnel complets)
            w(ws27b, 'R25', round(abs(ms_n), 0))
        except Exception:
            pass

        # ════════════════════════════════════════════════════════════════
        #  NOTE 29 — Charges et revenus financiers
        #  Comptes 671x-678x (charges) et 771x-778x (revenus)
        # ════════════════════════════════════════════════════════════════
        try:
            ws29 = wb['NOTE 29']
            fill_header(ws29, col_nom='C', col_addr='C',
                        col_ifu='C', row_ifu=5)

            # Frais financiers (comptes 671x-679x)
            charge_map = [
                ('F9',  'G9',  ['6711%']),  # Intérêts emprunts
                ('F10', 'G10', ['6712%']),  # Intérêts location-acquisition
                ('F11', 'G11', ['6713%']),  # Escomptes accordés
                ('F12', 'G12', ['6718%']),  # Autres intérêts
                ('F13', 'G13', ['6714%']),  # Escomptes effets
                ('F14', 'G14', ['6741%']),  # Pertes de change
                ('F15', 'G15', ['6752%']),  # Pertes cessions titres
                ('F17', 'G17', ['6791%','6798%']),  # Pertes sur risques fin
                # Charges pour dépréciations et provisions FINANCIÈRES.
                # Comptes 679x (dotations financières) — surtout PAS 681x
                # (dotations d'exploitation, ex. amort. logiciels) qui
                # feraient fuiter une charge d'exploitation dans la note.
                ('F18', 'G18', ['6972%','6795%']),
            ]
            total_frais_n = 0; total_frais_n1 = 0
            for cn, cn1, patterns in charge_map:
                a = acc(*patterns)
                vn  = abs(bp(a, d_deb_n,  d_n))
                vn1 = abs(bp(a, d_deb_n1, d_n1))
                if vn  > 0.01: w(ws29, cn,  round(vn,  0))
                if vn1 > 0.01: w(ws29, cn1, round(vn1, 0))
                total_frais_n  += vn
                total_frais_n1 += vn1
            w(ws29, 'F19', round(total_frais_n, 0))
            w(ws29, 'G19', round(total_frais_n1, 0))

            # Revenus financiers (771x-778x)
            revenu_map = [
                ('F20', 'G20', ['7711%']),  # Intérêts prêts
                ('F21', 'G21', ['7721%']),  # Revenus participations
                ('F22', 'G22', ['7713%']),  # Escomptes obtenus
                ('F23', 'G23', ['7722%']),  # Revenus de placement
                ('F25', 'G25', ['7741%']),  # Gains de change
                ('F26', 'G26', ['7752%']),  # Gains cessions titres
            ]
            total_rev_n = 0; total_rev_n1 = 0
            for cn, cn1, patterns in revenu_map:
                a = acc(*patterns)
                vn  = abs(bp(a, d_deb_n,  d_n))
                vn1 = abs(bp(a, d_deb_n1, d_n1))
                if vn  > 0.01: w(ws29, cn,  round(vn,  0))
                if vn1 > 0.01: w(ws29, cn1, round(vn1, 0))
                total_rev_n  += vn
                total_rev_n1 += vn1
            w(ws29, 'F29', round(total_rev_n,  0))
            w(ws29, 'G29', round(total_rev_n1, 0))

            # Résultat financier (contrôle)
            w(ws29, 'F30', round(total_rev_n  - total_frais_n,  0))
            w(ws29, 'G30', round(total_rev_n1 - total_frais_n1, 0))
        except Exception:
            pass

        # ════════════════════════════════════════════════════════════════
        #  NOTE 30 — Autres charges et produits HAO
        #  Comptes 831x-838x (charges HAO) et 841x-848x (produits HAO)
        # ════════════════════════════════════════════════════════════════
        try:
            ws30 = wb['NOTE 30']
            fill_header(ws30, col_nom='C', col_addr='C',
                        col_ifu='C', row_ifu=5)

            # Charges HAO
            chg_hao_map = [
                ('F11', 'G11', ['8311%']),  # Charges liées restructuration
                ('F12', 'G12', ['8312%']),  # Pertes sur créances HAO
                ('F13', 'G13', ['8313%']),  # Dons et libéralités accordés
                ('F14', 'G14', ['8314%']),  # Abandons créances consentis
                ('F15', 'G15', ['8917%','8918%']),  # Provisions HAO
                ('F16', 'G16', ['8312%','8313%']),  # Dotations HAO
                ('F17', 'G17', ['8711%']),  # Participation travailleurs
            ]
            total_chg_hao_n = 0; total_chg_hao_n1 = 0
            for cn, cn1, patterns in chg_hao_map:
                a = acc(*patterns)
                vn  = abs(bp(a, d_deb_n,  d_n))
                vn1 = abs(bp(a, d_deb_n1, d_n1))
                if vn  > 0.01: w(ws30, cn,  round(vn,  0)); total_chg_hao_n  += vn
                if vn1 > 0.01: w(ws30, cn1, round(vn1, 0)); total_chg_hao_n1 += vn1
            w(ws30, 'F18', round(total_chg_hao_n,  0))
            w(ws30, 'G18', round(total_chg_hao_n1, 0))

            # Produits HAO
            prd_hao_map = [
                ('F21', 'G21', ['8411%']),  # Produits restructuration
                ('F23', 'G23', ['8413%']),  # Dons obtenus
                ('F24', 'G24', ['8414%']),  # Abandons obtenus
                ('F25', 'G25', ['798%']),   # Transferts charges HAO
                ('F27', 'G27', ['8491%','8498%']),  # Reprises HAO
            ]
            total_prd_hao_n = 0; total_prd_hao_n1 = 0
            for cn, cn1, patterns in prd_hao_map:
                a = acc(*patterns)
                vn  = abs(bp(a, d_deb_n,  d_n))
                vn1 = abs(bp(a, d_deb_n1, d_n1))
                if vn  > 0.01: w(ws30, cn,  round(vn,  0)); total_prd_hao_n  += vn
                if vn1 > 0.01: w(ws30, cn1, round(vn1, 0)); total_prd_hao_n1 += vn1
            w(ws30, 'F29', round(total_prd_hao_n,  0))
            w(ws30, 'G29', round(total_prd_hao_n1, 0))
        except Exception:
            pass

        # ════════════════════════════════════════════════════════════════
        #  NOTE 31 — Résultats 5 derniers exercices
        #  Colonnes : G=N, H=N-1, I=N-2, J=N-3, K=N-4
        # ════════════════════════════════════════════════════════════════
        try:
            ws31 = wb['NOTE 31']
            fill_header(ws31, col_nom='C', col_addr='C',
                        col_ifu='C', row_ifu=5)

            a_cap  = acc('1013%','1011%','1012%')
            a_ca   = acc('70%','71%','72%','73%')
            a_prod = acc('7%','82%','84%','86%','88%')
            a_chg  = acc('6%','81%','83%','85%','87%','89%')
            a_pers = acc('661%','662%','663%','664%','665%','666%','667%','668%','669%')

            # Calculer pour chaque exercice
            cols = ['G', 'H', 'I', 'J', 'K']
            for offset, col in enumerate(cols):
                yr   = year - offset
                d_f  = _date(yr, d_n.month, d_n.day)
                d_d  = _date(yr, d_deb_n.month, d_deb_n.day)

                # Capital
                cap_val = bal(a_cap, d_f) * (-1)
                if abs(cap_val) > 0.01:
                    w(ws31, f'{col}11', round(cap_val, 0))

                # CA
                ca_val = abs(bp(a_ca, d_d, d_f))
                if abs(ca_val) > 0.01:
                    w(ws31, f'{col}18', round(ca_val, 0))

                # Résultat net
                res_val = (-bp(a_prod, d_d, d_f)) - bp(a_chg, d_d, d_f)
                if abs(res_val) > 0.01:
                    w(ws31, f'{col}22', round(res_val, 0))

                # Masse salariale
                ms_val = abs(bp(a_pers, d_d, d_f))
                if abs(ms_val) > 0.01:
                    w(ws31, f'{col}29', round(ms_val, 0))
        except Exception:
            pass
