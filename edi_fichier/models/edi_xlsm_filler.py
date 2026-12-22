# -*- coding: utf-8 -*-
"""Moteur de remplissage des modèles EDI (.xlsm) de la DGI Bénin.

Ce module remplit la feuille « SAISIE » d'un classeur modèle macro
(.xlsm) en effectuant une chirurgie ZIP/XML ciblée : seule la feuille
de saisie (et l'option de recalcul du classeur) est modifiée. Tous les
autres composants — macros VBA, boutons, formules, mises en forme,
feuilles TradXML et Referentiel — sont recopiés à l'identique, octet
pour octet.

Aucune dépendance externe : utilise uniquement la bibliothèque standard
de Python (zipfile, re, io, xml.sax.saxutils).
"""
import io
import re
import zipfile
from xml.sax.saxutils import escape

# Ligne d'en-tête du tableau et première ligne de données de la feuille SAISIE.
HEADER_ROW = 16
DATA_START_ROW = 17
# Nombre maximal de lignes de données supportées (zone pré-formatée du modèle).
MAX_DATA_ROWS = 1000


# ---------------------------------------------------------------------------
# Utilitaires de coordonnées
# ---------------------------------------------------------------------------
def col_to_index(col):
    """'A' -> 1, 'B' -> 2, 'AA' -> 27 ..."""
    n = 0
    for ch in col:
        n = n * 26 + (ord(ch.upper()) - 64)
    return n


def split_ref(ref):
    """'C9' -> ('C', 9)"""
    m = re.match(r'([A-Z]+)(\d+)', ref)
    return m.group(1), int(m.group(2))


def _fmt_number(val):
    """Formate un nombre pour le XML (séparateur décimal '.', sans exposant)."""
    if isinstance(val, bool):
        return str(int(val))
    if isinstance(val, int):
        return str(val)
    f = float(val)
    if f == int(f):
        return str(int(f))
    return repr(f)


# ---------------------------------------------------------------------------
# Construction de cellules
# ---------------------------------------------------------------------------
def _build_cell(ref, typ, val):
    """Construit le XML d'une cellule.

    typ = 'str'  -> chaîne (inline string, ne touche pas sharedStrings)
    typ = 'num'  -> nombre
    """
    if typ == 'num':
        return '<c r="%s"><v>%s</v></c>' % (ref, _fmt_number(val))
    text = escape('' if val is None else str(val))
    return ('<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>'
            % (ref, text))


def _set_cell_in_row(row_xml, rownum, col, typ, val):
    """Insère / remplace une cellule dans une ligne, en conservant toutes
    les autres cellules (formules comprises) et l'ordre des colonnes."""
    ref = '%s%d' % (col, rownum)
    new_cell = _build_cell(ref, typ, val)

    if row_xml is None:
        return '<row r="%d">%s</row>' % (rownum, new_cell)

    m = re.match(r'(<row\b[^>]*?)(/>|>)(.*)', row_xml, re.DOTALL)
    open_tag = m.group(1)
    self_closed = m.group(2) == '/>'
    rest = m.group(3)
    inner = '' if self_closed else rest[:rest.rfind('</row>')]

    # On retire l'attribut « spans » : il devient obsolète après ajout de
    # colonnes ; Excel le recalcule automatiquement.
    open_tag = re.sub(r'\s+spans="[^"]*"', '', open_tag)

    cells = {}
    for cm in re.finditer(r'<c\b[^>]*?(?:/>|>.*?</c>)', inner, re.DOTALL):
        cstr = cm.group(0)
        cref = re.search(r'\sr="([A-Z]+\d+)"', cstr).group(1)
        ccol = re.match(r'([A-Z]+)', cref).group(1)
        cells[ccol] = cstr
    cells[col] = new_cell

    ordered = sorted(cells.items(), key=lambda kv: col_to_index(kv[0]))
    inner_new = ''.join(c for _k, c in ordered)
    return '%s>%s</row>' % (open_tag, inner_new)


