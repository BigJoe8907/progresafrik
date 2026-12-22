# -*- coding: utf-8 -*-
import base64
import io
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

try:
    import xlsxwriter
except ImportError:
    xlsxwriter = None


class PosEncaissementWizard(models.TransientModel):
    _name = 'pos.encaissement.wizard'
    _description = "Etat des encaissements du point de vente"

    date_from = fields.Date(string="Du", required=True)
    date_to = fields.Date(string="Au", required=True)
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company)
    config_ids = fields.Many2many(
        'pos.config', string="Caisses",
        help="Laisser vide pour prendre toutes les caisses de la societe.")
    column_mode = fields.Selection([
        ('method', "Mode de paiement"),
        ('journal', "Journal comptable"),
    ], string="Colonnes", default='method', required=True,
        help="Mode de paiement pour lire l'etat comme en caisse. Journal "
             "comptable pour le rapprocher directement du releve bancaire ou du "
             "brouillard de caisse.")

    file_data = fields.Binary(string="Fichier", readonly=True, attachment=False)
    file_name = fields.Char(string="Nom du fichier", readonly=True)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        today = fields.Date.context_today(self)
        values.setdefault('date_from', today.replace(day=1))
        values.setdefault('date_to', today)
        return values

    # ==================================================================
    # Donnees
    # ==================================================================
    def _domain(self):
        self.ensure_one()
        tz = self.env.user.tz or 'UTC'
        # La borne est elargie d'un jour de chaque cote : le filtre porte sur des
        # horodatages UTC alors que le regroupement se fait en heure locale. Les
        # journees hors periode sont ecartees a la construction du tableau.
        dt_from = datetime.combine(self.date_from - timedelta(days=1), time.min)
        dt_to = datetime.combine(self.date_to + timedelta(days=2), time.min)
        domain = [
            ('company_id', '=', self.company_id.id),
            ('date', '>=', dt_from),
            ('date', '<', dt_to),
        ]
        if self.config_ids:
            domain.append(('config_id', 'in', self.config_ids.ids))
        return domain

    def build_matrix(self):
        """Construit le tableau croise : caisse > jour en lignes, mode en colonnes.

        Renvoie un dictionnaire directement exploitable par le PDF comme par le
        tableur, pour que les deux sorties ne puissent pas diverger.
        """
        self.ensure_one()
        if self.date_from > self.date_to:
            raise UserError(_("La date de debut doit preceder la date de fin."))

        col_field = 'payment_method_id' if self.column_mode == 'method' else 'journal_id'
        # `pos.encaissement.report` et non `pos.payment` : les acomptes encaisses
        # n'ont pas de paiement POS, et les imputations d'acompte en ont un sans
        # qu'aucun argent n'entre en caisse. Voir le modele pour le detail.
        groups = self.env['pos.encaissement.report']._read_group(
            self._domain(),
            ['config_id', 'date:day', col_field, 'source'],
            ['amount:sum'])

        # Les colonnes sont regroupees par libelle, et non par identifiant :
        # chaque caisse possede ses propres modes de paiement et ses propres
        # journaux, portant les memes noms. Les distinguer produirait deux
        # colonnes Especes dont l'une serait vide pour chaque caisse. La caisse
        # etant deja un axe de lignes, l'information n'est pas perdue.
        columns, cells = {}, {}
        for config, day, col, source, amount in groups:
            if not day:
                continue
            jour = day.date() if isinstance(day, datetime) else day
            if not (self.date_from <= jour <= self.date_to):
                continue
            base = col.display_name if col else _("Non renseigne")
            # Un acompte encaisse en especes est bien entre par la caisse, mais
            # il ne provient pas d'une vente du jour : il a sa propre colonne, a
            # cote de celle du meme mode de paiement. Le total par caisse reste
            # le montant reellement encaisse.
            #
            # Le remboursement rejoint la colonne d'acompte, en negatif : cette
            # colonne donne donc le mouvement NET des acomptes. Un acompte verse
            # puis rembourse sur la periode s'y annule, comme il s'annule dans
            # le tiroir.
            is_acompte = source != 'sale'
            key_col = _("%(mode)s (acompte)", mode=base) if is_acompte else base
            columns[key_col] = is_acompte
            cells.setdefault((config.id, jour), {})
            cells[(config.id, jour)][key_col] = \
                cells[(config.id, jour)].get(key_col, 0.0) + (amount or 0.0)

        # Tri alphabetique : « Especes » precede « Especes (acompte) », les deux
        # colonnes d'un meme mode restent donc cote a cote.
        col_ids = sorted(columns)
        config_ids = {config_id for (config_id, _jour) in cells}
        config_names = {
            c.id: c.display_name
            for c in self.env['pos.config'].browse(
                [i for i in config_ids if i]).exists()}
        # Un acompte rembourse hors session, ou un paiement dont la session a
        # ete supprimee, n'a pas de caisse : le montant existe et doit rester
        # dans le total plutot que de disparaitre du tableau.
        for config_id in config_ids:
            config_names.setdefault(config_id, _("Sans caisse"))

        blocs = []
        totaux_generaux = {c: 0.0 for c in col_ids}
        for config_id in sorted(config_names, key=lambda i: config_names[i]):
            lignes, sous_total = [], {c: 0.0 for c in col_ids}
            jours = sorted(j for (cid, j) in cells if cid == config_id)
            for jour in jours:
                valeurs = cells[(config_id, jour)]
                montants = [valeurs.get(c, 0.0) for c in col_ids]
                for c, m in zip(col_ids, montants):
                    sous_total[c] += m
                    totaux_generaux[c] += m
                lignes.append({
                    'jour': jour,
                    'jour_label': jour.strftime('%d/%m/%Y'),
                    'montants': montants,
                    'total': sum(montants),
                })
            blocs.append({
                'config_name': config_names[config_id],
                'lignes': lignes,
                'sous_total': [sous_total[c] for c in col_ids],
                'sous_total_general': sum(sous_total.values()),
            })

        return {
            'colonnes': col_ids,
            'colonnes_acompte': [columns[c] for c in col_ids],
            'blocs': blocs,
            'totaux': [totaux_generaux[c] for c in col_ids],
            'total_general': sum(totaux_generaux.values()),
            'date_from': self.date_from.strftime('%d/%m/%Y'),
            'date_to': self.date_to.strftime('%d/%m/%Y'),
            'societe': self.company_id.display_name,
            'devise': self.company_id.currency_id.name,
            'colonne_titre': dict(self._fields['column_mode'].selection)[self.column_mode],
            'caisses': ", ".join(self.config_ids.mapped('name')) or _("Toutes les caisses"),
        }

    # ==================================================================
    # Sorties
    # ==================================================================
    def action_export_pdf(self):
        self.ensure_one()
        self.build_matrix()  # valide les dates et remonte une erreur claire
        return self.env.ref(
            'pos_encaissements.action_report_encaissements').report_action(self)

    def action_export_xlsx(self):
        self.ensure_one()
        if xlsxwriter is None:
            raise UserError(_(
                "La bibliotheque xlsxwriter n'est pas disponible sur ce serveur. "
                "Utilisez l'export PDF, ou le bouton de telechargement de la vue "
                "croisee depuis Point de vente > Analyse > Encaissements."))
        data = self.build_matrix()

        stream = io.BytesIO()
        book = xlsxwriter.Workbook(stream, {'in_memory': True})
        sheet = book.add_worksheet("Encaissements")

        f_titre = book.add_format({'bold': True, 'font_size': 14, 'font_name': 'Arial'})
        f_soustitre = book.add_format({'font_size': 10, 'font_name': 'Arial',
                                       'font_color': '#595959'})
        f_entete = book.add_format({
            'bold': True, 'font_size': 10, 'font_name': 'Arial', 'bg_color': '#2E5C8A',
            'font_color': '#FFFFFF', 'border': 1, 'align': 'center', 'valign': 'vcenter',
            'text_wrap': True})
        # Teinte plus claire pour les colonnes d'acompte : le tableau en compte
        # deux par mode de paiement, l'oeil doit les apparier d'un coup.
        f_entete_acompte = book.add_format({
            'bold': True, 'font_size': 10, 'font_name': 'Arial', 'bg_color': '#6D93BC',
            'font_color': '#FFFFFF', 'border': 1, 'align': 'center', 'valign': 'vcenter',
            'text_wrap': True, 'italic': True})
        f_caisse = book.add_format({
            'bold': True, 'font_size': 10, 'font_name': 'Arial', 'bg_color': '#D9E2F3',
            'border': 1})
        f_jour = book.add_format({'font_size': 10, 'font_name': 'Arial', 'border': 1})
        f_montant = book.add_format({
            'font_size': 10, 'font_name': 'Arial', 'border': 1, 'num_format': '#,##0'})
        f_sous_total = book.add_format({
            'bold': True, 'font_size': 10, 'font_name': 'Arial', 'border': 1,
            'bg_color': '#EDF1F8', 'num_format': '#,##0'})
        f_sous_total_lib = book.add_format({
            'bold': True, 'font_size': 10, 'font_name': 'Arial', 'border': 1,
            'bg_color': '#EDF1F8'})
        f_total = book.add_format({
            'bold': True, 'font_size': 10, 'font_name': 'Arial', 'border': 1,
            'bg_color': '#1F3864', 'font_color': '#FFFFFF', 'num_format': '#,##0'})
        f_total_lib = book.add_format({
            'bold': True, 'font_size': 10, 'font_name': 'Arial', 'border': 1,
            'bg_color': '#1F3864', 'font_color': '#FFFFFF'})

        nb_col = len(data['colonnes'])
        sheet.set_column(0, 0, 26)
        sheet.set_column(1, nb_col + 1, 16)
        sheet.freeze_panes(7, 1)

        sheet.write(0, 0, "Encaissements du point de vente", f_titre)
        sheet.write(1, 0, "%s — du %s au %s"
                    % (data['societe'], data['date_from'], data['date_to']), f_soustitre)
        sheet.write(2, 0, "Caisses : %s" % data['caisses'], f_soustitre)
        sheet.write(3, 0, "Colonnes : %s — montants en %s"
                    % (data['colonne_titre'], data['devise']), f_soustitre)
        sheet.write(4, 0, "Reglements de vente et acomptes encaisses. Hors "
                          "imputations d'acompte. Les colonnes « (acompte) » "
                          "isolent les acomptes, remboursements deduits.",
                    f_soustitre)

        ligne = 6
        sheet.write(ligne, 0, "Caisse / Jour", f_entete)
        for i, nom in enumerate(data['colonnes']):
            sheet.write(ligne, i + 1, nom,
                        f_entete_acompte if data['colonnes_acompte'][i]
                        else f_entete)
        sheet.write(ligne, nb_col + 1, "Total", f_entete)
        ligne += 1

        for bloc in data['blocs']:
            sheet.write(ligne, 0, bloc['config_name'], f_caisse)
            for i in range(nb_col + 1):
                sheet.write(ligne, i + 1, '', f_caisse)
            ligne += 1
            for l in bloc['lignes']:
                sheet.write(ligne, 0, l['jour_label'], f_jour)
                for i, m in enumerate(l['montants']):
                    sheet.write_number(ligne, i + 1, m, f_montant)
                sheet.write_number(ligne, nb_col + 1, l['total'], f_montant)
                ligne += 1
            sheet.write(ligne, 0, "Total %s" % bloc['config_name'], f_sous_total_lib)
            for i, m in enumerate(bloc['sous_total']):
                sheet.write_number(ligne, i + 1, m, f_sous_total)
            sheet.write_number(ligne, nb_col + 1, bloc['sous_total_general'], f_sous_total)
            ligne += 2

        sheet.write(ligne, 0, "TOTAL GENERAL", f_total_lib)
        for i, m in enumerate(data['totaux']):
            sheet.write_number(ligne, i + 1, m, f_total)
        sheet.write_number(ligne, nb_col + 1, data['total_general'], f_total)

        book.close()
        nom = "Encaissements_%s_%s.xlsx" % (
            self.date_from.strftime('%Y%m%d'), self.date_to.strftime('%Y%m%d'))
        self.write({
            'file_data': base64.b64encode(stream.getvalue()),
            'file_name': nom,
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/pos.encaissement.wizard/%s/file_data/%s?download=true'
                   % (self.id, nom),
            'target': 'self',
        }

    def action_open_pivot(self):
        """Ouvre la vue croisee a l'ecran, filtree sur la meme periode."""
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id(
            'pos_encaissements.action_pos_encaissements')
        action['domain'] = self._domain()
        action['context'] = {}
        return action
