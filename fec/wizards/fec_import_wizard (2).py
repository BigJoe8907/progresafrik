# -*- coding: utf-8 -*-
import base64
import csv
import io
import logging
from collections import defaultdict
from datetime import datetime

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


# ----------------------------------------------------------------------
# Mapping SYSCOHADA → account_type Odoo
# ----------------------------------------------------------------------
# Le mapping se fait d'abord sur les 2 premiers chiffres (sous-classe),
# puis sur le 1er chiffre (classe) en repli.
SYSCOHADA_SUBCLASS_MAP = {
    # Classe 1 : Comptes de ressources durables
    '10': 'equity',                # Capital
    '11': 'equity',                # Réserves
    '12': 'equity_unaffected',     # Report à nouveau
    '13': 'equity_unaffected',     # Résultat net
    '14': 'equity',                # Subventions d'investissement
    '15': 'equity',                # Provisions réglementées
    '16': 'liability_non_current', # Emprunts
    '17': 'liability_non_current', # Dettes de crédit-bail
    '18': 'liability_non_current', # Dettes liées à des participations
    '19': 'liability_non_current', # Provisions financières

    # Classe 2 : Immobilisations
    '20': 'asset_fixed',           # Charges immobilisées
    '21': 'asset_fixed',           # Immobilisations incorporelles
    '22': 'asset_fixed',           # Terrains
    '23': 'asset_fixed',           # Bâtiments
    '24': 'asset_fixed',           # Matériel
    '25': 'asset_non_current',     # Avances sur immobilisations
    '26': 'asset_non_current',     # Titres de participation
    '27': 'asset_non_current',     # Autres immo financières
    '28': 'asset_fixed',           # Amortissements
    '29': 'asset_fixed',           # Dépréciations

    # Classe 3 : Stocks
    '31': 'asset_current', '32': 'asset_current', '33': 'asset_current',
    '34': 'asset_current', '35': 'asset_current', '36': 'asset_current',
    '37': 'asset_current', '38': 'asset_current', '39': 'asset_current',

    # Classe 4 : Tiers
    '40': 'liability_payable',     # Fournisseurs
    '41': 'asset_receivable',      # Clients
    '42': 'liability_current',     # Personnel
    '43': 'liability_current',     # Organismes sociaux
    '44': 'liability_current',     # État
    '45': 'asset_current',         # Organismes internationaux
    '46': 'asset_current',         # Associés
    '47': 'asset_current',         # Débiteurs/créditeurs divers
    '48': 'asset_current',         # Créances/dettes HAO
    '49': 'asset_current',         # Dépréciations

    # Classe 5 : Trésorerie
    '50': 'asset_current',         # Titres de placement
    '51': 'asset_current',         # Valeurs à encaisser
    '52': 'asset_cash',            # Banques
    '53': 'asset_cash',            # Établissements financiers
    '54': 'asset_cash',            # Instruments de monnaie électronique
    '55': 'asset_cash',
    '56': 'asset_current',
    '57': 'asset_cash',            # Caisse
    '58': 'asset_current',         # Régies d'avance
    '59': 'asset_current',         # Dépréciations

    # Classe 6 : Charges
    '60': 'expense_direct_cost', '61': 'expense', '62': 'expense',
    '63': 'expense', '64': 'expense', '65': 'expense',
    '66': 'expense', '67': 'expense',
    '68': 'expense_depreciation',  # Dotations amort/prov
    '69': 'expense',

    # Classe 7 : Produits
    '70': 'income', '71': 'income', '72': 'income',
    '73': 'income', '74': 'income', '75': 'income',
    '76': 'income', '77': 'income', '78': 'income_other', '79': 'income',

    # Classe 8 : Autres charges et produits HAO
    '81': 'expense', '82': 'income',
    '83': 'expense', '84': 'income',
    '85': 'expense', '86': 'income',
    '87': 'income_other',
    '88': 'equity_unaffected',     # Résultat
    '89': 'expense',

    # Classe 9 : Engagements / analytique
    '90': 'off_balance', '91': 'off_balance', '92': 'off_balance',
    '93': 'off_balance', '94': 'off_balance', '95': 'off_balance',
    '96': 'off_balance', '97': 'off_balance', '98': 'off_balance',
    '99': 'off_balance',
}

