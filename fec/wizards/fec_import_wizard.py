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


# ----------------------------------------------------------------------
# Détection et correction des lignes mal alignées (bug d'export Sage)
# ----------------------------------------------------------------------
# Certains exports Sage SOPAI ont un décalage d'une colonne vers la droite
# à partir de RefPiece sur les lignes de TVA récupérable. Le pattern :
#   - Debit         contient un libellé texte (ex: 'REPORT', 'ACQUISITION...')
#   - EcritureLib   contient une date AAAAMMJJ
#   - Credit        contient un nombre (qui est en fait le vrai Debit)
#   - EcritureLet   contient un nombre (qui est en fait le vrai Credit)
#
# La détection combine 3 conditions strictes pour éviter tout faux positif
# sur un fichier FEC normal :
#   1. Debit n'est pas un nombre (et n'est pas vide)
#   2. EcritureLib est une date AAAAMMJJ valide
#   3. Credit est un nombre valide
# Les 3 doivent être vraies simultanément.

def _looks_numeric(value):
    """True si la valeur peut être parsée comme un nombre (ou est vide)."""
    s = _clean(value)
    if not s:
        return True  # vide = traité comme 0, considéré comme numérique
    try:
        float(s.replace(',', '.'))
        return True
    except (ValueError, TypeError):
        return False


def _is_shifted_row(row):
    """Détecte une ligne mal alignée par bug Sage (décalage d'une colonne).

    Retourne True UNIQUEMENT si les 3 conditions cumulatives sont remplies :
      1. Debit n'est pas un nombre (et pas vide)
      2. EcritureLib est une date AAAAMMJJ valide
      3. Credit est un nombre valide
    Sur un fichier FEC normal, la condition 1 ne sera jamais vraie (Debit
    est toujours numérique), donc cette fonction renverra toujours False.
    """
    debit_raw = _clean(row.get('Debit'))
    if not debit_raw:
        return False  # Vide -> ligne normale (montant 0)
    # Condition 1 : Debit n'est PAS un nombre
    try:
        float(debit_raw.replace(',', '.'))
        return False  # C'est un nombre -> ligne normale
    except (ValueError, TypeError):
        pass
    # Condition 2 : EcritureLib EST une date valide
    if not _parse_date(row.get('EcritureLib')):
        return False
    # Condition 3 : Credit EST un nombre valide
    if not _looks_numeric(row.get('Credit')):
        return False
    return True


def _shift_row(row):
    """Corrige une ligne mal alignée en décalant les colonnes d'un cran à
    gauche, à partir de PieceRef.

    Mapping AVANT -> APRÈS :
      PieceRef     <- PieceDate     (la vraie référence était dans PieceDate)
      PieceDate    <- EcritureLib   (la vraie date était dans EcritureLib)
      EcritureLib  <- Debit         (le vrai libellé était dans Debit)
      Debit        <- Credit        (le vrai débit était dans Credit)
      Credit       <- EcritureLet   (le vrai crédit était dans EcritureLet)
      EcritureLet  <- ''            (vidé)

    Renvoie une nouvelle dict (la ligne d'origine n'est pas mutée) et la
    raw_value qui était dans Debit avant correction (utile pour le rapport).
    """
    new_row = dict(row)
    new_row['PieceRef'] = row.get('PieceDate', '')
    new_row['PieceDate'] = row.get('EcritureLib', '')
    new_row['EcritureLib'] = row.get('Debit', '')
    new_row['Debit'] = row.get('Credit', '')
    new_row['Credit'] = row.get('EcritureLet', '')
    new_row['EcritureLet'] = ''
    return new_row


# ----------------------------------------------------------------------
# Normalisation des montants négatifs (extournes Sage)
# ----------------------------------------------------------------------
# Odoo applique une contrainte SQL `debit >= 0` et `credit >= 0` sur
# account.move.line. Or les FEC issus de Sage contiennent fréquemment des
# montants négatifs (extournes : régularisations, annulations…).
#
# La normalisation transforme :
#   D=-37 720, C=0      ->  D=0, C=+37 720
#   D=0,       C=-50    ->  D=+50, C=0
#   D=100,     C=-30    ->  D=130, C=0  (net positif)
#   D=10,      C=80     ->  inchangé    (déjà conforme)
#
# Le NET (D-C) est strictement préservé : c'est mathématiquement et
# comptablement équivalent. Seule la présentation change pour respecter
# la contrainte d'Odoo.

def _normalize_amounts(debit, credit):
    """Normalise (debit, credit) pour qu'ils soient tous deux >= 0,
    en préservant le net (debit - credit).

    Renvoie un tuple (debit_norm, credit_norm).
    """
    net = (debit or 0.0) - (credit or 0.0)
    if net > 0:
        return (net, 0.0)
    if net < 0:
        return (0.0, -net)
    return (0.0, 0.0)


# ----------------------------------------------------------------------
# Matching des journaux : normalisation des libellés
# ----------------------------------------------------------------------
# Pour matcher LibJournal du FEC avec account.journal.name dans Odoo, on
# applique une normalisation tolérante : casse, accents, espaces multiples.
# Cela permet de faire correspondre par exemple "BANQUE  ATLANTIQUE" (FEC,
# 2 espaces) avec "Banque Atlantique" (Odoo, casse normale).

import unicodedata as _ud

