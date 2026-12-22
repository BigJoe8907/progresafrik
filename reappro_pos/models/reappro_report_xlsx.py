# -*- coding: utf-8 -*-
"""Construction du classeur joint au rapport de reapprovisionnement.

Une feuille par magasin avec le detail complet de chaque reference, plus une
feuille d'analyse qui donne la lecture d'ensemble : ou en est le stock, quelles
references vont manquer et quand.
"""
import base64
import io
import logging
from datetime import timedelta

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

try:
    import xlsxwriter
except ImportError:  # pragma: no cover
    xlsxwriter = None

# Couleurs reprises des badges de l'ecran, pour qu'on relise le fichier avec
# les memes reperes visuels que l'interface.
COLORS = {
    'red': {'bg': '#FDE7E9', 'font': '#B42318'},
    'orange': {'bg': '#FEF3E2', 'font': '#B54708'},
    'green': {'bg': '#E7F6EC', 'font': '#0A6B39'},
    'blue': {'bg': '#E8F1FD', 'font': '#175CD3'},
    'grey': {'bg': '#F2F4F7', 'font': '#667085'},
}

PROFILE_COLOR = {
    'regular': 'green',
    'erratic': 'orange',
    'intermittent': 'blue',
    'lumpy': 'red',
    'none': 'grey',
}

ALERT_COLOR = {
    'rupture': 'red',
    'dormant': 'grey',
    'low_rotation': 'grey',
    'trend_up': 'green',
    'trend_down': 'orange',
    'no_sale': 'grey',
}

ABC_COLOR = {'a': 'red', 'b': 'orange', 'c': 'grey'}

URGENCY_COLOR = {
    'critical': 'red',
    'high': 'orange',
    'medium': 'blue',
    'none': 'grey',
}


def _col_letter(index):
    """Indice de colonne vers reference Excel (0 -> A, 27 -> AB)."""
    letters = ''
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(65 + rest) + letters
    return letters

# (titre, cle, largeur, format) — l'ordre suit la lecture metier : ce que
# c'est, comment ca se vend, ce qu'il faut en stock, ou on en est, quoi faire.
COLUMNS = [
    ("Urgence", 'urgency', 13, 'urgency'),
    ("Score", 'urgency_score', 8, 'ratio'),
    ("Reference", 'default_code', 14, 'text'),
    ("Article", 'product', 38, 'text'),
    ("Pourquoi c'est urgent", 'urgency_reason', 52, 'text'),
    ("Categorie", 'categ', 22, 'text'),
    ("Unite", 'uom', 10, 'text'),
    ("Classe ABC", 'abc', 11, 'abc'),
    ("Profil de demande", 'profile', 18, 'profile'),
    ("Alerte", 'alert', 22, 'alert'),
    ("Detail de l'alerte", 'alert_note', 42, 'text'),
    # « {n} » et « {p} » sont remplaces par le vocabulaire de la source de
    # l'entrepot : un magasin de matieres premieres ne vend rien, lui parler
    # de ventes fait douter de tout le document.
    ("Qte {p}", 'qty_sold', 14, 'qty'),
    ("Valeur des {p}", 'amount_sold', 14, 'money'),
    ("{N} moy/jour", 'avg_daily', 15, 'qty'),
    ("{N} recente/jour", 'avg_daily_recent', 17, 'qty'),
    ("Tendance", 'trend', 11, 'ratio'),
    ("Ecart-type/jour", 'stddev_daily', 14, 'qty'),
    ("{N} max/jour", 'max_daily', 15, 'qty'),
    ("Jours avec {n}", 'days_with_sale', 15, 'int'),
    ("Taux de presence", 'presence_rate', 14, 'percent'),
    ("Jours sans {n}", 'days_since_last_sale', 15, 'int'),
    ("Jours de rupture", 'stockout_days', 14, 'int'),
    ("ADI", 'adi', 9, 'ratio'),
    ("CV2", 'cv2', 9, 'ratio'),
    ("Delai retenu (j)", 'lead_days_used', 13, 'int'),
    ("Effet jour de semaine", 'dow_factor', 17, 'ratio'),
    ("Duree de vie (j)", 'shelf_life_days', 13, 'int'),
    ("Stock de securite", 'safety_stock', 14, 'qty'),
    ("Point de commande", 'reorder_point', 15, 'qty'),
    ("Quantite cible", 'target_qty', 13, 'qty'),
    ("Stock disponible", 'qty_available', 14, 'qty'),
    ("Deja commande", 'qty_incoming', 13, 'qty'),
    ("Disponible prevu", 'qty_virtual', 14, 'qty'),
    ("Couverture (jours)", 'coverage_days', 15, 'qty'),
    ("{N} retenue/jour", 'consumption', 16, 'qty'),
    ("A COMMANDER", 'qty_to_order', 14, 'order'),
    ("Min. commande", 'moq_qty', 13, 'qty'),
    ("Conditionnement", 'pack_qty', 13, 'qty'),
    ("Fournisseur", 'seller', 30, 'text'),
    ("Prix d'achat", 'seller_price', 13, 'money'),
    ("Montant estime", 'amount_to_order', 14, 'money'),
]


