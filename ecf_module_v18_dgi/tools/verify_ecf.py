# -*- coding: utf-8 -*-
"""
verify_ecf.py - Reconciliation ECF Odoo (.xlsm) vs liasse DGI (.pdf).

Detecte, feuille par feuille :
  * MANQUE   : montant present dans le PDF (reference DGI acceptee) mais
               absent du fichier Odoo  -> le module ne le calcule pas.
  * PARASITE : montant present dans Odoo mais absent du PDF
               -> le module calcule quelque chose en trop / faux.

L'extraction PDF se fait par TABLEAUX (pdfplumber.extract_tables) avec repli
sur le texte, pour ne pas rater une ligne (cf. incident NOTE 16A).

Usage :
    python verify_ecf.py "chemin/liasse.pdf" "chemin/ecf_odoo.xlsm"

Limites :
  * openpyxl lit les valeurs en CACHE : les totaux en formule peuvent
    apparaitre a 0 (ils se recalculent dans Excel). On compare donc surtout
    les valeurs de DETAIL ecrites par le module.
  * Tolerance d'arrondi : +/- 1.
"""
import re
import sys
import unicodedata
import warnings

warnings.simplefilter('ignore')

try:
    import pdfplumber
    import openpyxl
except ImportError:
    sys.exit("Installer d'abord : python -m pip install pdfplumber openpyxl")

# -- Correspondance page PDF -> feuille xlsm (par titre detecte) --------------
SHEET_KEYS = [
    ('BILAN',    ['BILAN']),
    ('RESULTAT', ['COMPTE DE RESULTAT']),
    ('TFT',      ['TABLEAU DES FLUX']),
    ('NOTE 1',   ['NOTE 1 :', 'NOTE 1:']),
    ('NOTE 2',   ['NOTE 2 :', 'NOTE 2:']),
    ('NOTE 3A',  ['NOTE 3A']),
    ('NOTE 3B',  ['NOTE 3B']),
    ('NOTE 3C',  ['NOTE 3C']),
    ('NOTE 3D',  ['NOTE 3D']),
    ('NOTE 4',   ['NOTE 4 :', 'NOTE 4:']),
    ('NOTE 5',   ['NOTE 5 :', 'NOTE 5:']),
    ('NOTE 6',   ['NOTE 6 :', 'NOTE 6:']),
    ('NOTE 7',   ['NOTE 7 :', 'NOTE 7:']),
    ('NOTE 8',   ['NOTE 8 :', 'NOTE 8:']),
    ('NOTE 9',   ['NOTE 9 :', 'NOTE 9:']),
    ('NOTE 10',  ['NOTE 10']),
    ('NOTE 11',  ['NOTE 11']),
    ('NOTE 12',  ['NOTE 12']),
    ('NOTE 13',  ['NOTE 13']),
    ('NOTE 14',  ['NOTE 14']),
    ('NOTE 15A', ['NOTE 15A', 'NOTE 15 A']),
    ('NOTE 16A', ['NOTE 16A', 'NOTE 16 A']),
    ('NOTE 17',  ['NOTE 17']),
    ('NOTE 18',  ['NOTE 18']),
    ('NOTE 19',  ['NOTE 19']),
    ('NOTE 20',  ['NOTE 20']),
    ('NOTE 21',  ['NOTE 21']),
    ('NOTE 22',  ['NOTE 22']),
    ('NOTE 23',  ['NOTE 23']),
    ('NOTE 24',  ['NOTE 24']),
    ('NOTE 25',  ['NOTE 25']),
    ('NOTE 26',  ['NOTE 26']),
    ('NOTE 27A', ['NOTE 27A', 'NOTE 27 A']),
    ('NOTE 27B', ['NOTE 27B', 'NOTE 27 B']),
    ('NOTE 28',  ['NOTE 28']),
    ('NOTE 29',  ['NOTE 29']),
    ('NOTE 30',  ['NOTE 30']),
    ('NOTE 31',  ['NOTE 31']),
    ('NOTE 32',  ['NOTE 32']),
    ('NOTE 33',  ['NOTE 33']),
    ('NOTE 34',  ['NOTE 34']),
]

MIN_ABS = 1000                 # ignore petits codes / durees / annees
MAX_ABS = 100_000_000_000      # ignore IFU & identifiants (> 100 milliards)

# Un montant = 1 a 3 chiffres puis des groupes de EXACTEMENT 3 chiffres
# separes par une espace.  \d{3} empeche d'agglomerer le nombre de la
# colonne suivante (« 6 648 692 12 713 848 » -> 2 nombres distincts).
NUM_RE = re.compile(r'(\()?(-)?(\d{1,3}(?:\s\d{3})+|\d+)(\))?')


def _norm(text):
    """Normalise les espaces speciaux (insecable, fine) en espace simple."""
    if not text:
        return ''
    out = []
    for ch in text:
        if ch.isspace() or unicodedata.category(ch) == 'Zs':
            out.append(' ')
        else:
            out.append(ch)
    return ''.join(out)


