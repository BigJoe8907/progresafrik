# -*- coding: utf-8 -*-
"""Le verdict d'achat dans le classeur : colonnes et feuille d'arbitrage."""
import base64
import io
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

try:
    import xlsxwriter
except ImportError:  # pragma: no cover
    xlsxwriter = None

VERDICT_COLOR = {
    'order': 'green',
    'order_flag': 'orange',
    'stop': 'red',
    'fix': 'blue',
    'none': 'grey',
}

ABC_COLOR = {'a': 'red', 'b': 'orange', 'c': 'grey'}

MARGE_STATUS_COLOR = {
    'insufficient': 'red',
    'vigilance': 'orange',
    'correct': 'green',
    'unknown': 'grey',
}

# Colonnes de la feuille Marge et rentabilite de l'export a la demande :
# les memes articles que les feuilles magasin, vus sous l'angle de la marge.
COLONNES_EXPORT_MARGE = [
    ("Reference", 'default_code', 14, 'text'),
    ("Article", 'product', 38, 'text'),
    ("Categorie", 'categ', 22, 'text'),
    ("Classe ABC", 'abc', 11, 'abc'),
    ("Situation", 'status', 16, 'status'),
    ("Taux de marque (%)", 'markup_rate', 15, 'ratio'),
    ("Cout unitaire", 'cost_unit', 13, 'money'),
    ("Prix retenu HT", 'price_used_ht', 13, 'money'),
    ("Marge unitaire", 'margin_unit', 13, 'money'),
    ("Qte vendue", 'qty_sold', 13, 'qty'),
    ("CA HT", 'revenue_ht', 14, 'money'),
    ("Marge degagee", 'margin_total', 14, 'money'),
    ("Part du resultat (%)", 'margin_share', 15, 'ratio'),
    ("Stock", 'qty_available', 12, 'qty'),
    ("Valeur du stock", 'stock_value', 14, 'money'),
    ("Couverture (jours)", 'coverage_days', 15, 'qty'),
    ("Anomalie", 'anomaly', 30, 'text'),
]

# Inserees juste apres « Pourquoi c'est urgent » : le verdict se lit avec
# l'urgence, pas trente colonnes plus loin.
COLONNES_VERDICT = [
    ("Verdict", 'verdict', 24, 'verdict'),
    ("Motif du verdict", 'verdict_note', 58, 'text'),
]

# Le volet economique va avec le prix d'achat, en fin de tableau.
COLONNES_MARGE = [
    ("Taux de marque (%)", 'markup_rate', 15, 'ratio'),
    ("Cout unitaire", 'cost_unit', 13, 'money'),
    ("Marge unitaire", 'margin_unit', 13, 'money'),
    ("Qte conseillee", 'qty_advised', 13, 'order'),
    ("Tresorerie a engager", 'cash_to_engage', 16, 'money'),
    ("Tresorerie liberee", 'cash_saved', 15, 'money'),
    ("Marge attendue", 'margin_expected', 14, 'money'),
    ("Marge perdue/jour de rupture", 'margin_at_risk_daily', 18, 'money'),
]


