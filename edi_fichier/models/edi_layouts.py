# -*- coding: utf-8 -*-
"""Disposition des colonnes de la feuille « SAISIE » pour chaque annexe.

Module en Python pur (aucune dépendance Odoo) afin de pouvoir être testé
hors serveur. Chaque fonction ``row_<type>`` reçoit un dict de valeurs
« plates » (voir ``edi.declaration.line._edi_values``) et renvoie le
dict ``{colonne: (type, valeur)}`` attendu par ``edi_xlsm_filler``.

Règles communes à tous les classeurs DGI :

* en-tête : C9 = IFU déclarant, C11 = année, C13 = mois (texte) ;
* première ligne de données : 17 ;
* les colonnes marquées « calcul » dans le classeur contiennent des
  formules : on ne les écrit JAMAIS (elles sont préservées par le
  moteur de remplissage) ;
* les dates sont écrites en texte ``JJ/MM/AAAA`` : la feuille TradXML
  applique ``TEXT(cellule, "JJ/MM/AAAA")`` qui renvoie le texte tel
  quel, indépendamment des paramètres régionaux d'Excel.
"""


def _date(value):
    return value.strftime('%d/%m/%Y') if value else ''


def _s(value):
    return ('str', (value or '').strip() if isinstance(value, str) else (value or ''))


def _n(value, digits=2):
    return ('num', round(float(value or 0.0), digits))


# ---------------------------------------------------------------------------
# Annexe AIB : B IFU, C nom, D réf, E date, F nature, G base, H taux,
#              I = G*H (formule), J période de régularisation (facultatif)
# ---------------------------------------------------------------------------
def row_aib(v):
    return {
        'B': _s(v.get('ifu')),
        'C': _s(v.get('partner_name')),
        'D': _s(v.get('invoice_number')),
        'E': _s(_date(v.get('invoice_date'))),
        'F': _s(v.get('edi_nature')),
        'G': _n(v.get('base_amount')),
        'H': _n(float(v.get('taux_aib') or '0'), 4),
    }


# ---------------------------------------------------------------------------
# Annexe TVA : B IFU, C nom, D réf, E date, F nature, G nature du bien,
#              H prix HT, I/J formules, K prorata, L formule
# ---------------------------------------------------------------------------
def row_tva(v):
    row = {
        'B': _s(v.get('ifu')),
        'C': _s(v.get('partner_name')),
        'D': _s(v.get('invoice_number')),
        'E': _s(_date(v.get('invoice_date'))),
        'F': _s(v.get('edi_nature')),
        'H': _n(v.get('base_amount')),
        'K': _n(v.get('prorata') or 0.0, 4),
    }
    if v.get('nature_bien'):
        row['G'] = _s(v.get('nature_bien'))
    return row


# ---------------------------------------------------------------------------
# Annexe TVATE : B nom, C réf, D date, E montant HT, F = E*0.18 (formule),
#                G taux de prélèvement (1 = totalité), H = F*G (formule)
# ---------------------------------------------------------------------------
def row_tvate(v):
    return {
        'B': _s(v.get('partner_name')),
        'C': _s(v.get('invoice_number')),
        'D': _s(_date(v.get('invoice_date'))),
        'E': _n(v.get('base_amount')),
        'G': _n(v.get('taux_retenue') or 0.0, 4),
    }


# ---------------------------------------------------------------------------
# Annexe PRNR : B raison sociale, C pays, D adresse, E réf, F date,
#               G montant des prestations, H montant de la retenue (saisi)
# ---------------------------------------------------------------------------
def row_prnr(v):
    return {
        'B': _s(v.get('partner_name')),
        'C': _s(v.get('country_name')),
        'D': _s(v.get('address')),
        'E': _s(v.get('invoice_number')),
        'F': _s(_date(v.get('invoice_date'))),
        'G': _n(v.get('base_amount')),
        'H': _n(v.get('tax_amount')),
    }