def _normalize_journal_label(value):
    """Normalise un libellé de journal pour comparaison robuste :
    casse, accents, espaces multiples, ponctuation finale."""
    if not value:
        return ''
    # Strip + retire le BOM éventuel
    s = str(value).strip().lstrip('\ufeff')
    # Décompose les accents et retire-les
    s = _ud.normalize('NFKD', s)
    s = ''.join(c for c in s if not _ud.combining(c))
    # Casse uniforme
    s = s.upper()
    # Espaces multiples -> un seul espace
    s = ' '.join(s.split())
    # Retire ponctuation finale
    s = s.rstrip('.;,:')
    return s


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
    # Stratégie de matching des journaux
    # ------------------------------------------------------------------
    journal_match_strategy = fields.Selection(
        selection=[
            ('lib_first', "LibJournal en priorité (libellé), fallback CodeJournal"),
            ('code_first', "CodeJournal en priorité, fallback LibJournal"),
            ('lib_only', "LibJournal uniquement (libellé exact)"),
            ('code_only', "CodeJournal uniquement (norme FEC)"),
        ],
        string="Comment retrouver les journaux Odoo",
        default='lib_first',
        required=True,
        help="Détermine comment le module fait correspondre chaque ligne "
             "du FEC avec un journal Odoo existant.\n\n"
             "• LibJournal en priorité (DEFAUT) : utilise le libellé "
             "(LibJournal) pour matcher avec account.journal.name. Si "
             "aucun journal Odoo n'a ce libellé, retombe sur le code "
             "(CodeJournal). Recommandé quand vous avez déjà créé les "
             "journaux côté Odoo avec leurs vrais libellés.\n\n"
             "• CodeJournal en priorité : utilise d'abord le code "
             "(account.journal.code = CodeJournal), retombe sur le "
             "libellé. Norme FEC stricte.\n\n"
             "• LibJournal uniquement / CodeJournal uniquement : pas de "
             "fallback. Si match impossible, le journal est listé comme "
             "manquant et peut être créé automatiquement (option ci-dessus) "
             "ou bloque l'import.\n\n"
             "Le matching par libellé est insensible à la casse, aux "
             "espaces multiples et aux accents, mais les libellés doivent "
             "être identiques sur le fond.",
    )

    # ------------------------------------------------------------------
    # Auto-correction des lignes mal alignées (bug d'export Sage)
    # ------------------------------------------------------------------
    auto_fix_shifted_rows = fields.Boolean(
        string="Auto-corriger les lignes mal alignées (cas Sage)",
        default=True,
        help="Certains exports Sage (SOPAI notamment) présentent un "
             "décalage d'une colonne vers la droite sur les lignes de "
             "TVA récupérable, ce qui rend Debit non-numérique et perd "
             "les montants à l'import.\n\n"
             "Si coché, le module détecte ces lignes via 3 conditions "
             "cumulatives strictes (Debit non-numérique + EcritureLib "
             "est une date + Credit est un nombre) et les redresse "
             "automatiquement.\n\n"
             "Sur un fichier FEC propre, AUCUNE ligne ne sera modifiée "
             "(les conditions ne peuvent pas être vraies en même temps).\n\n"
             "Le nombre de lignes corrigées est affiché dans l'aperçu "
             "avant l'import effectif.",
    )

    # ------------------------------------------------------------------
    # Décalage des écritures d'ouverture au 31/12 de N-1
    # ------------------------------------------------------------------
    opening_to_prev_year_end = fields.Boolean(
        string="Dater le report d'ouverture au 31/12 de N-1",
        default=False,
        help="Convention SYSCOHADA / OHADA classique : les soldes "
             "initiaux qui proviennent de la clôture de l'exercice "
             "précédent sont dates au 31/12/N-1 et non au 01/01/N.\n\n"
             "Si coché, le module détecte les écritures d'ouverture "
             "(libellé de journal contenant « OUVERTUR », ou libellé "
             "d'écriture « REPORT » / « A NOUVEAU ») dont la date est "
             "le 1er janvier et bascule leur date au 31 décembre de "
             "l'année précédente.\n\n"
             "Les autres écritures ne sont pas modifiées.",
    )

    # ------------------------------------------------------------------
    # Stratégie de regroupement des lignes en pièces comptables
    # ------------------------------------------------------------------
    grouping_strategy = fields.Selection(
        selection=[
            ('ecriture_num', "Par N° d'écriture (Journal + EcritureNum + Date)"),
            ('piece_ref', "Par référence de pièce (Journal + RefPiece)"),
            ('piece_ref_date', "Par référence + date (Journal + RefPiece + Date)"),
        ],
        string="Clé de regroupement des pièces",
        default='ecriture_num',
        required=True,
        help="Détermine comment les lignes du FEC sont regroupées en pièces "
             "comptables (account.move).\n\n"
             "• Par N° d'écriture : standard FEC. À utiliser si EcritureNum "
             "est correctement renseigné dans le fichier source.\n\n"
             "• Par référence de pièce : recommandé si EcritureNum est "
             "vide ou toujours à 0 (cas Sage SOPAI). Utilise la colonne "
             "RefPiece comme identifiant unique de la pièce.\n\n"
             "• Par référence + date : variante plus stricte si une même "
             "RefPiece apparaît à plusieurs dates différentes.",
    )

    # ------------------------------------------------------------------
    # Priorité de la date à utiliser pour la pièce comptable
    # ------------------------------------------------------------------
    date_priority = fields.Selection(
        selection=[
            ('ecriture', "EcritureDate prioritaire (norme FEC)"),
            ('piece', "PieceDate prioritaire (cas Sage SOPAI)"),
        ],
        string="Date à utiliser pour la pièce",
        default='ecriture',
        required=True,
        help="Choix de la colonne du FEC à utiliser comme date comptable de "
             "la pièce (account.move.date) ET comme composante de la clé de "
             "regroupement.\n\n"
             "• EcritureDate prioritaire : norme FEC. Utilise EcritureDate "
             "et bascule sur PieceDate uniquement si EcritureDate est "
             "vide/NULL.\n\n"
             "• PieceDate prioritaire : à choisir pour les exports Sage "
             "(SOPAI et autres) où EcritureDate contient la date de saisie "
             "système (souvent postérieure de plusieurs mois) et où la "
             "vraie date comptable se trouve dans PieceDate. Utilise "
             "PieceDate et bascule sur EcritureDate uniquement si PieceDate "
             "est vide/NULL.\n\n"
             "Le choix s'applique à la fois à la date de la pièce créée "
             "et à la clé de regroupement (stratégies 'ecriture_num' et "
             "'piece_ref_date').",
    )

    # ------------------------------------------------------------------
    # Comportement face aux pièces déséquilibrées
    # ------------------------------------------------------------------
    unbalanced_strategy = fields.Selection(
        selection=[
            ('block', "Bloquer l'import (par défaut, recommandé)"),
            ('skip', "Ignorer les pièces déséquilibrées"),
            ('suspense', "Forcer l'équilibre via un compte d'attente"),
        ],
        string="Pièces déséquilibrées",
        default='block',
        required=True,
        help="Détermine comment traiter les pièces dont débit ≠ crédit :\n\n"
             "• Bloquer : l'import est refusé tant qu'il y a des pièces "
             "déséquilibrées (norme FEC). À privilégier.\n\n"
             "• Ignorer : seules les pièces équilibrées sont importées. "
             "Les autres sont listées dans le rapport d'import.\n\n"
             "• Compte d'attente : pour chaque pièce déséquilibrée, une "
             "ligne complémentaire est ajoutée sur le compte d'attente "
             "configuré ci-dessous afin d'équilibrer la pièce. À régulariser "
             "manuellement ensuite.",
    )
    suspense_account_id = fields.Many2one(
        comodel_name='account.account',
        string="Compte d'attente",
        domain="[('account_type', '!=', 'off_balance')]",
        help="Compte utilisé pour équilibrer les pièces lorsque la stratégie "
             "\"Forcer l'équilibre\" est choisie. Idéalement un compte 471xxx "
             "(débiteurs/créditeurs divers en attente d'imputation).",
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
    nb_shifted_fixed = fields.Integer(
        string="Lignes auto-corrigées (décalage)",
        readonly=True,
        help="Nombre de lignes mal alignées détectées et redressées "
             "automatiquement (bug d'export Sage).",
    )
    nb_negatives_normalized = fields.Integer(
        string="Montants négatifs normalisés (extournes)",
        readonly=True,
        help="Nombre de lignes avec montant débit ou crédit négatif "
             "normalisées avant insertion. Le NET (D-C) est préservé.",
    )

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
        rows, sep_used, enc_used, shifted_count, shifted_samples = self._read_file()

        # Statistiques
        moves_dict = self._group_by_move(rows)
        unbalanced = [k for k, lines in moves_dict.items()
                      if not self._is_balanced(lines)]

        existing_accounts = set(
            self.env['account.account']
            .with_company(self.company_id)
            .search([]).mapped('code')
        )
        # Index des journaux Odoo (code + libellé normalisé)
        journal_index = self._build_journal_index()

        accounts_in_file = {_clean(r.get('CompteNum')) for r in rows if _clean(r.get('CompteNum'))}

        # Pour les journaux, on collecte les couples (CodeJournal, LibJournal)
        # uniques et on tente de les résoudre via la stratégie choisie.
        # Si un couple n'est pas résolu, son CodeJournal est "manquant".
        journal_pairs = {}
        for r in rows:
            jcode = _clean(r.get('JournalCode'))
            jlib = _clean(r.get('JournalLib'))
            if jcode and jcode not in journal_pairs:
                journal_pairs[jcode] = jlib

        missing_accounts = accounts_in_file - existing_accounts
        missing_journals = set()
        for jcode, jlib in journal_pairs.items():
            if not self._resolve_journal(jcode, jlib, journal_index):
                missing_journals.add(jcode)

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

        # Compter les montants négatifs (qui seront normalisés à l'import)
        nb_negatives = 0
        for r in rows:
            d = _parse_amount(r.get('Debit'))
            c = _parse_amount(r.get('Credit'))
            if d < 0 or c < 0:
                nb_negatives += 1

        # Balance prévisionnelle (convention Sage)
        balance = self._compute_preview_balance(rows)

        # Génération du HTML de synthèse
        summary = self._build_summary_html(
            rows, sep_used, enc_used, moves_dict, unbalanced,
            missing_accounts, missing_journals, missing_partners,
            shifted_count, shifted_samples,
            nb_negatives, balance,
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
            'nb_shifted_fixed': shifted_count,
            'nb_negatives_normalized': nb_negatives,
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
        rows, _sep, _enc, shifted_count, shifted_samples = self._read_file()
        moves_dict = self._group_by_move(rows)

        # Identifier les pièces déséquilibrées
        unbalanced_keys = [k for k, lines in moves_dict.items()
                           if not self._is_balanced(lines)]

        # Application de la stratégie choisie
        skipped_keys = []
        suspense_keys = []

        if unbalanced_keys:
            if self.unbalanced_strategy == 'block':
                raise UserError(_(
                    "Impossible d'importer : %d pièces sont déséquilibrées.\n\n"
                    "Vous pouvez :\n"
                    "• Corriger le fichier source\n"
                    "• Changer la stratégie de regroupement (essayez "
                    "\"Par référence de pièce\" si EcritureNum est toujours "
                    "à 0)\n"
                    "• Choisir \"Ignorer les pièces déséquilibrées\" pour "
                    "n'importer que les bonnes pièces\n"
                    "• Choisir \"Forcer l'équilibre via un compte d'attente\""
                    " pour tout importer en régularisant ensuite.",
                    len(unbalanced_keys)
                ))

            if self.unbalanced_strategy == 'skip':
                # On retire les pièces déséquilibrées du dictionnaire
                skipped_keys = list(unbalanced_keys)
                for k in skipped_keys:
                    del moves_dict[k]

            elif self.unbalanced_strategy == 'suspense':
                if not self.suspense_account_id:
                    raise UserError(_(
                        "Vous avez choisi \"Forcer l'équilibre via un compte "
                        "d'attente\" mais aucun compte d'attente n'a été "
                        "renseigné. Retournez à l'étape de configuration."
                    ))
                suspense_keys = list(unbalanced_keys)

        log = self.env['fec.import.log'].create({
            'company_id': self.company_id.id,
            'file_name': self.file_name,
            'file_data': self.file_data,
            'nb_lines_total': len(rows),
        })

        nb_acc = self._ensure_accounts(rows)
        nb_jour = self._ensure_journals(rows)
        nb_part = self._ensure_partners(rows)
        moves, nb_normalized = self._create_moves(
            moves_dict, log, suspense_keys=suspense_keys
        )

        if self.post_moves:
            moves.action_post()

        # Construction du rapport
        notes_parts = []
        if shifted_count:
            notes_parts.append(_(
                "%d ligne(s) mal alignée(s) auto-corrigée(s) (bug Sage)."
                " Conditions : Debit non-numérique + EcritureLib est une "
                "date + Credit numérique.",
                shifted_count
            ))
            for s in shifted_samples[:10]:
                notes_parts.append(
                    "  - Journal %s, compte %s : libellé=%r, date=%s" % (
                        s['journal'], s['compte'],
                        s['libelle_orig'][:40], s['date_corrigee']
                    ))
            if shifted_count > len(shifted_samples):
                notes_parts.append(
                    "  ... et %d autre(s)" % (shifted_count - len(shifted_samples)))
            notes_parts.append("")  # ligne vide de séparation

        if nb_normalized:
            storno_active = bool(
                getattr(self.company_id, 'account_storno', False))
            if storno_active:
                notes_parts.append(_(
                    "%d ligne(s) avec montant négatif (extournes Sage) "
                    "importées TELLES QUELLES. Le mode storno est activé "
                    "sur la société (account_storno = True), les négatifs "
                    "sont préservés à l'identique.",
                    nb_normalized
                ))
            else:
                notes_parts.append(_(
                    "%d ligne(s) avec montant négatif normalisé(s) "
                    "(extournes Sage). Le NET (debit - credit) a été "
                    "préservé en inversant le signe vers la colonne "
                    "opposée, pour respecter la contrainte Odoo "
                    "(debit >= 0, credit >= 0). Activez le mode storno "
                    "sur la société pour conserver les négatifs.",
                    nb_normalized
                ))
            notes_parts.append("")

        if skipped_keys:
            notes_parts.append(
                _("%d pièces déséquilibrées IGNORÉES :", len(skipped_keys)))
            for k in skipped_keys[:50]:  # max 50 pour éviter de saturer
                lines = self._group_by_move(rows).get(k, [])
                debit = sum(_parse_amount(l.get('Debit')) for l in lines)
                credit = sum(_parse_amount(l.get('Credit')) for l in lines)
                notes_parts.append("  - %s : D=%s C=%s écart=%s" % (
                    ' / '.join(str(x) for x in k),
                    '{:,.2f}'.format(debit),
                    '{:,.2f}'.format(credit),
                    '{:,.2f}'.format(debit - credit),
                ))
            if len(skipped_keys) > 50:
                notes_parts.append("  ... et %d autres" % (len(skipped_keys) - 50))

        if suspense_keys:
            notes_parts.append(_(
                "%d pièces équilibrées via le compte d'attente %s.",
                len(suspense_keys), self.suspense_account_id.code))

        log.write({
            'state': 'done',
            'nb_moves_created': len(moves),
            'nb_accounts_created': nb_acc,
            'nb_partners_created': nb_part,
            'nb_journals_created': nb_jour,
            'notes': '\n'.join(notes_parts) if notes_parts else False,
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

        # ------------------------------------------------------------------
        # Auto-correction des lignes mal alignées (bug d'export Sage)
        # ------------------------------------------------------------------
        # On applique 3 conditions strictes pour ne corriger QUE les lignes
        # manifestement décalées par Sage. Sur un fichier FEC propre, aucune
        # ligne ne matche.
        shifted_count = 0
        shifted_samples = []  # garde les 20 premiers cas pour le rapport
        if self.auto_fix_shifted_rows:
            fixed_rows = []
            for r in rows:
                if _is_shifted_row(r):
                    if len(shifted_samples) < 20:
                        shifted_samples.append({
                            'compte': _clean(r.get('CompteNum')),
                            'journal': _clean(r.get('JournalCode')),
                            'libelle_orig': _clean(r.get('Debit')),
                            'date_corrigee': _clean(r.get('EcritureLib')),
                        })
                    shifted_count += 1
                    fixed_rows.append(_shift_row(r))
                else:
                    fixed_rows.append(r)
            rows = fixed_rows
            if shifted_count:
                _logger.info(
                    "FEC import : %d lignes mal alignées détectées et "
                    "auto-corrigées (bug Sage).", shifted_count
                )

        return rows, sep, enc, shifted_count, shifted_samples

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
    def _get_row_date(self, row):
        """Renvoie la date à utiliser pour cette ligne, selon la priorité
        choisie dans le wizard (date_priority).

        - 'piece'    : PieceDate prioritaire, fallback EcritureDate
        - 'ecriture' : EcritureDate prioritaire, fallback PieceDate (norme FEC)

        Renvoie une chaîne nettoyée (cf. _clean) — utilisée pour la clé de
        regroupement. Pour obtenir un date Python, utiliser _get_row_date_obj.
        """
        if (self.date_priority or 'ecriture') == 'piece':
            return _clean(row.get('PieceDate')) or _clean(row.get('EcritureDate'))
        return _clean(row.get('EcritureDate')) or _clean(row.get('PieceDate'))

    def _get_row_date_obj(self, row):
        """Version 'date Python' de _get_row_date, pour la création
        d'account.move."""
        if (self.date_priority or 'ecriture') == 'piece':
            return (_parse_date(row.get('PieceDate'))
                    or _parse_date(row.get('EcritureDate')))
        return (_parse_date(row.get('EcritureDate'))
                or _parse_date(row.get('PieceDate')))

    def _is_opening_move(self, row):
        """Détecte si une ligne fait partie d'une écriture d'ouverture
        (report de bilan N-1 → N).

        Note : `row` est ici un dict après remappage Sage → FEC
        (cf. _normalize_row_keys), donc les clés sont au format
        norme FEC : `JournalLib`, `EcritureLib`, etc.

        Plusieurs conventions Sage / OHADA acceptées :
        - JournalLib contient « OUVERTUR » (ex. « ECRITURES D'OUVERTURES »)
        - EcritureLib contient « REPORT », « A NOUVEAU », « À NOUVEAU »
        """
        lib_journal = (row.get('JournalLib') or '').upper()
        lib_ecriture = (row.get('EcritureLib') or '').upper()
        if 'OUVERTUR' in lib_journal:
            return True
        for keyword in ('REPORT', 'A NOUVEAU', 'A-NOUVEAU', 'À NOUVEAU',
                        'À-NOUVEAU'):
            if keyword in lib_ecriture:
                return True
        return False

    def _move_key(self, row):
        """Une pièce comptable, selon la stratégie de regroupement choisie.

        Trois stratégies disponibles :
        - ecriture_num : (Journal, EcritureNum, Date) — norme FEC
        - piece_ref    : (Journal, RefPiece) — pour fichiers où EcritureNum
          est toujours à 0 (cas Sage)
        - piece_ref_date : (Journal, RefPiece, Date) — variante stricte

        La "Date" utilisée respecte la priorité définie dans le champ
        ``date_priority`` du wizard (EcritureDate ou PieceDate prioritaire).
        """
        journal = _clean(row.get('JournalCode'))
        strategy = self.grouping_strategy or 'ecriture_num'
        row_date = self._get_row_date(row)

        if strategy == 'piece_ref':
            ref = _clean(row.get('PieceRef'))
            # Si pas de RefPiece, on retombe sur EcritureNum + Date pour ne
            # pas tout fusionner
            if not ref:
                return (journal, '_noref_',
                        _clean(row.get('EcritureNum')),
                        row_date)
            return (journal, ref)

        if strategy == 'piece_ref_date':
            ref = _clean(row.get('PieceRef'))
            if not ref:
                return (journal, '_noref_',
                        _clean(row.get('EcritureNum')), row_date)
            return (journal, ref, row_date)

        # Par défaut : norme FEC (mais avec date_priority respectée).
        # Particularité Sage : EcritureNum est souvent à "0" pour
        # toutes les lignes (pas un vrai compteur). Dans ce cas on
        # bascule sur PieceRef.
        # Subtilité supplémentaire : quand on retombe sur PieceRef
        # (parce qu'EcritureNum n'est pas un identifiant fiable), on
        # NE met PAS la date dans la clé. Raison : Sage met parfois
        # des EcritureDate différentes sur les lignes d'une même
        # pièce (re-validation par exemple), ce qui les ferait
        # apparaître comme des pièces distinctes et déséquilibrées.
        # PieceRef étant censé être unique par pièce (souvent il
        # encode déjà la date), c'est lui qui fait foi.
        ecriture_num = _clean(row.get('EcritureNum'))
        if ecriture_num == '0':
            ecriture_num = ''
        if ecriture_num:
            return (journal, ecriture_num, row_date)
        piece_ref = _clean(row.get('PieceRef'))
        if piece_ref:
            return (journal, piece_ref)
        # Aucun des deux : on retombe sur Journal + Date pour ne pas
        # tout amalgamer.
        return (journal, '_noref_', row_date)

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
        # Construit l'index courant pour appliquer la même stratégie de
        # matching que _create_moves : un journal trouvable par libellé ne
        # sera PAS recréé.
        index = self._build_journal_index()

        codes_libs = {}
        for r in rows:
            code = _clean(r.get('JournalCode'))
            lib = _clean(r.get('JournalLib'))
            if not code:
                continue
            # Si le journal est résolu par la stratégie courante, on saute
            if self._resolve_journal(code, lib, index):
                continue
            if code not in codes_libs:
                codes_libs[code] = lib or code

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
    # Matching des journaux : index et résolution
    # ==================================================================
    def _build_journal_index(self):
        """Construit un index des journaux Odoo de la société courante,
        utilisable pour le matching par libellé ou par code.

        Renvoie un dict :
            {
                'by_code': { 'VTE': journal_id, ... },
                'by_label': { 'VENTES': journal_id, ... },  # label normalisé
            }
        Le label est normalisé via _normalize_journal_label (insensible
        à la casse, aux accents et aux espaces multiples).
        """
        Journal = self.env['account.journal'].with_company(self.company_id)
        all_journals = Journal.search([])
        by_code = {}
        by_label = {}
        for j in all_journals:
            if j.code:
                by_code[j.code] = j.id
            if j.name:
                norm = _normalize_journal_label(j.name)
                if norm and norm not in by_label:
                    by_label[norm] = j.id
                elif norm and by_label.get(norm) != j.id:
                    _logger.warning(
                        "Plusieurs journaux Odoo ont le même libellé "
                        "normalisé %r : %s et %s. Le matching par "
                        "LibJournal pourrait être ambigu.",
                        norm, by_label[norm], j.id
                    )
        return {'by_code': by_code, 'by_label': by_label}

    def _resolve_journal(self, journal_code, journal_lib, index):
        """Résout un (CodeJournal, LibJournal) du FEC vers un journal Odoo
        existant, selon la stratégie self.journal_match_strategy.

        :return: journal_id (int) ou False si non trouvé.
        """
        strategy = self.journal_match_strategy or 'lib_first'
        code = _clean(journal_code)
        norm_label = _normalize_journal_label(journal_lib)

        def by_code():
            return index['by_code'].get(code) if code else False

        def by_label():
            return index['by_label'].get(norm_label) if norm_label else False

        if strategy == 'lib_first':
            return by_label() or by_code()
        if strategy == 'code_first':
            return by_code() or by_label()
        if strategy == 'lib_only':
            return by_label()
        if strategy == 'code_only':
            return by_code()
        return False

    # ==================================================================
    # Création des pièces comptables
    # ==================================================================
    def _create_moves(self, moves_dict, log, suspense_keys=None):
        """Crée les pièces account.move à partir du dict des pièces groupées.

        :param moves_dict: dict { move_key: [rows] } où move_key dépend de
            la stratégie de regroupement (tuple de longueur variable).
        :param log: fec.import.log courant.
        :param suspense_keys: liste optionnelle de clés pour lesquelles il
            faut ajouter une ligne d'équilibrage sur le compte d'attente.
        """
        suspense_keys = set(suspense_keys or [])
        Move = self.env['account.move'].with_company(self.company_id)
        accounts = {a.code: a.id for a in
                    self.env['account.account']
                    .with_company(self.company_id).search([])}
        # Index des journaux Odoo (par code et par libellé normalisé)
        # pour matcher selon la stratégie choisie (journal_match_strategy).
        journal_index = self._build_journal_index()
        partners = {p.ref: p.id for p in
                    self.env['res.partner']
                    .search([('ref', '!=', False)])}

        suspense_id = (self.suspense_account_id.id
                       if self.suspense_account_id else False)

        # Mode « comptabilité storno » : si la société autorise les
        # montants négatifs sur account.move.line (champ account_storno
        # ajouté par le module account_storno_reversal_update), on
        # n'applique PAS la normalisation : on laisse les extournes
        # Sage telles quelles, dans leur présentation d'origine.
        storno_enabled = bool(
            getattr(self.company_id, 'account_storno', False))

        # Compteur de lignes : soit normalisées (mode standard), soit
        # passées telles quelles avec valeur négative (mode storno).
        nb_normalized = 0

        all_moves = self.env['account.move']
        for move_key, lines in moves_dict.items():
            # On résout le journal sur la 1re ligne (toutes les lignes d'une
            # même pièce ont le même JournalCode/JournalLib).
            first = lines[0] if lines else {}
            journal_id = self._resolve_journal(
                first.get('JournalCode'),
                first.get('JournalLib'),
                journal_index,
            )
            if not journal_id:
                continue

            # Date : selon la priorité définie dans le wizard
            # (date_priority : 'piece' ou 'ecriture')
            move_date = self._get_row_date_obj(lines[0]) or \
                        fields.Date.context_today(self)

            # Convention SYSCOHADA : si l'écriture est un report
            # d'ouverture et que la date est le 1er janvier, on bascule
            # au 31/12 de l'année précédente.
            if (self.opening_to_prev_year_end
                    and move_date
                    and move_date.month == 1 and move_date.day == 1
                    and self._is_opening_move(first)):
                from datetime import timedelta
                move_date = move_date - timedelta(days=1)

            # Référence et N° d'écriture FEC
            piece_ref = _clean(lines[0].get('PieceRef'))
            ecriture_num = _clean(lines[0].get('EcritureNum'))

            move_lines = []
            total_debit = 0.0
            total_credit = 0.0
            for l in lines:
                code = _clean(l.get('CompteNum'))
                acc_id = accounts.get(code)
                if not acc_id:
                    continue
                partner_ref = _clean(l.get('CompAuxNum'))
                partner_id = partners.get(partner_ref) if partner_ref else False
                debit = _parse_amount(l.get('Debit'))
                credit = _parse_amount(l.get('Credit'))

                # Gestion des montants négatifs (extournes Sage) :
                # - En mode storno (account_storno = True sur la
                #   société), Odoo accepte les négatifs sur debit /
                #   credit : on les laisse strictement à l'identique
                #   pour préserver la présentation d'origine.
                # - En mode standard, Odoo refuse debit < 0 et
                #   credit < 0 : on bascule le montant sur l'autre
                #   colonne en préservant le NET.
                if debit < 0 or credit < 0:
                    if not storno_enabled:
                        debit, credit = _normalize_amounts(debit, credit)
                    nb_normalized += 1

                total_debit += debit
                total_credit += credit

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

            # Stratégie "compte d'attente" : ajouter une ligne d'équilibrage
            if move_key in suspense_keys and suspense_id:
                ecart = total_debit - total_credit
                if abs(ecart) >= 0.01:
                    # Si débit > crédit, on ajoute du crédit sur le compte
                    # d'attente, et inversement
                    if ecart > 0:
                        suspense_debit, suspense_credit = 0.0, ecart
                    else:
                        suspense_debit, suspense_credit = -ecart, 0.0
                    move_lines.append((0, 0, {
                        'account_id': suspense_id,
                        'name': _("Équilibrage automatique FEC (écart de %s)",
                                  '{:,.2f}'.format(ecart)),
                        'debit': suspense_debit,
                        'credit': suspense_credit,
                    }))

            move = Move.create({
                'journal_id': journal_id,
                'date': move_date,
                'ref': piece_ref or ecriture_num or '/',
                'fec_ecriture_num': ecriture_num,
                'fec_piece_ref': piece_ref,
                'fec_import_id': log.id,
                'line_ids': move_lines,
            })
            all_moves |= move

        return all_moves, nb_normalized

    # ==================================================================
    # Synthèse HTML
    # ==================================================================
    # ==================================================================
    # Balance prévisionnelle (convention Sage : nets par compte)
    # ==================================================================
    def _compute_preview_balance(self, rows):
        """Calcule la balance prévisionnelle (avant import) à partir des
        rows déjà corrigées. Convention française/Sage : un seul des deux
        côtés rempli par compte (le net).

        :return: dict {
            'comptes': liste de dicts { code, lib, ouv_d, ouv_c,
                                        mvt_d, mvt_c, sld_d, sld_c },
            'total_ouv_d', 'total_ouv_c',
            'total_mvt_d', 'total_mvt_c',
            'total_sld_d', 'total_sld_c',
        }
        Les soldes initiaux sont ceux des lignes du journal "ECRITURES
        D'OUVERTURES" ; tout le reste est compté en mouvements.
        """
        from collections import defaultdict
        comptes = defaultdict(lambda: {
            'lib': '',
            'si_debit_brut': 0.0, 'si_credit_brut': 0.0,
            'mvt_debit': 0.0, 'mvt_credit': 0.0,
        })

        for r in rows:
            code = _clean(r.get('CompteNum'))
            if not code:
                continue
            lib = _clean(r.get('CompteLib'))
            jlib = _clean(r.get('JournalLib')).upper()

            d = _parse_amount(r.get('Debit'))
            c = _parse_amount(r.get('Credit'))
            # Normalisation pour aligner la balance prévisionnelle sur ce
            # qui sera réellement créé dans Odoo
            if d < 0 or c < 0:
                d, c = _normalize_amounts(d, c)

            if lib and not comptes[code]['lib']:
                comptes[code]['lib'] = lib

            if jlib == "ECRITURES D'OUVERTURES":
                comptes[code]['si_debit_brut'] += d
                comptes[code]['si_credit_brut'] += c
            else:
                comptes[code]['mvt_debit'] += d
                comptes[code]['mvt_credit'] += c

        # Convention Sage : on solde compte par compte
        rows_out = []
        total_ouv_d = total_ouv_c = 0.0
        total_mvt_d = total_mvt_c = 0.0
        total_sld_d = total_sld_c = 0.0
        for code in sorted(comptes.keys()):
            b = comptes[code]
            net_si = b['si_debit_brut'] - b['si_credit_brut']
            ouv_d = net_si if net_si > 0 else 0.0
            ouv_c = -net_si if net_si < 0 else 0.0

            mvt_d = b['mvt_debit']
            mvt_c = b['mvt_credit']

            net_sf = (b['si_debit_brut'] + mvt_d) - (b['si_credit_brut'] + mvt_c)
            sld_d = net_sf if net_sf > 0 else 0.0
            sld_c = -net_sf if net_sf < 0 else 0.0

            rows_out.append({
                'code': code, 'lib': b['lib'],
                'ouv_d': ouv_d, 'ouv_c': ouv_c,
                'mvt_d': mvt_d, 'mvt_c': mvt_c,
                'sld_d': sld_d, 'sld_c': sld_c,
            })
            total_ouv_d += ouv_d; total_ouv_c += ouv_c
            total_mvt_d += mvt_d; total_mvt_c += mvt_c
            total_sld_d += sld_d; total_sld_c += sld_c

        return {
            'comptes': rows_out,
            'total_ouv_d': total_ouv_d, 'total_ouv_c': total_ouv_c,
            'total_mvt_d': total_mvt_d, 'total_mvt_c': total_mvt_c,
            'total_sld_d': total_sld_d, 'total_sld_c': total_sld_c,
        }

    @staticmethod
    def _fmt(v):
        """Format monétaire pour l'aperçu HTML (séparateur d'espace, pas
        de décimales pour F CFA)."""
        if not v:
            return '-'
        return '{:,.0f}'.format(v).replace(',', ' ')

    def _build_balance_html(self, balance):
        """Construit la section HTML 'Balance prévisionnelle' insérée
        dans l'aperçu d'analyse."""
        b = balance
        ecart_ouv = b['total_ouv_d'] - b['total_ouv_c']
        ecart_mvt = b['total_mvt_d'] - b['total_mvt_c']
        ecart_sld = b['total_sld_d'] - b['total_sld_c']
        css_e = lambda v: 'color:#388e3c;font-weight:bold' if abs(v) < 0.01 \
                          else 'color:#d32f2f;font-weight:bold'

        out = []
        out.append('<h3 style="margin-top:18px;color:#1F4E78">'
                   '📊 Balance prévisionnelle (convention Sage)</h3>')
        out.append('<p style="font-size:0.9em;color:#555;margin:0 0 8px 0">'
                   'Aperçu de la balance qui sera créée dans Odoo après import. '
                   'Un seul des deux côtés est rempli par compte (net soldé), '
                   'comme dans une balance Sage.</p>')

        out.append('<table style="border-collapse:collapse;width:100%;'
                   'font-size:0.9em">')
        out.append('<thead><tr style="background:#1F4E78;color:white">'
                   '<th style="padding:6px;text-align:left">&nbsp;</th>'
                   '<th style="padding:6px;text-align:right">Total Débit</th>'
                   '<th style="padding:6px;text-align:right">Total Crédit</th>'
                   '<th style="padding:6px;text-align:right">Écart</th>'
                   '</tr></thead><tbody>')

        for label, td, tc, ec in [
            ('Soldes d\'ouverture',  b['total_ouv_d'], b['total_ouv_c'], ecart_ouv),
            ('Mouvements (exercice)', b['total_mvt_d'], b['total_mvt_c'], ecart_mvt),
            ('Soldes finaux',         b['total_sld_d'], b['total_sld_c'], ecart_sld),
        ]:
            out.append('<tr style="border-bottom:1px solid #ddd">'
                       '<td style="padding:6px"><b>%s</b></td>'
                       '<td style="padding:6px;text-align:right">%s</td>'
                       '<td style="padding:6px;text-align:right">%s</td>'
                       '<td style="padding:6px;text-align:right;%s">%s</td>'
                       '</tr>' % (
                           label, self._fmt(td), self._fmt(tc),
                           css_e(ec), self._fmt(ec)
                       ))
        out.append('</tbody></table>')

        out.append('<p style="margin-top:8px"><b>%d comptes</b> mouvementés.</p>'
                   % len(b['comptes']))

        # Top 10 comptes par solde final (en valeur absolue)
        top = sorted(b['comptes'],
                     key=lambda x: -(abs(x['sld_d']) + abs(x['sld_c'])))[:10]
        if top:
            out.append('<details><summary style="cursor:pointer;'
                       'color:#1F4E78"><b>Top 10 comptes (solde final '
                       'le plus élevé)</b> &mdash; cliquer pour déplier'
                       '</summary>')
            out.append('<table style="border-collapse:collapse;width:100%;'
                       'font-size:0.85em;margin-top:8px">')
            out.append('<thead><tr style="background:#f0f0f0">'
                       '<th style="padding:4px;text-align:left">Compte</th>'
                       '<th style="padding:4px;text-align:left">Libellé</th>'
                       '<th style="padding:4px;text-align:right">Sld Final D</th>'
                       '<th style="padding:4px;text-align:right">Sld Final C</th>'
                       '</tr></thead><tbody>')
            for c in top:
                out.append('<tr style="border-bottom:1px solid #eee">'
                           '<td style="padding:4px"><code>%s</code></td>'
                           '<td style="padding:4px">%s</td>'
                           '<td style="padding:4px;text-align:right">%s</td>'
                           '<td style="padding:4px;text-align:right">%s</td>'
                           '</tr>' % (
                               c['code'], (c['lib'] or '')[:50],
                               self._fmt(c['sld_d']), self._fmt(c['sld_c'])
                           ))
            out.append('</tbody></table></details>')

        return ''.join(out)

    def _build_summary_html(self, rows, sep, enc, moves_dict, unbalanced,
                            missing_accounts, missing_journals, missing_partners,
                            shifted_count=0, shifted_samples=None,
                            nb_negatives=0, balance=None):
        shifted_samples = shifted_samples or []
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
        # Information sur la date utilisée pour la pièce
        if (self.date_priority or 'ecriture') == 'piece':
            html.write('<li>Date utilisée : <b>PieceDate</b> '
                       '(fallback sur EcritureDate si vide)</li>')
        else:
            html.write('<li>Date utilisée : <b>EcritureDate</b> '
                       '(fallback sur PieceDate si vide)</li>')
        html.write('</ul>')

        # ------------------------------------------------------------------
        # Section auto-correction (visible UNIQUEMENT si des lignes ont été
        # corrigées). Sur un FEC propre, cette section reste invisible.
        # ------------------------------------------------------------------
        if shifted_count:
            html.write('<h3 style="color:#b87000">'
                       '🔧 Lignes auto-corrigées (décalage Sage)</h3>')
            html.write('<div style="background:#fff8e1;border-left:4px solid '
                       '#b87000;padding:8px 12px;">')
            html.write('<p><b>%d ligne(s)</b> ont été détectées comme '
                       'mal alignées et redressées automatiquement.</p>' %
                       shifted_count)
            # Comptes concernés
            comptes_concernes = sorted({s['compte'] for s in shifted_samples
                                         if s.get('compte')})
            journaux_concernes = sorted({s['journal'] for s in shifted_samples
                                          if s.get('journal')})
            html.write('<ul>')
            if comptes_concernes:
                html.write('<li>Comptes concernés : %s</li>' %
                           ', '.join(comptes_concernes[:10]))
            if journaux_concernes:
                html.write('<li>Journaux concernés : %s</li>' %
                           ', '.join(journaux_concernes[:10]))
            html.write('</ul>')
            html.write('<p style="font-size:0.9em;color:#555">'
                       'Si ce nombre vous semble anormalement élevé, '
                       'décochez l\'option "Auto-corriger les lignes mal '
                       'alignées" et relancez l\'analyse pour comparer.</p>')
            html.write('</div>')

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

            # Détail des pièces déséquilibrées : utile pour identifier
            # si c'est un défaut de regroupement (changer la stratégie)
            # ou un vrai trou dans les données Sage.
            moves_dict = self._group_by_move(rows)
            details = []
            for k in unbalanced:
                lines_k = moves_dict.get(k, [])
                d = sum(_parse_amount(l.get('Debit')) for l in lines_k)
                c = sum(_parse_amount(l.get('Credit')) for l in lines_k)
                details.append((k, d, c, d - c, lines_k))
            # Tri par |écart| décroissant pour voir d'abord les pires.
            details.sort(key=lambda x: -abs(x[3]))

            # Échappement HTML minimal pour les libellés (peuvent contenir
            # &, <, > issus du fichier Sage).
            def esc(value):
                return (str(value or '')
                        .replace('&', '&amp;')
                        .replace('<', '&lt;')
                        .replace('>', '&gt;'))

            # --------------------------------------------------------------
            # (1) Tableau de synthèse — une ligne par pièce déséquilibrée.
            #     Ouvert par défaut (attribut "open") pour être visible
            #     immédiatement.
            # --------------------------------------------------------------
            html.write('<details open style="margin-top:10px">')
            html.write('<summary style="cursor:pointer;color:#c2185b">'
                       '<b>Synthèse des %d pièces déséquilibrées</b> '
                       '(triées par écart absolu décroissant)</summary>'
                       % len(details))
            html.write('<table style="border-collapse:collapse;'
                       'margin-top:8px;font-size:0.9em">')
            html.write('<tr style="background:#fce4ec">'
                       '<th style="border:1px solid #ccc;padding:4px 8px">Clé pièce</th>'
                       '<th style="border:1px solid #ccc;padding:4px 8px">Lignes</th>'
                       '<th style="border:1px solid #ccc;padding:4px 8px;text-align:right">Débit</th>'
                       '<th style="border:1px solid #ccc;padding:4px 8px;text-align:right">Crédit</th>'
                       '<th style="border:1px solid #ccc;padding:4px 8px;text-align:right">Écart</th>'
                       '</tr>')
            for key, d, c, ecart_k, lines_k in details[:50]:
                key_str = ' / '.join(str(x) for x in key)
                html.write('<tr>')
                html.write('<td style="border:1px solid #ccc;padding:4px 8px;font-family:monospace">%s</td>'
                           % esc(key_str))
                html.write('<td style="border:1px solid #ccc;padding:4px 8px;text-align:right">%d</td>'
                           % len(lines_k))
                html.write('<td style="border:1px solid #ccc;padding:4px 8px;text-align:right">%s</td>'
                           % '{:,.2f}'.format(d))
                html.write('<td style="border:1px solid #ccc;padding:4px 8px;text-align:right">%s</td>'
                           % '{:,.2f}'.format(c))
                html.write('<td style="border:1px solid #ccc;padding:4px 8px;text-align:right;color:red"><b>%s</b></td>'
                           % '{:,.2f}'.format(ecart_k))
                html.write('</tr>')
            html.write('</table>')
            if len(details) > 50:
                html.write('<p style="color:#666;font-style:italic">'
                           '… et %d autre(s) pièce(s) non listée(s)</p>'
                           % (len(details) - 50))
            html.write('</details>')

            # --------------------------------------------------------------
            # (2) Détail LIGNE PAR LIGNE des écritures déséquilibrées :
            #     pour chaque pièce, on affiche les écritures (compte,
            #     libellé, date, débit, crédit) afin de repérer exactement
            #     la/les ligne(s) qui causent le déséquilibre.
            # --------------------------------------------------------------
            MAX_PIECES_DETAIL = 20
            html.write('<details open style="margin-top:10px">')
            html.write('<summary style="cursor:pointer;color:#c2185b">'
                       '<b>Écritures déséquilibrées — détail ligne par '
                       'ligne</b></summary>')
            for key, d, c, ecart_k, lines_k in details[:MAX_PIECES_DETAIL]:
                key_str = ' / '.join(str(x) for x in key)
                html.write('<div style="margin-top:10px;border:1px solid '
                           '#f8bbd0;border-radius:4px;overflow:hidden">')
                html.write('<div style="background:#fce4ec;padding:5px 8px;'
                           'font-size:0.9em">'
                           '<b>Pièce %s</b> &mdash; Débit %s / Crédit %s / '
                           'Écart <span style="color:red;font-weight:bold">'
                           '%s</span></div>' % (
                               esc(key_str),
                               '{:,.2f}'.format(d), '{:,.2f}'.format(c),
                               '{:,.2f}'.format(ecart_k)))
                html.write('<table style="border-collapse:collapse;'
                           'width:100%;font-size:0.85em">')
                html.write('<tr style="background:#f5f5f5">'
                           '<th style="border:1px solid #e0e0e0;padding:3px 6px;text-align:left">Compte</th>'
                           '<th style="border:1px solid #e0e0e0;padding:3px 6px;text-align:left">Libellé</th>'
                           '<th style="border:1px solid #e0e0e0;padding:3px 6px">Date</th>'
                           '<th style="border:1px solid #e0e0e0;padding:3px 6px;text-align:right">Débit</th>'
                           '<th style="border:1px solid #e0e0e0;padding:3px 6px;text-align:right">Crédit</th>'
                           '</tr>')
                for l in lines_k:
                    compte = _clean(l.get('CompteNum'))
                    compte_lib = _clean(l.get('CompteLib'))
                    libelle = _clean(l.get('EcritureLib'))
                    date_l = self._get_row_date(l)
                    dl = _parse_amount(l.get('Debit'))
                    cl = _parse_amount(l.get('Credit'))
                    compte_txt = compte
                    if compte_lib:
                        compte_txt = '%s — %s' % (compte, compte_lib)
                    html.write('<tr>')
                    html.write('<td style="border:1px solid #e0e0e0;padding:3px 6px;font-family:monospace">%s</td>'
                               % esc(compte_txt))
                    html.write('<td style="border:1px solid #e0e0e0;padding:3px 6px">%s</td>'
                               % esc(libelle))
                    html.write('<td style="border:1px solid #e0e0e0;padding:3px 6px;text-align:center">%s</td>'
                               % esc(date_l))
                    html.write('<td style="border:1px solid #e0e0e0;padding:3px 6px;text-align:right">%s</td>'
                               % ('{:,.2f}'.format(dl) if dl else '-'))
                    html.write('<td style="border:1px solid #e0e0e0;padding:3px 6px;text-align:right">%s</td>'
                               % ('{:,.2f}'.format(cl) if cl else '-'))
                    html.write('</tr>')
                html.write('</table></div>')
            if len(details) > MAX_PIECES_DETAIL:
                html.write('<p style="color:#666;font-style:italic;margin-top:8px">'
                           '… et %d autre(s) pièce(s) non détaillée(s) ici '
                           '(voir la synthèse ci-dessus).</p>'
                           % (len(details) - MAX_PIECES_DETAIL))
            html.write('</details>')

            html.write('<p style="color:#666;font-size:0.9em">'
                       'Si toutes les clés se ressemblent ou si les écarts '
                       'sont anormaux, essayez une autre stratégie de '
                       'regroupement (par exemple « Par référence de pièce + '
                       'date »). Sinon ce sont sans doute de vraies '
                       'incohérences à corriger côté Sage.</p>')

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

        # ------------------------------------------------------------------
        # Section Montants négatifs (selon le mode storno de la société)
        # ------------------------------------------------------------------
        if nb_negatives:
            storno_active = bool(
                getattr(self.company_id, 'account_storno', False))
            if storno_active:
                html.write('<h3 style="color:#1b5e20">'
                           '✓ Montants négatifs préservés (mode storno)</h3>')
                html.write('<div style="background:#e8f5e9;border-left:4px solid '
                           '#1b5e20;padding:8px 12px;">')
                html.write('<p><b>%d ligne(s)</b> avec montant négatif (extournes '
                           'Sage) seront importées <b>telles quelles</b>, dans '
                           'leur présentation d\'origine.</p>' % nb_negatives)
                html.write('<p style="font-size:0.9em;color:#555;margin:0">'
                           'La société a le mode storno activé '
                           '(<code>account_storno = True</code>) : Odoo '
                           'accepte les négatifs sur '
                           '<code>account.move.line.debit</code> et '
                           '<code>credit</code>.</p>')
                html.write('</div>')
            else:
                html.write('<h3 style="color:#0d47a1">'
                           '⇄ Montants négatifs normalisés</h3>')
                html.write('<div style="background:#e3f2fd;border-left:4px solid '
                           '#0d47a1;padding:8px 12px;">')
                html.write('<p><b>%d ligne(s)</b> avec montant négatif (extournes '
                           'Sage). Ces montants seront automatiquement basculés '
                           'vers la colonne opposée à l\'import (le NET débit-crédit '
                           'reste strictement préservé).</p>' % nb_negatives)
                html.write('<p style="font-size:0.9em;color:#555;margin:0">'
                           'Cette normalisation est appliquée car Odoo refuse '
                           'par défaut les valeurs négatives sur '
                           '<code>account.move.line.debit</code> et '
                           '<code>credit</code>. Activez le mode storno sur '
                           'la société (module <i>account_storno_reversal_update</i>) '
                           'pour conserver les négatifs à l\'identique.</p>')
                html.write('</div>')

        # ------------------------------------------------------------------
        # Section Balance prévisionnelle (convention Sage)
        # ------------------------------------------------------------------
        if balance:
            html.write(self._build_balance_html(balance))

        html.write('</div>')
        return html.getvalue()