# ---------------------------------------------------------------------------
# Modification de la feuille SAISIE
# ---------------------------------------------------------------------------
def _modify_worksheet(xml, header_cells, data_rows, data_start):
    """Renvoie le XML de la feuille avec les cellules d'en-tête et les
    lignes de données injectées."""
    if '</sheetData>' in xml:
        m = re.search(r'<sheetData\b[^>]*>', xml)
        if not m:
            raise ValueError("Balise <sheetData> introuvable dans la feuille.")
        self_closed = False
        sd_open_end = m.end()
        sd_close = xml.index('</sheetData>')
        body = xml[sd_open_end:sd_close]
    else:
        m = re.search(r'<sheetData\b[^>]*/>', xml)
        if not m:
            raise ValueError("Balise <sheetData> introuvable dans la feuille.")
        self_closed = True
        sd_open_end = m.start()
        sd_close = m.end()
        body = ''

    rows = {}
    for rm in re.finditer(r'<row\b[^>]*?(?:/>|>.*?</row>)', body, re.DOTALL):
        rstr = rm.group(0)
        rn = int(re.search(r'\sr="(\d+)"', rstr).group(1))
        rows[rn] = rstr

    # Cellules d'en-tête (IFU, année, mois...)
    for ref, (typ, val) in header_cells.items():
        col, rn = split_ref(ref)
        rows[rn] = _set_cell_in_row(rows.get(rn), rn, col, typ, val)

    # Lignes de données
    for i, rowdata in enumerate(data_rows):
        rn = data_start + i
        rstr = rows.get(rn)
        for col, (typ, val) in rowdata.items():
            rstr = _set_cell_in_row(rstr, rn, col, typ, val)
        rows[rn] = rstr

    new_body = ''.join(rows[rn] for rn in sorted(rows))
    if self_closed:
        return xml[:sd_open_end] + '<sheetData>' + new_body + '</sheetData>' \
            + xml[sd_close:]
    return xml[:sd_open_end] + new_body + xml[sd_close:]


def _ensure_full_calc(wb_xml):
    """Force le recalcul complet du classeur à l'ouverture afin que toutes
    les formules (montants, contrôles, TradXML) soient à jour."""
    if re.search(r'<calcPr\b', wb_xml):
        def repl(mm):
            tag = mm.group(0)
            if 'fullCalcOnLoad' in tag:
                return re.sub(r'fullCalcOnLoad="[^"]*"',
                              'fullCalcOnLoad="1"', tag)
            if tag.endswith('/>'):
                return tag[:-2] + ' fullCalcOnLoad="1"/>'
            return tag[:-1] + ' fullCalcOnLoad="1">'
        return re.sub(r'<calcPr\b[^>]*?/?>', repl, wb_xml, count=1)
    for anchor in ('</definedNames>', '</sheets>'):
        idx = wb_xml.find(anchor)
        if idx != -1:
            pos = idx + len(anchor)
            return (wb_xml[:pos]
                    + '<calcPr calcId="0" fullCalcOnLoad="1"/>'
                    + wb_xml[pos:])
    return wb_xml


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------
def fill_template(template_bytes, sheet_name, header_cells, data_rows,
                  data_start=DATA_START_ROW):
    """Remplit un modèle .xlsm et renvoie les octets du fichier résultat.

    :param template_bytes: contenu binaire du modèle .xlsm
    :param sheet_name: nom de la feuille à remplir (ex. 'SAISIE')
    :param header_cells: dict {référence: (type, valeur)},
                         ex. {'C9': ('str', '1234567890123')}
    :param data_rows: liste de dict {colonne: (type, valeur)}, une entrée
                      par ligne, à partir de data_start
    :param data_start: numéro de la première ligne de données
    """
    zin = zipfile.ZipFile(io.BytesIO(template_bytes))

    try:
        wb_xml = zin.read('xl/workbook.xml').decode('utf-8')
    except KeyError:
        raise ValueError("Le fichier fourni n'est pas un classeur Excel valide.")

    sm = re.search(r'<sheet\b[^>]*\bname="%s"[^>]*/>' % re.escape(sheet_name),
                   wb_xml)
    if not sm:
        raise ValueError("La feuille « %s » est introuvable dans le modèle."
                         % sheet_name)
    rid_m = re.search(r'r:id="([^"]+)"', sm.group(0))
    if not rid_m:
        raise ValueError("Référence de feuille « %s » illisible." % sheet_name)
    rid = rid_m.group(1)

    rels = zin.read('xl/_rels/workbook.xml.rels').decode('utf-8')
    rel_m = re.search(r'<Relationship\b[^>]*\bId="%s"[^>]*/>' % re.escape(rid),
                      rels)
    if not rel_m:
        raise ValueError("Relation de feuille introuvable dans le modèle.")
    target = re.search(r'Target="([^"]+)"', rel_m.group(0)).group(1)

    member = target.lstrip('/')
    if not member.startswith('xl/'):
        member = 'xl/' + member
    if member not in zin.namelist():
        raise ValueError("Fichier de feuille « %s » absent du modèle." % member)

    ws_xml = zin.read(member).decode('utf-8')
    ws_new = _modify_worksheet(ws_xml, header_cells, data_rows, data_start)
    wb_new = _ensure_full_calc(wb_xml)

    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == member:
                data = ws_new.encode('utf-8')
            elif item.filename == 'xl/workbook.xml':
                data = wb_new.encode('utf-8')
            zi = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            zi.compress_type = item.compress_type
            zi.external_attr = item.external_attr
            zi.internal_attr = item.internal_attr
            zi.create_system = item.create_system
            zout.writestr(zi, data)
    zin.close()
    return out.getvalue()