# ---------------------------------------------------------------------------
# Annexe RIRF : B IFU propriétaire, C nom, D adresse immeuble, E réf bail,
#               F loyers versés, G taux, H début, I fin, J = F*G (formule)
# ---------------------------------------------------------------------------
def row_rirf(v):
    return {
        'B': _s(v.get('ifu')),
        'C': _s(v.get('partner_name')),
        'D': _s(v.get('address')),
        'E': _s(v.get('invoice_number')),
        'F': _n(v.get('base_amount')),
        'G': _n(v.get('taux_retenue') or 0.0, 4),
        'H': _s(_date(v.get('period_start'))),
        'I': _s(_date(v.get('period_end'))),
    }


# ---------------------------------------------------------------------------
# Déclaration commune DGI-CNSS (une ligne par salarié) :
#   B n° employeur, C n° CNSS, D IFU, E nom, F prénoms, G nature du
#   contrat, H taux de risque, I embauche, J débauchage, K (vide),
#   L jours assimilés, M rémunération, N rappels, O période rappels,
#   P IDR, Q licenciement, R autres primes, S avantages en nature,
#   T formule, U ITS, V..Z formules, AA assurance maladie
# ---------------------------------------------------------------------------
def row_dgicnss(v):
    row = {
        'B': _s(v.get('employer_number')),
        'C': _s(v.get('ssn')),
        'D': _s(v.get('ifu')),
        'E': _s(v.get('partner_name')),
        'F': _s(v.get('first_name')),
        'G': _s(v.get('contract_nature')),
        'H': _n(v.get('risk_rate') or 0.0, 4),
        'L': ('num', int(v.get('days_assimilated') or 0)),
        'M': _n(v.get('base_amount'), 0),
        'U': _n(v.get('tax_amount'), 0),
        'AA': _n(v.get('health_insurance'), 0),
    }
    if v.get('hire_date'):
        row['I'] = _s(_date(v.get('hire_date')))
    if v.get('leave_date'):
        row['J'] = _s(_date(v.get('leave_date')))
    for col, key in (('N', 'salary_recall'), ('P', 'retirement_indemnity'),
                     ('Q', 'dismissal_indemnity'), ('R', 'other_bonuses'),
                     ('S', 'benefits_in_kind')):
        if v.get(key):
            row[col] = _n(v.get(key), 0)
    if v.get('recall_period'):
        row['O'] = _s(v.get('recall_period'))
    return row


ROW_BUILDERS = {
    'aib': row_aib,
    'tva': row_tva,
    'tvate': row_tvate,
    'prnr': row_prnr,
    'rirf': row_rirf,
    'dgicnss': row_dgicnss,
}

# Champs obligatoires par annexe (colonnes marquées « obligatoire » dans
# la feuille SAISIE, hors colonnes calculées). Les libellés sont pris sur
# les champs du modèle edi.declaration.line au moment du contrôle.
REQUIRED_FIELDS = {
    'aib': ('ifu', 'partner_name', 'invoice_number', 'invoice_date',
            'edi_nature', 'taux_aib'),
    'tva': ('ifu', 'partner_name', 'invoice_number', 'invoice_date',
            'edi_nature'),
    'tvate': ('partner_name', 'invoice_number', 'invoice_date',
              'taux_retenue'),
    'prnr': ('partner_name', 'country_name', 'address', 'invoice_number',
             'invoice_date'),
    'rirf': ('ifu', 'partner_name', 'address', 'invoice_number',
             'taux_retenue', 'period_start', 'period_end'),
    'dgicnss': ('employer_number', 'ifu', 'partner_name', 'first_name',
                'contract_nature', 'days_assimilated'),
}


def build_row(declaration_type, values):
    """Renvoie la ligne SAISIE ``{colonne: (type, valeur)}`` pour une
    annexe donnée."""
    try:
        builder = ROW_BUILDERS[declaration_type]
    except KeyError:
        raise ValueError("Type d'annexe inconnu : %s" % declaration_type)
    return builder(values)