SYSCOHADA_CLASS_FALLBACK = {
    '1': 'equity',
    '2': 'asset_fixed',
    '3': 'asset_current',
    '4': 'asset_current',
    '5': 'asset_current',
    '6': 'expense',
    '7': 'income',
    '8': 'expense',
    '9': 'off_balance',
}


def _account_type_from_code(code):
    """Détermine le account_type Odoo à partir d'un numéro de compte SYSCOHADA."""
    code = (code or '').strip()
    if len(code) >= 2 and code[:2] in SYSCOHADA_SUBCLASS_MAP:
        return SYSCOHADA_SUBCLASS_MAP[code[:2]]
    if code and code[0] in SYSCOHADA_CLASS_FALLBACK:
        return SYSCOHADA_CLASS_FALLBACK[code[0]]
    return 'asset_current'


def _parse_date(value):
    """Parse une date FEC (AAAAMMJJ ou ISO) vers date Python. None si invalide."""
    if not value or value in ('NULL', '', '0'):
        return None
    value = value.strip()
    # Le fichier SOPAI a parfois "20230906 00:00:00"
    value = value.split(' ')[0].replace('-', '').replace('/', '')
    if len(value) >= 8 and value[:8].isdigit():
        try:
            return datetime.strptime(value[:8], '%Y%m%d').date()
        except ValueError:
            return None
    return None


def _parse_amount(value):
    """Parse un montant FEC (virgule ou point) vers float."""
    if not value or value in ('NULL', ''):
        return 0.0
    try:
        return float(str(value).replace(',', '.').strip())
    except (ValueError, TypeError):
        return 0.0


def _clean(value):
    """Nettoie une valeur de cellule : strip + retire 'NULL' textuels."""
    if value is None:
        return ''
    v = str(value).strip()
    if v.upper() == 'NULL':
        return ''
    return v