class ReapproAnalysis(models.Model):
    _inherit = 'reappro.analysis'

    # ------------------------------------------------------------------
    # Mise en forme
    # ------------------------------------------------------------------
    def _xlsx_formats(self, book):
        base = {'font_name': 'Calibri', 'font_size': 10, 'border': 1,
                'border_color': '#E4E7EC'}
        fmt = {
            'title': book.add_format({
                'font_name': 'Calibri', 'font_size': 16, 'bold': True,
                'font_color': '#101828'}),
            'subtitle': book.add_format({
                'font_name': 'Calibri', 'font_size': 10,
                'font_color': '#667085'}),
            'head': book.add_format({
                'font_name': 'Calibri', 'font_size': 10, 'bold': True,
                'bg_color': '#344054', 'font_color': 'white', 'border': 1,
                'border_color': '#344054', 'text_wrap': True,
                'valign': 'vcenter', 'align': 'center'}),
            'section': book.add_format({
                'font_name': 'Calibri', 'font_size': 12, 'bold': True,
                'font_color': '#101828', 'bottom': 2,
                'border_color': '#344054'}),
            'note': book.add_format({
                'font_name': 'Calibri', 'font_size': 10,
                'font_color': '#475467', 'text_wrap': True, 'valign': 'top'}),
            'text': book.add_format(base),
            'int': book.add_format(dict(base, num_format='0')),
            'qty': book.add_format(dict(base, num_format='#,##0.00')),
            'ratio': book.add_format(dict(base, num_format='0.00')),
            'percent': book.add_format(dict(base, num_format='0%')),
            'money': book.add_format(dict(base, num_format='#,##0')),
            'date': book.add_format(dict(base, num_format='dd/mm/yyyy')),
            'order': book.add_format(dict(
                base, num_format='#,##0.00', bold=True,
                bg_color='#FFF4E5', font_color='#B54708')),
            'total': book.add_format(dict(
                base, num_format='#,##0', bold=True, bg_color='#F2F4F7')),
            'total_text': book.add_format(dict(
                base, bold=True, bg_color='#F2F4F7')),
        }
        for name, color in COLORS.items():
            fmt['tag_' + name] = book.add_format(dict(
                base, bg_color=color['bg'], font_color=color['font'],
                bold=True, align='center'))
        return fmt

    # ------------------------------------------------------------------
    # Donnees
    # ------------------------------------------------------------------
    def _xlsx_row(self, record):
        """Une ligne du tableau, sous forme de dictionnaire."""
        return {
            'urgency': record.urgency or 'none',
            'urgency_score': record.urgency_score,
            'urgency_reason': record.urgency_reason or '',
            'default_code': record.product_id.default_code or '',
            'product': record.product_id.display_name or '',
            'categ': record.categ_id.display_name or '',
            'uom': record.uom_name or '',
            'abc': record.abc_class or '',
            'profile': record.demand_profile or '',
            'alert': record.alert or '',
            'alert_note': record.alert_note or '',
            'consumption': record.consumption,
            'qty_sold': record.qty_sold,
            'amount_sold': record.amount_sold,
            'avg_daily': record.avg_daily,
            'avg_daily_recent': record.avg_daily_recent,
            'trend': record.trend,
            'stddev_daily': record.stddev_daily,
            'max_daily': record.max_daily,
            'days_with_sale': record.days_with_sale,
            'presence_rate': record.presence_rate,
            'days_since_last_sale': record.days_since_last_sale,
            'stockout_days': record.stockout_days,
            'adi': record.adi,
            'cv2': record.cv2,
            'lead_days_used': record.lead_days_used,
            'dow_factor': record.dow_factor,
            'shelf_life_days': record.shelf_life_days,
            'safety_stock': record.safety_stock,
            'reorder_point': record.reorder_point,
            'target_qty': record.target_qty,
            'qty_available': record.qty_available,
            'qty_incoming': record.qty_incoming,
            'qty_virtual': record.qty_virtual,
            'coverage_days': record.coverage_days,
            'qty_to_order': record.qty_to_order,
            'moq_qty': record.moq_qty,
            'pack_qty': record.pack_qty,
            'seller': record.seller_id.display_name or '',
            'seller_price': record.seller_price,
            'amount_to_order': record.qty_to_order * (record.seller_price or 0.0),
        }

    def _report_labels(self):
        """Libelles des colonnes a pastille. Point d'extension : un module
        qui ajoute une pastille ajoute son dictionnaire ici."""
        return {
            'profile': dict(self._fields['demand_profile'].selection),
            'alert': dict(self._fields['alert'].selection),
            'urgency': dict(self._fields['urgency'].selection),
            'source': dict(self._fields['source'].selection),
        }

    def _write_extra_sheets(self, book, fmt, groups, labels, company):
        """Feuilles inserees entre l'analyse et le detail par magasin.

        Point d'extension : sans module complementaire, il n'y en a aucune.
        """
        return

    def _report_total_keys(self):
        """Colonnes totalisees en pied de feuille."""
        return ('amount_sold', 'amount_to_order')

    def _report_columns(self):
        """Colonnes de la feuille magasin, dans l'ordre.

        Point d'extension : un module qui enrichit l'analyse insere ses
        colonnes ici plutot que de reecrire la construction du classeur.
        """
        return list(COLUMNS)

    def _column_titles(self, source):
        """En-tetes adaptes a ce que mesure reellement cet entrepot."""
        mots = {
            'pos': ('vente', 'ventes', 'Vente'),
            'stock': ('sortie', 'sorties', 'Sortie'),
            'consumption': ('consommation', 'consommations', 'Conso'),
        }.get(source, ('sortie', 'sorties', 'Sortie'))
        return [titre.format(n=mots[0], p=mots[1], N=mots[2])
                for titre, _k, _w, _t in self._report_columns()]

    def _write_cell(self, sheet, row, col, kind, value, fmt, labels):
        """Ecrit une cellule selon son type. Point d'extension : un module
        qui ajoute un type de colonne surcharge cette methode."""
        if kind == 'abc':
            sheet.write(row, col, (value or '').upper(),
                        fmt['tag_' + ABC_COLOR.get(value, 'grey')])
        elif kind == 'urgency':
            sheet.write(row, col, labels['urgency'].get(value, ''),
                        fmt['tag_' + URGENCY_COLOR.get(value, 'grey')])
        elif kind == 'profile':
            sheet.write(row, col, labels['profile'].get(value, ''),
                        fmt['tag_' + PROFILE_COLOR.get(value, 'grey')])
        elif kind == 'alert':
            if value:
                sheet.write(row, col, labels['alert'].get(value, value),
                            fmt['tag_' + ALERT_COLOR.get(value, 'grey')])
            else:
                sheet.write(row, col, '', fmt['text'])
        elif kind == 'text':
            sheet.write_string(row, col, value or '', fmt['text'])
        else:
            sheet.write_number(row, col, value or 0.0, fmt[kind])

    def _write_sheet(self, book, fmt, name, records, labels, source='stock'):
        """Feuille d'un magasin : une ligne par reference, a commander en
        tete puisque c'est ce qui appelle une decision."""
        sheet = book.add_worksheet(name[:31])
        # Urgence, score, reference et article restent visibles quand on
        # fait defiler les trente-cinq colonnes suivantes.
        sheet.freeze_panes(4, 4)
        sheet.set_row(0, 24)
        sheet.merge_range(0, 0, 0, 6, name, fmt['title'])

        to_order = records.filtered(
            lambda r: r.status == 'to_order' and r.qty_to_order > 0)
        urgentes = records.filtered(
            lambda r: r.urgency in ('critical', 'high'))
        montant = sum(r.qty_to_order * (r.seller_price or 0.0)
                      for r in to_order)
        sheet.merge_range(
            1, 0, 1, 8,
            _("%(n)s reference(s) analysee(s) — %(o)s a commander pour "
              "environ %(m)s, dont %(u)s vraiment urgente(s). Demande "
              "mesuree sur : %(s)s.",
              n=len(records), o=len(to_order),
              m='{:,.0f}'.format(montant).replace(',', ' '),
              u=len(urgentes),
              s=labels['source'].get(source, source)),
            fmt['subtitle'])

        colonnes = self._report_columns()
        titres = self._column_titles(source)
        for col, (_title, _key, width, _kind) in enumerate(colonnes):
            sheet.set_column(col, col, width)
            sheet.write(3, col, titres[col], fmt['head'])
        sheet.set_row(3, 30)
        sheet.autofilter(3, 0, 3 + len(records), len(colonnes) - 1)

        # Le plus urgent d'abord : ce qui va manquer a coup sur passe devant
        # ce qui pese lourd mais peut attendre. A urgence egale, le poids
        # economique departage.
        ordered = to_order.sorted(
            key=lambda r: (-r.urgency_score,
                           -(r.qty_to_order * (r.seller_price or 0.0))))
        ordered += (records - to_order).sorted(
            key=lambda r: (-r.urgency_score, -r.amount_sold))

        row = 4
        for record in ordered:
            values = self._xlsx_row(record)
            for col, (_title, key, _width, kind) in enumerate(colonnes):
                self._write_cell(sheet, row, col, kind, values.get(key),
                                 fmt, labels)
            row += 1

        if len(ordered):
            sheet.write(row, 0, _("Total"), fmt['total_text'])
            for col, (_title, key, _width, kind) in enumerate(colonnes):
                if col == 0:
                    continue
                if key in self._report_total_keys():
                    letter = _col_letter(col)
                    sheet.write_formula(
                        row, col,
                        '=SUM(%s5:%s%s)' % (letter, letter, row),
                        fmt['total'])
                else:
                    sheet.write(row, col, '', fmt['total_text'])
        return sheet

    # ------------------------------------------------------------------
    # Feuille d'analyse
    # ------------------------------------------------------------------
    def _rupture_forecast(self, records):
        """References dont le stock s'epuise avant la prochaine livraison.

        La couverture donne le nombre de jours de consommation que represente
        le disponible prevu. Comparee au delai fournisseur, elle dit si une
        commande passee aujourd'hui arrivera a temps.
        """
        today = fields.Date.context_today(self)
        forecast = []
        for rec in records:
            if rec.consumption <= 0:
                continue
            delai = rec.lead_days_used or 0
            marge = rec.coverage_days - delai
            if marge > 3:
                continue
            if marge < 0:
                verdict = _("Retard : la rupture precede la livraison")
            elif marge < 1:
                verdict = _("Critique : commander aujourd'hui")
            else:
                verdict = _("A surveiller : commander sous %(d)s jour(s)",
                            d=int(marge))
            forecast.append({
                'record': rec,
                'date_rupture': today + timedelta(days=int(rec.coverage_days)),
                'marge': marge,
                'verdict': verdict,
            })
        return sorted(forecast, key=lambda f: f['marge'])

    def _write_analysis_sheet(self, book, fmt, groups, labels, company):
        """Feuille de tete : la lecture d'ensemble, avant le detail."""
        sheet = book.add_worksheet(_("Analyse")[:31])
        sheet.set_column(0, 0, 30)
        sheet.set_column(1, 1, 40)
        sheet.set_column(2, 11, 16)
        sheet.set_row(0, 26)
        sheet.write(0, 0, _("Analyse du reapprovisionnement"), fmt['title'])
        sheet.write(1, 0, _(
            "%(c)s — arrete au %(d)s", c=company.name,
            d=fields.Date.context_today(self).strftime('%d/%m/%Y')),
            fmt['subtitle'])

        row = 3
        # --- A commander en priorite ----------------------------------
        # Place en tete : c'est la seule partie du document qui appelle une
        # decision le jour meme.
        sheet.write(row, 0, _("A commander en priorite"), fmt['section'])
        row += 1
        sheet.merge_range(row, 0, row, 9, _(
            "Toutes les references sous leur point de commande ne se valent "
            "pas. Celles qui suivent sortent regulierement et leur stock ne "
            "tient pas jusqu'a la prochaine livraison : le manque est "
            "certain, pas hypothetique. Une reference qui sort une fois par "
            "mois n'y figure pas, meme sous son point de commande."),
            fmt['note'])
        sheet.set_row(row, 46)
        row += 2
        entetes = [_("Urgence"), _("Score"), _("Magasin"), _("Article"),
                   _("Pourquoi"), _("Disponible"), _("Conso/jour"),
                   _("Couverture (j)"), _("A commander"), _("Fournisseur")]
        for col, titre in enumerate(entetes):
            sheet.write(row, col, titre, fmt['head'])
        sheet.set_row(row, 30)
        row += 1
        urgentes = []
        for name, records, _src in groups:
            for rec in records.filtered(
                    lambda r: r.urgency in ('critical', 'high')):
                urgentes.append((name, rec))
        urgentes.sort(key=lambda item: -item[1].urgency_score)
        for name, rec in urgentes:
            sheet.write(row, 0, labels['urgency'].get(rec.urgency, ''),
                        fmt['tag_' + URGENCY_COLOR.get(rec.urgency, 'grey')])
            sheet.write_number(row, 1, rec.urgency_score, fmt['ratio'])
            sheet.write_string(row, 2, name, fmt['text'])
            sheet.write_string(row, 3, rec.product_id.display_name or '',
                               fmt['text'])
            sheet.write_string(row, 4, rec.urgency_reason or '', fmt['text'])
            sheet.write_number(row, 5, rec.qty_virtual, fmt['qty'])
            sheet.write_number(row, 6, rec.consumption, fmt['qty'])
            sheet.write_number(row, 7, rec.coverage_days, fmt['qty'])
            sheet.write_number(row, 8, rec.qty_to_order, fmt['order'])
            sheet.write_string(row, 9, rec.seller_id.display_name or '',
                               fmt['text'])
            row += 1
        if not urgentes:
            sheet.write(row, 0, _(
                "Aucune reference reguliere n'est en manque de couverture. "
                "Les commandes peuvent suivre le rythme habituel."),
                fmt['note'])
            row += 1

        # --- Synthese par magasin -------------------------------------
        row += 2
        sheet.write(row, 0, _("Ou en est chaque magasin"), fmt['section'])
        row += 1
        entetes = [_("Magasin"), _("References"), _("A commander"),
                   _("Dont urgentes"), _("Montant estime"),
                   _("Ruptures prevues"), _("Dormantes"),
                   _("Couverture moyenne (j)"), _("Jours de rupture cumules")]
        for col, titre in enumerate(entetes):
            sheet.write(row, col, titre, fmt['head'])
        sheet.set_row(row, 30)
        row += 1
        for name, records, _src in groups:
            to_order = records.filtered(
                lambda r: r.status == 'to_order' and r.qty_to_order > 0)
            actifs = records.filtered(lambda r: r.consumption > 0)
            couverture = (sum(actifs.mapped('coverage_days')) / len(actifs)
                          if actifs else 0.0)
            sheet.write_string(row, 0, name, fmt['text'])
            sheet.write_number(row, 1, len(records), fmt['int'])
            sheet.write_number(row, 2, len(to_order), fmt['int'])
            sheet.write_number(row, 3, len(records.filtered(
                lambda r: r.urgency in ('critical', 'high'))), fmt['order'])
            sheet.write_number(row, 4, sum(
                r.qty_to_order * (r.seller_price or 0.0) for r in to_order),
                fmt['money'])
            sheet.write_number(row, 5, len(self._rupture_forecast(records)),
                               fmt['int'])
            sheet.write_number(row, 6, len(records.filtered(
                lambda r: r.alert == 'dormant')), fmt['int'])
            sheet.write_number(row, 7, couverture, fmt['qty'])
            sheet.write_number(row, 8, sum(records.mapped('stockout_days')),
                               fmt['int'])
            row += 1

        # --- Ruptures probables ---------------------------------------
        row += 2
        sheet.write(row, 0, _("Ruptures probables"), fmt['section'])
        row += 1
        sheet.merge_range(row, 0, row, 7, _(
            "Une reference est signalee ici lorsque son stock disponible, "
            "commandes en cours comprises, ne couvre pas le delai de son "
            "fournisseur. La date indiquee est celle a laquelle le stock "
            "tombe a zero au rythme de consommation actuel. Quand la marge "
            "est negative, la commande arrivera apres la rupture : il faut "
            "soit commander en urgence, soit accepter le manque."),
            fmt['note'])
        sheet.set_row(row, 46)
        row += 2
        entetes = [_("Magasin"), _("Article"), _("Classe"), _("Disponible"),
                   _("Conso/jour"), _("Couverture (j)"), _("Delai (j)"),
                   _("Rupture estimee"), _("Marge (j)"), _("Verdict")]
        for col, titre in enumerate(entetes):
            sheet.write(row, col, titre, fmt['head'])
        sheet.set_row(row, 30)
        row += 1
        vide = True
        for name, records, _src in groups:
            for item in self._rupture_forecast(records):
                rec = item['record']
                vide = False
                sheet.write_string(row, 0, name, fmt['text'])
                sheet.write_string(row, 1, rec.product_id.display_name or '',
                                   fmt['text'])
                sheet.write(row, 2, (rec.abc_class or '').upper(),
                            fmt['tag_' + ABC_COLOR.get(rec.abc_class, 'grey')])
                sheet.write_number(row, 3, rec.qty_virtual, fmt['qty'])
                sheet.write_number(row, 4, rec.consumption, fmt['qty'])
                sheet.write_number(row, 5, rec.coverage_days, fmt['qty'])
                sheet.write_number(row, 6, rec.lead_days_used, fmt['int'])
                sheet.write_datetime(row, 7, item['date_rupture'], fmt['date'])
                sheet.write_number(row, 8, item['marge'], fmt['qty'])
                sheet.write(row, 9, item['verdict'], fmt[
                    'tag_red' if item['marge'] < 1 else 'tag_orange'])
                row += 1
        if vide:
            sheet.write(row, 0, _(
                "Aucune reference ne devrait manquer avant sa prochaine "
                "livraison."), fmt['note'])
            row += 1

        # --- Evolution de la demande ----------------------------------
        row += 2
        sheet.write(row, 0, _("Evolution de la demande"), fmt['section'])
        row += 1
        sheet.merge_range(row, 0, row, 7, _(
            "Comparaison entre la consommation moyenne de toute la periode et "
            "celle des jours recents. Une hausse durable finit par vider le "
            "stock de securite calcule sur l'ancien rythme ; une baisse "
            "durable immobilise de la tresorerie. Les jours de rupture sont "
            "exclus de ces moyennes, sinon un article souvent manquant "
            "paraitrait en baisse alors qu'il est simplement absent."),
            fmt['note'])
        sheet.set_row(row, 46)
        row += 2
        entetes = [_("Magasin"), _("Article"), _("Profil"),
                   _("Conso moy/jour"), _("Conso recente/jour"),
                   _("Tendance"), _("Jours de rupture"), _("Lecture")]
        for col, titre in enumerate(entetes):
            sheet.write(row, col, titre, fmt['head'])
        sheet.set_row(row, 30)
        row += 1
        for name, records, _src in groups:
            mouvants = records.filtered(
                lambda r: r.alert in ('trend_up', 'trend_down')
                or r.stockout_days > 0)
            for rec in mouvants.sorted(key=lambda r: -r.amount_sold)[:40]:
                sheet.write_string(row, 0, name, fmt['text'])
                sheet.write_string(row, 1, rec.product_id.display_name or '',
                                   fmt['text'])
                sheet.write(row, 2, labels['profile'].get(
                    rec.demand_profile, ''),
                    fmt['tag_' + PROFILE_COLOR.get(rec.demand_profile, 'grey')])
                sheet.write_number(row, 3, rec.avg_daily, fmt['qty'])
                sheet.write_number(row, 4, rec.avg_daily_recent, fmt['qty'])
                sheet.write_number(row, 5, rec.trend, fmt['ratio'])
                sheet.write_number(row, 6, rec.stockout_days, fmt['int'])
                if rec.alert == 'trend_up':
                    lecture = _("Demande en hausse : le stock de securite "
                                "calcule sur l'ancien rythme devient court")
                elif rec.alert == 'trend_down':
                    lecture = _("Demande en baisse : reduire les quantites "
                                "avant d'immobiliser du stock")
                else:
                    lecture = _("A manque %(d)s jour(s) : la demande reelle "
                                "est superieure a la demande observee",
                                d=rec.stockout_days)
                sheet.write_string(row, 7, lecture, fmt['text'])
                row += 1

        # --- Comment lire le document ---------------------------------
        row += 2
        sheet.write(row, 0, _("Comment lire ce document"), fmt['section'])
        row += 1
        for titre, texte in self._analysis_legend(labels):
            sheet.write_string(row, 0, titre, fmt['total_text'])
            sheet.merge_range(row, 1, row, 7, texte, fmt['note'])
            sheet.set_row(row, 32)
            row += 1
        return sheet

    def _analysis_legend(self, labels):
        return [
            (_("Urgence"), _(
                "Croise le manque de couverture face au delai fournisseur "
                "avec la regularite des sorties, le poids economique et les "
                "ruptures deja subies. %(c)s : le manque est certain a bref "
                "delai. %(h)s : a passer dans la commande du jour. %(m)s : "
                "surveiller. Une reference qui sort une fois par mois n'est "
                "jamais urgente, meme sous son point de commande.",
                c=labels['urgency'].get('critical', 'Urgent'),
                h=labels['urgency'].get('high', 'Prioritaire'),
                m=labels['urgency'].get('medium', 'A surveiller'))),
            (_("Stock de securite"), _(
                "Marge destinee a absorber les aleas pendant le delai "
                "fournisseur. Il grandit avec l'irregularite de la demande et "
                "avec le delai, pas avec le volume vendu.")),
            (_("Point de commande"), _(
                "Niveau de declenchement : consommation attendue pendant le "
                "delai, plus le stock de securite. Des que le disponible "
                "prevu passe dessous, la reference apparait a commander.")),
            (_("Disponible prevu"), _(
                "Stock physique augmente des quantites deja commandees et non "
                "encore recues. C'est lui qu'on compare au point de commande, "
                "pour ne pas recommander ce qui est deja en route.")),
            (_("Couverture"), _(
                "Nombre de jours de consommation que represente le disponible "
                "prevu. Comparee au delai fournisseur, elle dit s'il reste du "
                "temps pour commander.")),
            (_("Profil de demande"), _(
                "%(r)s : sortie frequente et volumes stables, calcul fiable. "
                "%(i)s : sorties espacees. %(e)s : volumes irreguliers. "
                "%(l)s : rare et irregulier a la fois, le calcul statistique "
                "y perd sa valeur et l'oeil de l'acheteur reste necessaire.",
                r=labels['profile'].get('regular', 'Reguliere'),
                i=labels['profile'].get('intermittent', 'Intermittente'),
                e=labels['profile'].get('erratic', 'Erratique'),
                l=labels['profile'].get('lumpy', 'Sporadique'))),
            (_("Classe ABC"), _(
                "Poids economique de la reference. A = le haut du chiffre "
                "d'affaires, a surveiller de pres ; C = la longue traine, "
                "ou une rupture coute peu.")),
            (_("Jours de rupture"), _(
                "Journees passees sans stock. Elles sont exclues du calcul de "
                "la demande : un jour sans stock enregistre zero vente, et ce "
                "zero traduit une demande empechee, pas une absence de "
                "demande.")),
            (_("Effet jour de semaine"), _(
                "Coefficient applique a la demande attendue sur le delai a "
                "venir. Superieur a 1, la periode a couvrir tombe sur des "
                "jours forts.")),
        ]

    # ------------------------------------------------------------------
    # Assemblage
    # ------------------------------------------------------------------
    @api.model
    def build_report_xlsx(self, company):
        """Renvoie (nom_de_fichier, contenu_binaire) ou None si rien a dire."""
        if xlsxwriter is None:
            _logger.warning(
                "reappro_pos : xlsxwriter absent, le rapport est envoye sans "
                "piece jointe")
            return None
        records = self.sudo().search([
            ('company_id', '=', company.id),
            ('excluded', '=', False),
        ], order='warehouse_id, amount_sold desc')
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
            'title': _("Reapprovisionnement %s", company.name),
            'company': company.name,
        })
        fmt = self._xlsx_formats(book)
        self._write_analysis_sheet(book, fmt, groups, labels, company)
        self._write_extra_sheets(book, fmt, groups, labels, company)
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
        book.close()
        content = buffer.getvalue()
        buffer.close()

        filename = _("Reappro %(c)s %(d)s.xlsx", c=company.name,
                     d=fields.Date.context_today(self).strftime('%Y-%m-%d'))
        return filename, content

    @api.model
    def report_attachment(self, company):
        """Piece jointe prete a etre accrochee au courriel."""
        built = self.build_report_xlsx(company)
        if not built:
            return self.env['ir.attachment']
        filename, content = built
        return self.env['ir.attachment'].sudo().create({
            'name': filename,
            'datas': base64.b64encode(content),
            'mimetype': ('application/vnd.openxmlformats-officedocument.'
                         'spreadsheetml.sheet'),
            'res_model': 'res.company',
            'res_id': company.id,
        })