class ReapproAnalysis(models.Model):
    _inherit = 'reappro.analysis'

    # ------------------------------------------------------------------
    # Colonnes
    # ------------------------------------------------------------------
    def _report_columns(self):
        colonnes = super()._report_columns()
        cles = [c[1] for c in colonnes]
        apres_motif = cles.index('urgency_reason') + 1
        colonnes[apres_motif:apres_motif] = COLONNES_VERDICT
        return colonnes + COLONNES_MARGE

    def _report_total_keys(self):
        return super()._report_total_keys() + (
            'cash_to_engage', 'cash_saved', 'margin_expected')

    def _xlsx_row(self, record):
        valeurs = super()._xlsx_row(record)
        valeurs.update({
            'verdict': record.verdict or 'none',
            'verdict_note': record.verdict_note or '',
            'markup_rate': record.markup_rate,
            'cost_unit': record.cost_unit,
            'margin_unit': record.margin_unit,
            'qty_advised': record.qty_advised,
            'cash_to_engage': record.cash_to_engage,
            'cash_saved': record.cash_saved,
            'margin_expected': record.margin_expected,
            'margin_at_risk_daily': record.margin_at_risk_daily,
        })
        return valeurs

    def _write_cell(self, sheet, row, col, kind, value, fmt, labels):
        if kind == 'verdict':
            sheet.write(row, col, labels['verdict'].get(value, ''),
                        fmt['tag_' + VERDICT_COLOR.get(value, 'grey')])
            return
        return super()._write_cell(sheet, row, col, kind, value, fmt, labels)

    def _report_labels(self):
        labels = super()._report_labels()
        labels['verdict'] = dict(self._fields['verdict'].selection)
        return labels

    # ------------------------------------------------------------------
    # Feuille d'arbitrage
    # ------------------------------------------------------------------
    def _write_extra_sheets(self, book, fmt, groups, labels, company):
        super()._write_extra_sheets(book, fmt, groups, labels, company)
        if not company.reappro_report_arbitrage:
            return None
        sheet = book.add_worksheet(_("Arbitrage")[:31])
        sheet.set_column(0, 0, 26)
        sheet.set_column(1, 1, 40)
        sheet.set_column(2, 8, 17)
        sheet.set_row(0, 26)
        sheet.write(0, 0, _("Arbitrage : commander quoi, et quoi cesser"),
                    fmt['title'])
        sheet.merge_range(1, 0, 1, 8, _(
            "Une reference peut etre urgente et ne pas meriter la tresorerie "
            "qu'elle demande. Cette feuille separe ce qu'il faut commander de "
            "ce qu'il vaut mieux arreter, et chiffre les deux."), fmt['note'])
        sheet.set_row(1, 32)

        lignes = self.browse()
        for _nom, records, _src in groups:
            lignes |= records.filtered(lambda r: r.qty_to_order > 0)

        row = 3
        row = self._arbitrage_stop(sheet, fmt, lignes, row, company)
        row = self._arbitrage_flag(sheet, fmt, lignes, row)
        row = self._arbitrage_fix(sheet, fmt, lignes, row)
        row = self._arbitrage_cost_of_rupture(sheet, fmt, lignes, row)
        return sheet

    def _arbitrage_stop(self, sheet, fmt, lignes, row, company):
        stop = lignes.filtered(lambda r: r.verdict == 'stop').sorted(
            key=lambda r: -r.cash_saved)
        sheet.write(row, 0, _("Ce qu'on peut cesser de reapprovisionner"),
                    fmt['section'])
        row += 1
        sheet.merge_range(row, 0, row, 8, _(
            "Marge sous le seuil de %(s)s%% et faible poids economique. Ces "
            "references occupent de la tresorerie et de la place sans rien "
            "rapporter. Le total est ce que vous n'engagez pas en les "
            "laissant s'ecouler.", s=round(company.marge_target_rate, 1)),
            fmt['note'])
        sheet.set_row(row, 32)
        row += 2
        if not stop:
            sheet.write(row, 0, _(
                "Aucune. Toutes les references a commander tiennent le seuil "
                "de marge, ou pesent assez pour qu'on les garde."), fmt['note'])
            return row + 2

        entetes = [_("Magasin"), _("Article"), _("Classe"),
                   _("Taux de marque (%)"), _("Qte proposee"),
                   _("Prix d'achat"), _("Tresorerie liberee"),
                   _("Marge perdue/jour")]
        for col, titre in enumerate(entetes):
            sheet.write(row, col, titre, fmt['head'])
        sheet.set_row(row, 30)
        row += 1
        for rec in stop:
            sheet.write_string(row, 0, rec.warehouse_id.display_name or '',
                               fmt['text'])
            sheet.write_string(row, 1, rec.product_id.display_name or '',
                               fmt['text'])
            sheet.write_string(row, 2, (rec.abc_class or '').upper(),
                               fmt['text'])
            sheet.write_number(row, 3, rec.markup_rate, fmt['ratio'])
            sheet.write_number(row, 4, rec.qty_to_order, fmt['qty'])
            sheet.write_number(row, 5, rec.seller_price, fmt['money'])
            sheet.write_number(row, 6, rec.cash_saved, fmt['order'])
            sheet.write_number(row, 7, rec.margin_at_risk_daily, fmt['money'])
            row += 1
        sheet.write(row, 5, _("Total libere"), fmt['total_text'])
        sheet.write_number(row, 6, sum(stop.mapped('cash_saved')), fmt['total'])
        sheet.write_number(row, 7, sum(stop.mapped('margin_at_risk_daily')),
                           fmt['total'])
        row += 1
        sheet.merge_range(row, 0, row, 8, _(
            "La derniere colonne est le revers de la decision : c'est la "
            "marge quotidienne a laquelle vous renoncez en laissant ces "
            "references manquer. Comparez-la au total libere avant de "
            "trancher."), fmt['note'])
        sheet.set_row(row, 30)
        return row + 3

    def _arbitrage_flag(self, sheet, fmt, lignes, row):
        flag = lignes.filtered(lambda r: r.verdict == 'order_flag').sorted(
            key=lambda r: r.markup_rate)
        sheet.write(row, 0, _("Marges a renegocier"), fmt['section'])
        row += 1
        sheet.merge_range(row, 0, row, 8, _(
            "Sous le seuil de marge, mais de classe A ou B : on ne coupe pas "
            "un produit qui fait entrer le client. On commande, et on "
            "renegocie le prix d'achat ou on revoit le prix de vente. Chaque "
            "point de marque gagne ici se retrouve entierement au resultat."),
            fmt['note'])
        sheet.set_row(row, 32)
        row += 2
        if not flag:
            sheet.write(row, 0, _(
                "Aucune reference de poids n'est sous le seuil."), fmt['note'])
            return row + 2

        entetes = [_("Magasin"), _("Article"), _("Classe"),
                   _("Taux de marque (%)"), _("Cout unitaire"),
                   _("Marge unitaire"), _("Tresorerie a engager"),
                   _("Marge attendue")]
        for col, titre in enumerate(entetes):
            sheet.write(row, col, titre, fmt['head'])
        sheet.set_row(row, 30)
        row += 1
        for rec in flag:
            sheet.write_string(row, 0, rec.warehouse_id.display_name or '',
                               fmt['text'])
            sheet.write_string(row, 1, rec.product_id.display_name or '',
                               fmt['text'])
            sheet.write(row, 2, (rec.abc_class or '').upper(),
                        fmt['tag_orange'])
            sheet.write_number(row, 3, rec.markup_rate, fmt['ratio'])
            sheet.write_number(row, 4, rec.cost_unit, fmt['money'])
            sheet.write_number(row, 5, rec.margin_unit, fmt['money'])
            sheet.write_number(row, 6, rec.cash_to_engage, fmt['money'])
            sheet.write_number(row, 7, rec.margin_expected, fmt['money'])
            row += 1
        sheet.write(row, 5, _("Total"), fmt['total_text'])
        sheet.write_number(row, 6, sum(flag.mapped('cash_to_engage')),
                           fmt['total'])
        sheet.write_number(row, 7, sum(flag.mapped('margin_expected')),
                           fmt['total'])
        return row + 3

    def _arbitrage_fix(self, sheet, fmt, lignes, row):
        fix = lignes.filtered(lambda r: r.verdict == 'fix')
        sheet.write(row, 0, _("Fiches a corriger avant de commander"),
                    fmt['section'])
        row += 1
        sheet.merge_range(row, 0, row, 8, _(
            "Cout d'achat absent ou superieur au prix de vente. Tant que le "
            "cout est faux, la marge de ces references est fictive et aucune "
            "decision de rentabilite ne tient. Ce n'est pas un arbitrage, "
            "c'est une correction de donnees."), fmt['note'])
        sheet.set_row(row, 32)
        row += 2
        if not fix:
            sheet.write(row, 0, _(
                "Aucune. Tous les articles a commander ont un cout "
                "exploitable."), fmt['note'])
            return row + 2

        entetes = [_("Magasin"), _("Article"), _("Cout unitaire"),
                   _("Prix d'achat"), _("Qte proposee"),
                   _("Montant en jeu"), _("Anomalie")]
        for col, titre in enumerate(entetes):
            sheet.write(row, col, titre, fmt['head'])
        sheet.set_row(row, 30)
        row += 1
        for rec in fix.sorted(key=lambda r: -(r.qty_to_order
                                              * (r.seller_price or 0.0))):
            sheet.write_string(row, 0, rec.warehouse_id.display_name or '',
                               fmt['text'])
            sheet.write_string(row, 1, rec.product_id.display_name or '',
                               fmt['text'])
            sheet.write_number(row, 2, rec.cost_unit, fmt['money'])
            sheet.write_number(row, 3, rec.seller_price, fmt['money'])
            sheet.write_number(row, 4, rec.qty_to_order, fmt['qty'])
            sheet.write_number(
                row, 5, rec.qty_to_order * (rec.seller_price or 0.0),
                fmt['money'])
            sheet.write_string(row, 6, rec.marge_id.anomaly_note or '',
                               fmt['text'])
            row += 1
        return row + 3

    def _arbitrage_cost_of_rupture(self, sheet, fmt, lignes, row):
        urgentes = lignes.filtered(
            lambda r: r.urgency in ('critical', 'high')
            and r.margin_at_risk_daily > 0).sorted(
                key=lambda r: -r.margin_at_risk_daily)[:30]
        sheet.write(row, 0, _("Ce que la rupture coute par jour"),
                    fmt['section'])
        row += 1
        sheet.merge_range(row, 0, row, 8, _(
            "Consommation journaliere multipliee par la marge unitaire. C'est "
            "le seul chiffre qui permette de comparer deux urgences entre "
            "elles : une rupture a 12 000 par jour passe avant une rupture a "
            "400, quelle que soit la quantite manquante. Classement des "
            "references urgentes par ce cout."), fmt['note'])
        sheet.set_row(row, 32)
        row += 2
        if not urgentes:
            sheet.write(row, 0, _(
                "Aucune reference urgente dont la marge soit connue."),
                fmt['note'])
            return row + 2

        entetes = [_("Magasin"), _("Article"), _("Conso/jour"),
                   _("Marge unitaire"), _("Marge perdue/jour"),
                   _("Couverture (j)"), _("Delai (j)"), _("Verdict")]
        for col, titre in enumerate(entetes):
            sheet.write(row, col, titre, fmt['head'])
        sheet.set_row(row, 30)
        row += 1
        etiquettes = dict(self._fields['verdict'].selection)
        for rec in urgentes:
            sheet.write_string(row, 0, rec.warehouse_id.display_name or '',
                               fmt['text'])
            sheet.write_string(row, 1, rec.product_id.display_name or '',
                               fmt['text'])
            sheet.write_number(row, 2, rec.consumption, fmt['qty'])
            sheet.write_number(row, 3, rec.margin_unit, fmt['money'])
            sheet.write_number(row, 4, rec.margin_at_risk_daily, fmt['order'])
            sheet.write_number(row, 5, rec.coverage_days, fmt['qty'])
            sheet.write_number(row, 6, rec.lead_days_used, fmt['int'])
            sheet.write(row, 7, etiquettes.get(rec.verdict, ''),
                        fmt['tag_' + VERDICT_COLOR.get(rec.verdict, 'grey')])
            row += 1
        sheet.write(row, 3, _("Total par jour"), fmt['total_text'])
        sheet.write_number(row, 4, sum(urgentes.mapped('margin_at_risk_daily')),
                           fmt['total'])
        return row + 3

    # ==================================================================
    # Export a la demande (menu Exporter le rapport)
    # ==================================================================
    def _write_marge_export_sheet(self, book, fmt, records):
        """Feuille Marge et rentabilite : les memes articles que les
        feuilles magasin qui precedent, vus sous l'angle de la marge."""
        marges = records.mapped('marge_id')
        sheet = book.add_worksheet(_("Marge et rentabilite")[:31])
        sheet.freeze_panes(4, 2)
        sheet.set_row(0, 24)
        sheet.merge_range(0, 0, 0, 6, _("Marge et rentabilite"), fmt['title'])
        sheet.merge_range(1, 0, 1, 10, _(
            "%(n)s article(s) des feuilles magasin qui precedent, avec leur "
            "taux de marque, leur cout et leur situation de tresorerie.",
            n=len(marges)), fmt['subtitle'])

        row = 3
        for col, (titre, _key, width, _kind) in enumerate(COLONNES_EXPORT_MARGE):
            sheet.set_column(col, col, width)
            sheet.write(row, col, titre, fmt['head'])
        sheet.set_row(row, 30)
        sheet.autofilter(row, 0, row + len(marges), len(COLONNES_EXPORT_MARGE) - 1)
        row += 1

        etiquettes = dict(
            self.env['marge.analysis']._fields['markup_status'].selection)
        for marge in marges.sorted(key=lambda m: m.markup_rate):
            values = {
                'default_code': marge.product_id.default_code or '',
                'product': marge.product_id.display_name or '',
                'categ': marge.categ_id.display_name or '',
                'abc': marge.abc_class or '',
                'status': marge.markup_status or 'unknown',
                'markup_rate': marge.markup_rate,
                'cost_unit': marge.cost_unit,
                'price_used_ht': marge.price_used_ht,
                'margin_unit': marge.margin_unit,
                'qty_sold': marge.qty_sold,
                'revenue_ht': marge.revenue_ht,
                'margin_total': marge.margin_total,
                'margin_share': marge.margin_share,
                'qty_available': marge.qty_available,
                'stock_value': marge.stock_value,
                'coverage_days': marge.coverage_days,
                'anomaly': marge.anomaly_note or '',
            }
            for col, (_title, key, _width, kind) in enumerate(COLONNES_EXPORT_MARGE):
                value = values.get(key)
                if kind == 'abc':
                    sheet.write(row, col, (value or '').upper(),
                                fmt['tag_' + ABC_COLOR.get(value, 'grey')])
                elif kind == 'status':
                    sheet.write(row, col, etiquettes.get(value, ''),
                                fmt['tag_' + MARGE_STATUS_COLOR.get(value, 'grey')])
                elif kind == 'text':
                    sheet.write_string(row, col, value or '', fmt['text'])
                else:
                    sheet.write_number(row, col, value or 0.0, fmt[kind])
            row += 1

        if marges:
            sheet.write(row, 0, _("Total"), fmt['total_text'])
            sheet.write_number(row, 10, sum(marges.mapped('revenue_ht')),
                               fmt['total'])
            sheet.write_number(row, 11, sum(marges.mapped('margin_total')),
                               fmt['total'])
            sheet.write_number(row, 14, sum(marges.mapped('stock_value')),
                               fmt['total'])
        else:
            sheet.write(row, 0, _(
                "Aucune analyse de marge disponible pour ces articles. "
                "Lancez le calcul depuis le menu Marge et rentabilite."),
                fmt['note'])
        return sheet

    @api.model
    def build_export_xlsx(self, wizard):
        """Classeur filtre selon l'assistant Exporter le rapport : une
        feuille par entrepot retenu, plus une feuille Marge et rentabilite
        sur les memes articles. Renvoie (nom_de_fichier, contenu_binaire)
        ou None si aucune ligne ne correspond aux filtres."""
        if xlsxwriter is None:
            _logger.warning(
                "reappro_marge : xlsxwriter absent, export impossible")
            return None
        records = self.sudo().search(
            wizard._domain(), order='warehouse_id, urgency_score desc')
        if not records:
            return None

        labels = self._report_labels()
        groups = []
        for warehouse in records.mapped('warehouse_id'):
            lignes = records.filtered(lambda r: r.warehouse_id == warehouse)
            groups.append((warehouse.display_name, lignes,
                           lignes[:1].source or warehouse._reappro_source()))

        buffer = io.BytesIO()
        book = xlsxwriter.Workbook(buffer, {'in_memory': True,
                                            'default_date_format': 'dd/mm/yyyy'})
        book.set_properties({
            'title': _("Reapprovisionnement et rentabilite %s",
                      wizard.company_id.name),
            'company': wizard.company_id.name,
        })
        fmt = self._xlsx_formats(book)
        used = set()
        for name, group, source in groups:
            # Excel interdit ces caracteres dans un nom d'onglet, et deux
            # onglets ne peuvent pas porter le meme nom.
            clean = name
            for char in '[]:*?/\\':
                clean = clean.replace(char, ' ')
            clean = clean.strip()[:31] or _("Magasin")
            suffix = 2
            while clean.lower() in used:
                clean = '%s %s' % (clean[:28], suffix)
                suffix += 1
            used.add(clean.lower())
            self._write_sheet(book, fmt, clean, group, labels, source)
        self._write_marge_export_sheet(book, fmt, records)
        book.close()
        content = buffer.getvalue()
        buffer.close()

        filename = _("Reappro et marge %(c)s %(d)s.xlsx",
                     c=wizard.company_id.name,
                     d=fields.Date.context_today(self).strftime('%Y-%m-%d'))
        return filename, content

    @api.model
    def build_export_attachment(self, wizard):
        """Piece jointe prete a etre telechargee, ou recordset vide si
        aucune ligne ne correspond aux filtres de l'assistant."""
        built = self.build_export_xlsx(wizard)
        if not built:
            return self.env['ir.attachment']
        filename, content = built
        return self.env['ir.attachment'].sudo().create({
            'name': filename,
            'datas': base64.b64encode(content),
            'mimetype': ('application/vnd.openxmlformats-officedocument.'
                         'spreadsheetml.sheet'),
            'res_model': 'res.company',
            'res_id': wizard.company_id.id,
        })