def parse_numbers(text):
    """Extrait les montants entiers d'un texte (espaces = milliers)."""
    nums = set()
    text = _norm(text)
    if not text:
        return nums
    for m in NUM_RE.finditer(text):
        paren_open, minus, body, paren_close = m.groups()
        digits = body.replace(' ', '')
        if not digits.isdigit():
            continue
        val = int(digits)
        if minus or (paren_open and paren_close):
            val = -val
        if MIN_ABS <= abs(val) <= MAX_ABS and not (2000 <= val <= 2099):
            nums.add(val)
    return nums


def pdf_sheet_numbers(pdf_path):
    """Retourne {sheet_name: set(montants)} depuis le PDF (par tableaux)."""
    result = {}
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ''
            head = _norm(text[:400]).upper()
            sheet = None
            for name, keys in SHEET_KEYS:
                if any(k.upper() in head for k in keys):
                    sheet = name
                    break
            if not sheet:
                continue
            nums = set()
            for table in page.extract_tables():        # 1) tableaux (robuste)
                for row in table:
                    for cell in row:
                        nums |= parse_numbers(cell)
            nums |= parse_numbers(text)                # 2) repli texte
            result.setdefault(sheet, set())
            result[sheet] |= nums
    return result


_CELL_RE = re.compile(r"\](.+?)'!([A-Z]+)(\d+)$")


def xlsm_sheet_numbers(xlsm_path):
    """Retourne {sheet_name: set(montants)} depuis l'xlsm Odoo.

    Recalcule d'abord les FORMULES avec la lib `formulas` (sinon les
    totaux =SUM(...) seraient lus à 0 dans le cache openpyxl, créant de
    faux « MANQUE »).  Repli openpyxl si `formulas` indisponible/échoue.
    """
    try:
        import formulas
        import warnings as _w
        _w.simplefilter('ignore')
        xl = formulas.ExcelModel().loads(xlsm_path).finish()
        sol = xl.calculate()
        result = {}
        for key, cell in sol.items():
            m = _CELL_RE.search(str(key))
            if not m:
                continue
            sheet = m.group(1)
            try:
                val = cell.value
                while hasattr(val, '__len__') and not isinstance(val, str):
                    val = val[0]
            except Exception:
                continue
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                iv = int(round(val))
                if MIN_ABS <= abs(iv) <= MAX_ABS:
                    result.setdefault(sheet, set()).add(iv)
        if result:
            return result
    except Exception as exc:
        print(f'  (recalc formulas indisponible: {exc} -> lecture cache)')

    wb = openpyxl.load_workbook(xlsm_path, data_only=True, keep_vba=True)
    result = {}
    for ws in wb.worksheets:
        nums = set()
        for row in ws.iter_rows():
            for c in row:
                v = c.value
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    iv = int(round(v))
                    if MIN_ABS <= abs(iv) <= MAX_ABS:
                        nums.add(iv)
        if nums:
            result[ws.title] = nums
    return result


def close(a, b, tol=1):
    return abs(a - b) <= tol


def reconcile(pdf_nums, odoo_nums):
    missing = [p for p in sorted(pdf_nums, key=abs, reverse=True)
               if not any(close(p, o) for o in odoo_nums)]
    extra = [o for o in sorted(odoo_nums, key=abs, reverse=True)
             if not any(close(o, p) for p in pdf_nums)]
    return missing, extra


def fmt(n):
    return f'{n:,}'.replace(',', ' ')


def main():
    if len(sys.argv) < 3:
        sys.exit('Usage: python verify_ecf.py liasse.pdf ecf_odoo.xlsm')
    pdf_path, xlsm_path = sys.argv[1], sys.argv[2]

    print('Extraction PDF (tableaux)...')
    pdf_n = pdf_sheet_numbers(pdf_path)
    print('Extraction Odoo (xlsm)...')
    odoo_n = xlsm_sheet_numbers(xlsm_path)

    print('\n' + '=' * 64)
    print('RAPPORT DE RECONCILIATION  (PDF DGI = reference)')
    print('=' * 64)

    ok_sheets, ko_sheets = [], []
    for name, _ in SHEET_KEYS:
        p = pdf_n.get(name, set())
        if not p:
            continue
        o = odoo_n.get(name, set())
        missing, extra = reconcile(p, o)
        if not missing and not extra:
            ok_sheets.append(name)
            continue
        ko_sheets.append(name)
        print(f'\n--- {name} ---')
        if missing:
            print('  MANQUE dans Odoo (present dans le PDF) :')
            for m in missing[:20]:
                print(f'     {fmt(m):>16}')
        if extra:
            print('  PARASITE dans Odoo (absent du PDF) :')
            for e in extra[:20]:
                print(f'     {fmt(e):>16}')

    print('\n' + '=' * 64)
    print(f'CONFORMES : {len(ok_sheets)}   |   AVEC ECARTS : {len(ko_sheets)}')
    if ok_sheets:
        print('  OK : ' + ', '.join(ok_sheets))
    if ko_sheets:
        print('  A REVOIR : ' + ', '.join(ko_sheets))
    print('=' * 64)
    print('Note: un total en formule peut apparaitre "MANQUE" (openpyxl lit '
          'le cache=0) -> verifier visuellement.')


if __name__ == '__main__':
    main()
