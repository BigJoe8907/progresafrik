# -*- coding: utf-8 -*-
"""Export Excel d'une version du plan (courante ou figee)."""
import io
import re

import xlsxwriter

from odoo import _, models
from odoo.tools import html2plaintext

from .tresorerie_imprevus import refs_des_flux


class TresoreriePlanExport(models.Model):
    _inherit = 'tresorerie.plan'

    def action_exporter_xlsx(self):
        self.ensure_one()
        self.check_access('read')
        return {
            'type': 'ir.actions.act_url',
            'url': '/plan_tresorerie/export/%s' % self.id,
            'target': 'self',
        }

    def action_imprimer(self):
        self.ensure_one()
        self.check_access('read')
        return self.env.ref(
            'plan_tresorerie.action_report_tresorerie_plan').report_action(self)

    def _nom_export(self):
        self.ensure_one()
        nom = re.sub(r'[^A-Za-z0-9_-]+', '_', "%s_%s" % (
            self.company_id.name, self.name)).strip('_')
        return "Plan_tresorerie_%s.xlsx" % nom

    def _export_xlsx(self):
        """Classeur : synthese, semaines, jours, mois, flux, alertes,
        hypotheses. Renvoie les octets du fichier."""
        self.ensure_one()
        sortie = io.BytesIO()
        # Textes ecrits tels quels : un libelle saisi « =... » ne devient
        # ni formule ni lien dans le fichier remis a la direction.
        classeur = xlsxwriter.Workbook(sortie, {
            'in_memory': True, 'strings_to_formulas': False,
            'strings_to_urls': False})
        titre = classeur.add_format({'bold': True, 'font_size': 14})
        entete = classeur.add_format({
            'bold': True, 'bg_color': '#1F3A5F', 'font_color': '#FFFFFF',
            'border': 1, 'text_wrap': True, 'valign': 'vcenter'})
        montant = classeur.add_format({'num_format': '#,##0;[Red]-#,##0'})
        montant_gras = classeur.add_format({
            'num_format': '#,##0;[Red]-#,##0', 'bold': True})
        alerte = classeur.add_format({
            'num_format': '#,##0;[Red]-#,##0', 'bg_color': '#FDE2E1'})
        date_fmt = classeur.add_format({'num_format': 'dd/mm/yyyy'})
        texte = classeur.add_format({'text_wrap': True, 'valign': 'top'})

        def tableau(feuille, ligne, colonnes, lignes, largeurs=None):
            for col, nom in enumerate(colonnes):
                feuille.write(ligne, col, nom, entete)
            for i, valeurs in enumerate(lignes, start=ligne + 1):
                for col, (valeur, fmt) in enumerate(valeurs):
                    if valeur is False or valeur is None:
                        feuille.write_blank(i, col, None, fmt)
                    elif hasattr(valeur, 'strftime'):
                        feuille.write_datetime(i, col, valeur, fmt
                                               or date_fmt)
                    else:
                        feuille.write(i, col, valeur, fmt)
            for col, largeur in enumerate(largeurs or []):
                feuille.set_column(col, col, largeur)
            feuille.freeze_panes(ligne + 1, 0)
            return ligne + len(lignes) + 1

        # --- Synthese ---------------------------------------------------
        feuille = classeur.add_worksheet(_("Synthese"))
        feuille.write(0, 0, _("Plan de tresorerie - %s",
                              self.company_id.name), titre)
        infos = [
            (_("Version"), self.name),
            (_("Calcule le"), self.date_ref),
            (_("Horizon"), _("%(nb)s semaines, du %(du)s au %(au)s",
                             nb=self.nb_semaines,
                             du=self.date_debut and
                             self.date_debut.strftime('%d/%m/%Y') or '',
                             au=self.date_fin and
                             self.date_fin.strftime('%d/%m/%Y') or '')),
            (_("Tresorerie de l'instant"), self.tresorerie_actuelle),
            (_("Lignes de credit"), self.plafond_total),
            (_("Capacite"), self.capacite_actuelle),
            (_("Seuil d'alerte"), self.seuil_alerte),
            (_("Solde en fin d'horizon"), self.solde_fin),
            (_("Premiere tension"), self.tension_date or _("Aucune")),
            (_("Motif"), self.tension_motif or ''),
        ]
        for i, (libelle, valeur) in enumerate(infos, start=2):
            feuille.write(i, 0, libelle, montant_gras)
            if hasattr(valeur, 'strftime'):
                feuille.write_datetime(i, 1, valeur, date_fmt)
            elif isinstance(valeur, (int, float)):
                feuille.write_number(i, 1, valeur, montant)
            else:
                feuille.write(i, 1, valeur or '')
        ligne = len(infos) + 3
        if self.note_semaine:
            feuille.write(ligne, 0, _("Note de la semaine"), montant_gras)
            feuille.write(ligne, 1, self.note_semaine, texte)
            ligne += 1
        if self.synthese:
            feuille.write(ligne, 0, _("Synthese"), montant_gras)
            feuille.write(ligne, 1, html2plaintext(self.synthese), texte)
        feuille.set_column(0, 0, 28)
        feuille.set_column(1, 1, 90)

        # Libelles traduits ici : dans la fonction imbriquee, ``_`` ne
        # retrouve pas la langue de l'utilisateur.
        entetes_periodes = [
            _("Periode"), _("Du"), _("Au"), _("Solde initial"),
            _("Encaissements"), _("Decaissements"), _("dont P1"),
            _("dont P2"), _("dont P3"), _("Solde final"), _("Seuil"),
            _("Marge"), _("Capacite"), _("Alerte")]

        def periodes(nom, enregistrements):
            feuille = classeur.add_worksheet(nom)
            colonnes = entetes_periodes
            lignes = []
            for p in enregistrements.sorted('date_debut'):
                fmt_solde = alerte if p.alerte else montant_gras
                lignes.append([
                    (p.libelle, None), (p.date_debut, date_fmt),
                    (p.date_fin, date_fmt), (p.solde_initial, montant),
                    (p.encaissements, montant), (p.decaissements, montant),
                    (p.decaissements_p1, montant),
                    (p.decaissements_p2, montant),
                    (p.decaissements_p3, montant),
                    (p.solde_final, fmt_solde), (p.seuil, montant),
                    (p.marge, montant), (p.capacite, montant),
                    (p.alerte_motif or '', None)])
            tableau(feuille, 0, colonnes, lignes,
                    [26, 11, 11] + [15] * 10 + [26])

        periodes(_("Semaines"), self.semaine_ids)
        periodes(_("14 jours"), self.jour_ids)
        periodes(_("Mois"), self.mois_ids)

        # --- Flux -------------------------------------------------------
        feuille = classeur.add_worksheet(_("Flux"))
        selection = dict(self.env['tresorerie.flux']._fields['etat']
                         .selection)
        colonnes = [_("Date"), _("Semaine du"), _("Rubrique"), _("Priorite"),
                    _("Etat"), _("Tiers"), _("Libelle"), _("Compte"),
                    _("Echeance"), _("Encaissement"), _("Decaissement"),
                    _("Piece"), _("Hypothese")]
        lignes = []
        # Noms lus en sudo, comme dans une liste : l'acces au plan est
        # controle, pas forcement celui aux factures (commissaire aux
        # comptes, lecteur).
        flux = self.flux_ids.sudo()
        pieces = flux._noms_sources()
        for f in flux.sorted(lambda f: (f.date, f.id)):
            lignes.append([
                (f.date, date_fmt), (f.semaine, date_fmt),
                (f.rubrique_id.name or '', None),
                ((f.priorite or '').upper(), None),
                (selection.get(f.etat, ''), None),
                (f.partner_id.display_name or '', None),
                (f.libelle or '', None), (f.compte_id.name or '', None),
                (f.date_echeance, date_fmt), (f.encaissement, montant),
                (f.decaissement, montant),
                (pieces.get(f.id, ''), None),
                (f.hypothese or '', None)])
        fin = tableau(feuille, 0, colonnes, lignes,
                      [11, 11, 26, 8, 10, 26, 30, 18, 11, 15, 15, 22, 60])
        feuille.autofilter(0, 0, max(fin - 1, 1), len(colonnes) - 1)

        # --- Alertes ----------------------------------------------------
        feuille = classeur.add_worksheet(_("Alertes"))
        gravites = dict(self.env['tresorerie.anomalie']._fields['gravite']
                        .selection)
        categories = dict(self.env['tresorerie.anomalie']
                          ._fields['categorie'].selection)
        lignes = [[(gravites.get(a.gravite, ''), None),
                   (categories.get(a.categorie, ''), None),
                   (a.date, date_fmt), (a.montant, montant),
                   (a.message or '', texte)] for a in self.anomalie_ids]
        tableau(feuille, 0, [_("Gravite"), _("Categorie"), _("Date"),
                             _("Montant"), _("Message")], lignes,
                [12, 22, 11, 15, 100])

        # --- Hypotheses -------------------------------------------------
        feuille = classeur.add_worksheet(_("Hypotheses"))
        feuille.write(0, 0, _("Hypotheses et regles de calcul"), titre)
        for i, ligne_texte in enumerate(
                [l for l in html2plaintext(self.hypotheses or '').split('\n')
                 if l.strip()], start=2):
            feuille.write(i, 0, ligne_texte.strip(' *'), texte)
        feuille.set_column(0, 0, 140)

        classeur.close()
        return sortie.getvalue()


class TresorerieFluxExport(models.Model):
    _inherit = 'tresorerie.flux'

    def _noms_sources(self):
        """{flux.id: nom de la piece}, une lecture par modele plutot
        qu'une par flux ; vide si la piece a ete supprimee depuis."""
        par_modele = {}
        for flux_id, ref in refs_des_flux(self).items():
            modele, ident = ref.split(',')
            par_modele.setdefault(modele, []).append((flux_id, int(ident)))
        noms = {}
        for modele, couples in par_modele.items():
            if modele not in self.env:  # module desinstalle depuis
                par_id = {}
            else:
                existantes = self.env[modele].browse(
                    list({ident for __, ident in couples})).exists()
                par_id = {piece.id: piece.display_name
                          for piece in existantes}
            for flux_id, ident in couples:
                noms[flux_id] = par_id.get(ident) or ''
        return noms