class FecImportWizard(models.TransientModel):
    _name = 'fec.import.wizard'
    _description = "Assistant d'import FEC"

    # ------------------------------------------------------------------
    # Étape 1 : upload
    # ------------------------------------------------------------------
    company_id = fields.Many2one(
        comodel_name='res.company',
        string="Société cible",
        required=True,
        default=lambda self: self.env.company,
    )
    file_data = fields.Binary(string="Fichier FEC", required=True, attachment=False)
    file_name = fields.Char(string="Nom du fichier")

    separator = fields.Selection(
        selection=[
            ('auto', "Détection automatique"),
            (';', "Point-virgule (;)"),
            ('|', "Pipe (|)"),
            ('\t', "Tabulation"),
            (',', "Virgule (,)"),
        ],
        string="Séparateur",
        default='auto',
        required=True,
    )
    encoding = fields.Selection(
        selection=[
            ('auto', "Détection automatique"),
            ('utf-8-sig', "UTF-8 (BOM)"),
            ('utf-8', "UTF-8"),
            ('cp1252', "Windows-1252"),
            ('iso-8859-1', "ISO-8859-1"),
        ],
        string="Encodage",
        default='auto',
        required=True,
    )

    post_moves = fields.Boolean(
        string="Valider les pièces après création",
        default=False,
        help="Si coché, les écritures sont validées (posted). "
             "Sinon, elles restent en brouillon pour relecture.",
    )
    create_missing_accounts = fields.Boolean(
        string="Créer automatiquement les comptes manquants",
        default=True,
    )
    create_missing_partners = fields.Boolean(
        string="Créer automatiquement les partenaires (auxiliaires)",
        default=True,
    )
    create_missing_journals = fields.Boolean(
        string="Créer automatiquement les journaux manquants",
        default=True,
    )

    # ------------------------------------------------------------------
    # Étape 2 : aperçu
    # ------------------------------------------------------------------
    state = fields.Selection(
        selection=[
            ('draft', "Configuration"),
            ('preview', "Aperçu"),
            ('done', "Importé"),
        ],
        default='draft',
        readonly=True,
    )

    preview_summary = fields.Html(string="Synthèse de l'analyse", readonly=True)
    nb_lines = fields.Integer(string="Lignes", readonly=True)
    nb_moves = fields.Integer(string="Pièces détectées", readonly=True)
    nb_unbalanced = fields.Integer(string="Pièces déséquilibrées", readonly=True)
    nb_accounts_missing = fields.Integer(string="Comptes à créer", readonly=True)
    nb_partners_missing = fields.Integer(string="Partenaires à créer", readonly=True)
    nb_journals_missing = fields.Integer(string="Journaux à créer", readonly=True)

    import_log_id = fields.Many2one(
        comodel_name='fec.import.log',
        string="Log d'import",
        readonly=True,
    )

    # ------------------------------------------------------------------
    # Étape 1 → 2 : analyse
    # ------------------------------------------------------------------
    def action_analyze(self):
        self.ensure_one()
        rows, sep_used, enc_used = self._read_file()

        # Statistiques
        moves_dict = self._group_by_move(rows)
        unbalanced = [k for k, lines in moves_dict.items()
                      if not self._is_balanced(lines)]

        existing_accounts = set(
            self.env['account.account']
            .with_company(self.company_id)
            .search([]).mapped('code')
        )
        existing_journals = set(
            self.env['account.journal']
            .with_company(self.company_id)
            .search([]).mapped('code')
        )

        accounts_in_file = {_clean(r.get('CompteNum')) for r in rows if _clean(r.get('CompteNum'))}
        journals_in_file = {_clean(r.get('JournalCode')) for r in rows if _clean(r.get('JournalCode'))}

        missing_accounts = accounts_in_file - existing_accounts
        missing_journals = journals_in_file - existing_journals

        # Partenaires : on regarde les comptes auxiliaires
        partners_in_file = set()
        for r in rows:
            aux = _clean(r.get('CompAuxNum'))
            if aux:
                partners_in_file.add(aux)

        existing_partners = set(
            self.env['res.partner'].search(
                [('ref', 'in', list(partners_in_file))]
            ).mapped('ref')
        ) if partners_in_file else set()
        missing_partners = partners_in_file - existing_partners

        # Génération du HTML de synthèse
        summary = self._build_summary_html(
            rows, sep_used, enc_used, moves_dict, unbalanced,
            missing_accounts, missing_journals, missing_partners,
        )

        self.write({
            'state': 'preview',
            'preview_summary': summary,
            'nb_lines': len(rows),
            'nb_moves': len(moves_dict),
            'nb_unbalanced': len(unbalanced),
            'nb_accounts_missing': len(missing_accounts),
            'nb_partners_missing': len(missing_partners),
            'nb_journals_missing': len(missing_journals),
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    # ------------------------------------------------------------------
    # Étape 2 → 3 : import effectif
    # ------------------------------------------------------------------
    def action_import(self):
        self.ensure_one()
        rows, _sep, _enc = self._read_file()
        moves_dict = self._group_by_move(rows)

        # Bloquer si pièces déséquilibrées
        unbalanced = [k for k, lines in moves_dict.items()
                      if not self._is_balanced(lines)]
        if unbalanced:
            raise UserError(_(
                "Impossible d'importer : %d pièces sont déséquilibrées. "
                "Corrigez le fichier source ou retournez à l'aperçu pour "
                "voir le détail.", len(unbalanced)
            ))

        log = self.env['fec.import.log'].create({
            'company_id': self.company_id.id,
            'file_name': self.file_name,
            'file_data': self.file_data,
            'nb_lines_total': len(rows),
        })

        nb_acc = self._ensure_accounts(rows)
        nb_jour = self._ensure_journals(rows)
        nb_part = self._ensure_partners(rows)
        moves = self._create_moves(moves_dict, log)

        if self.post_moves:
            moves.action_post()

        log.write({
            'state': 'done',
            'nb_moves_created': len(moves),
            'nb_accounts_created': nb_acc,
            'nb_partners_created': nb_part,
            'nb_journals_created': nb_jour,
        })
        self.write({'state': 'done', 'import_log_id': log.id})

        return {
            'type': 'ir.actions.act_window',
            'name': _("Import FEC terminé"),
            'res_model': 'fec.import.log',
            'res_id': log.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_back_to_draft(self):
        self.ensure_one()
        self.write({'state': 'draft'})
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    # ==================================================================
    # Lecture & parsing
    # ==================================================================
    def _read_file(self):
        if not self.file_data:
            raise UserError(_("Veuillez fournir un fichier FEC."))

        raw = base64.b64decode(self.file_data)

        # Détection encodage
        enc = self.encoding
        if enc == 'auto':
            enc = self._detect_encoding(raw)
        try:
            text = raw.decode(enc)
        except UnicodeDecodeError as e:
            raise UserError(_(
                "Erreur de décodage avec l'encodage %s : %s\n"
                "Essayez un autre encodage.", enc, e
            ))

        # Détection séparateur
        sep = self.separator
        if sep == 'auto':
            sep = self._detect_separator(text)

        # Parse CSV
        reader = csv.DictReader(io.StringIO(text), delimiter=sep)
        rows = []
        for row in reader:
            # Nettoie les clés (BOM résiduel, espaces)
            cleaned = {(k or '').strip().lstrip('\ufeff'): v
                       for k, v in row.items() if k}
            rows.append(cleaned)

        if not rows:
            raise UserError(_("Le fichier ne contient aucune donnée exploitable."))

        # Vérification des colonnes minimales
        required = {'JournalCode', 'EcritureNum', 'EcritureDate',
                    'CompteNum', 'Debit', 'Credit'}
        # On accepte aussi les variantes SOPAI (CodeJournal, NumEcriture, etc.)
        first = rows[0]
        if not required.issubset(first.keys()):
            rows = [self._normalize_row_keys(r) for r in rows]
            first = rows[0]
            if not required.issubset(first.keys()):
                missing = required - set(first.keys())
                raise UserError(_(
                    "Colonnes obligatoires manquantes : %s\n"
                    "Colonnes trouvées : %s",
                    ', '.join(sorted(missing)),
                    ', '.join(sorted(first.keys())),
                ))

        return rows, sep, enc

    @staticmethod
    def _detect_encoding(raw):
        if raw.startswith(b'\xef\xbb\xbf'):
            return 'utf-8-sig'
        try:
            raw.decode('utf-8')
            return 'utf-8'
        except UnicodeDecodeError:
            return 'cp1252'

    @staticmethod
    def _detect_separator(text):
        sample = text[:4096]
        # On regarde lequel apparaît le plus dans la première ligne
        first_line = sample.split('\n', 1)[0]
        candidates = {';': 0, '|': 0, '\t': 0, ',': 0}
        for sep in candidates:
            candidates[sep] = first_line.count(sep)
        best = max(candidates, key=candidates.get)
        return best if candidates[best] > 0 else ';'

    @staticmethod
    def _normalize_row_keys(row):
        """Mappe les variantes (SOPAI, etc.) vers les clés FEC standard."""
        alias = {
            'CodeJournal': 'JournalCode', 'LibJournal': 'JournalLib',
            'NumEcriture': 'EcritureNum', 'DateEcriture': 'EcritureDate',
            'NumCompte': 'CompteNum', 'LibCompte': 'CompteLib',
            'NumCompteAux': 'CompAuxNum', 'LibCompteAux': 'CompAuxLib',
            'RefPiece': 'PieceRef', 'DatePiece': 'PieceDate',
            'LibEcriture': 'EcritureLib',
            'MontDebit': 'Debit', 'MontCredit': 'Credit',
            'LetEcriture': 'EcritureLet', 'DateLetEcriture': 'DateLet',
            'DateValid': 'ValidDate',
            'MontDevise': 'Montantdevise', 'CodeDevise': 'Idevise',
        }
        return {alias.get(k, k): v for k, v in row.items()}

    # ==================================================================
    # Regroupement & contrôle d'équilibre
    # ==================================================================
    @staticmethod
    def _move_key(row):
        """Une pièce = (JournalCode, EcritureNum, EcritureDate)."""
        return (
            _clean(row.get('JournalCode')),
            _clean(row.get('EcritureNum')) or _clean(row.get('PieceRef')),
            _clean(row.get('EcritureDate')) or _clean(row.get('PieceDate')),
        )

    def _group_by_move(self, rows):
        groups = defaultdict(list)
        for r in rows:
            groups[self._move_key(r)].append(r)
        return groups

    @staticmethod
    def _is_balanced(lines):
        debit = sum(_parse_amount(l.get('Debit')) for l in lines)
        credit = sum(_parse_amount(l.get('Credit')) for l in lines)
        return abs(debit - credit) < 0.01

    # ==================================================================
    # Création des données manquantes
    # ==================================================================
    def _ensure_accounts(self, rows):
        if not self.create_missing_accounts:
            return 0
        Account = self.env['account.account'].with_company(self.company_id)
        existing = {a.code: a for a in Account.search([])}

        codes_libs = {}
        for r in rows:
            code = _clean(r.get('CompteNum'))
            if code and code not in existing and code not in codes_libs:
                codes_libs[code] = _clean(r.get('CompteLib')) or code

        created = 0
        for code, lib in codes_libs.items():
            account_type = _account_type_from_code(code)
            # Les comptes receivable/payable DOIVENT être réconciliables
            reconcile = account_type in ('asset_receivable', 'liability_payable')
            Account.create({
                'code': code,
                'name': lib,
                'account_type': account_type,
                'reconcile': reconcile,
                'company_ids': [(4, self.company_id.id)],
            })
            created += 1
        return created

    def _ensure_journals(self, rows):
        if not self.create_missing_journals:
            return 0
        Journal = self.env['account.journal'].with_company(self.company_id)
        existing = {j.code for j in Journal.search([])}

        codes_libs = {}
        for r in rows:
            code = _clean(r.get('JournalCode'))
            if code and code not in existing and code not in codes_libs:
                codes_libs[code] = _clean(r.get('JournalLib')) or code

        created = 0
        for code, lib in codes_libs.items():
            jtype = self._guess_journal_type(code, lib)
            Journal.create({
                'code': code[:5],
                'name': lib or code,
                'type': jtype,
                'company_id': self.company_id.id,
            })
            created += 1
        return created

    @staticmethod
    def _guess_journal_type(code, lib):
        text = ('%s %s' % (code, lib)).upper()
        if any(k in text for k in ('VENTE', 'VTE', 'SALE')):
            return 'sale'
        if any(k in text for k in ('ACHAT', 'ACH', 'PURCHASE')):
            return 'purchase'
        if any(k in text for k in ('CAISSE', 'CASH')):
            return 'cash'
        if any(k in text for k in ('BANK', 'BANQ', 'BCEAO')):
            return 'bank'
        return 'general'

    def _ensure_partners(self, rows):
        if not self.create_missing_partners:
            return 0
        Partner = self.env['res.partner']
        # Toutes les références d'auxiliaires utilisées
        refs_libs = {}
        for r in rows:
            ref = _clean(r.get('CompAuxNum'))
            if ref and ref not in refs_libs:
                refs_libs[ref] = _clean(r.get('CompAuxLib')) or ref
        if not refs_libs:
            return 0

        existing = set(
            Partner.search([('ref', 'in', list(refs_libs))]).mapped('ref')
        )
        created = 0
        for ref, lib in refs_libs.items():
            if ref in existing:
                continue
            Partner.create({
                'name': lib or ref,
                'ref': ref,
                'company_id': False,  # partagé
            })
            created += 1
        return created

    # ==================================================================
    # Création des pièces comptables
    # ==================================================================
    def _create_moves(self, moves_dict, log):
        Move = self.env['account.move'].with_company(self.company_id)
        accounts = {a.code: a.id for a in
                    self.env['account.account']
                    .with_company(self.company_id).search([])}
        journals = {j.code: j.id for j in
                    self.env['account.journal']
                    .with_company(self.company_id).search([])}
        partners = {p.ref: p.id for p in
                    self.env['res.partner']
                    .search([('ref', '!=', False)])}

        all_moves = self.env['account.move']
        for (jcode, enum, edate), lines in moves_dict.items():
            journal_id = journals.get(jcode)
            if not journal_id:
                # Au cas où la création auto a été désactivée
                continue
            move_date = _parse_date(edate) or _parse_date(
                lines[0].get('PieceDate')
            ) or fields.Date.context_today(self)

            move_lines = []
            for l in lines:
                code = _clean(l.get('CompteNum'))
                acc_id = accounts.get(code)
                if not acc_id:
                    continue
                partner_ref = _clean(l.get('CompAuxNum'))
                partner_id = partners.get(partner_ref) if partner_ref else False
                debit = _parse_amount(l.get('Debit'))
                credit = _parse_amount(l.get('Credit'))

                move_lines.append((0, 0, {
                    'account_id': acc_id,
                    'partner_id': partner_id,
                    'name': _clean(l.get('EcritureLib')) or '/',
                    'debit': debit,
                    'credit': credit,
                    'fec_ecriture_let': _clean(l.get('EcritureLet')) or False,
                    'fec_date_let': _parse_date(l.get('DateLet')),
                }))

            if not move_lines:
                continue

            move = Move.create({
                'journal_id': journal_id,
                'date': move_date,
                'ref': _clean(lines[0].get('PieceRef')) or enum,
                'fec_ecriture_num': enum,
                'fec_piece_ref': _clean(lines[0].get('PieceRef')),
                'fec_import_id': log.id,
                'line_ids': move_lines,
            })
            all_moves |= move

        return all_moves

    # ==================================================================
    # Synthèse HTML
    # ==================================================================
    def _build_summary_html(self, rows, sep, enc, moves_dict, unbalanced,
                            missing_accounts, missing_journals, missing_partners):
        debit = sum(_parse_amount(r.get('Debit')) for r in rows)
        credit = sum(_parse_amount(r.get('Credit')) for r in rows)
        ecart = debit - credit

        # Top 10 des éléments manquants pour aperçu
        sample_acc = sorted(missing_accounts)[:10]
        sample_jour = sorted(missing_journals)[:10]

        html = io.StringIO()
        html.write('<div>')
        html.write('<h3>Lecture du fichier</h3><ul>')
        html.write('<li>Séparateur détecté : <code>%s</code></li>' % (
            'TAB' if sep == '\t' else sep))
        html.write('<li>Encodage : <code>%s</code></li>' % enc)
        html.write('<li>Lignes : <b>%d</b></li>' % len(rows))
        html.write('<li>Pièces détectées : <b>%d</b></li>' % len(moves_dict))
        html.write('</ul>')

        html.write('<h3>Équilibre</h3><ul>')
        html.write('<li>Total débit : <b>%s</b></li>' % '{:,.2f}'.format(debit))
        html.write('<li>Total crédit : <b>%s</b></li>' % '{:,.2f}'.format(credit))
        css = 'color:red' if abs(ecart) >= 0.01 else 'color:green'
        html.write('<li>Écart global : <b style="%s">%s</b></li>' % (
            css, '{:,.2f}'.format(ecart)))
        html.write('<li>Pièces déséquilibrées : <b style="%s">%d</b></li>' % (
            'color:red' if unbalanced else 'color:green', len(unbalanced)))
        html.write('</ul>')

        if unbalanced:
            html.write('<div style="color:red"><b>⚠ Impossible d\'importer '
                       'tant que des pièces sont déséquilibrées.</b></div>')

        html.write('<h3>Éléments à créer</h3><ul>')
        html.write('<li>Comptes manquants : <b>%d</b>' % len(missing_accounts))
        if sample_acc:
            html.write(' (ex: %s%s)' % (
                ', '.join(sample_acc),
                '...' if len(missing_accounts) > 10 else ''))
        html.write('</li>')
        html.write('<li>Journaux manquants : <b>%d</b>' % len(missing_journals))
        if sample_jour:
            html.write(' (%s)' % ', '.join(sample_jour))
        html.write('</li>')
        html.write('<li>Partenaires (auxiliaires) à créer : <b>%d</b></li>' %
                   len(missing_partners))
        html.write('</ul>')
        html.write('</div>')
        return html.getvalue()
