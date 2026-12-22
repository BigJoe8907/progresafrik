# -*- coding: utf-8 -*-
"""Export Excel des virements d'un lot, lisible par n'importe quelle banque.

Chaque banque a son propre portail de virements groupés, mais toutes
acceptent — ou laissent saisir à partir de — un tableau simple : qui, chez
quelle banque, sur quel compte, combien, avec quel libellé. C'est ce que
produit ce classeur, sans rien supposer d'un établissement en particulier.

Trois feuilles :
  - « Virements » : une ligne par salarié, groupées par banque, avec un
    sous-total par banque et le total général ;
  - « Par banque » : le récapitulatif à reporter sur l'ordre signé ;
  - « Écartés » : les salariés du lot que le fichier ne paie pas, et
    pourquoi. Un salarié absent d'un fichier de virement ne se voit pas ;
    il faut qu'il soit écrit quelque part.
"""
import base64
import io
import re

import xlsxwriter

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import format_date


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    def action_exporter_virements_excel(self):
        """Télécharge le classeur des virements du lot."""
        self.ensure_one()
        par_banque, ecartes = self._ov_repartition()
        if not par_banque:
            raise UserError(_(
                "Aucun virement à exporter. Vérifiez que les bulletins du lot "
                "sont calculés et que les salariés ont un compte bancaire, "
                "avec sa banque, sur leur fiche."))
        contenu = self._ov_classeur_virements(par_banque, ecartes)
        nom = re.sub(r'[\\/:*?"<>|]+', '-', _("Virements - %s.xlsx", self.name or ""))
        piece = self.env['ir.attachment'].create({
            'name': nom,
            'datas': base64.b64encode(contenu),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % piece.id,
            'target': 'self',
        }

    def _ov_classeur_virements(self, par_banque, ecartes):
        """Le classeur, en octets."""
        self.ensure_one()
        societe = self.company_id
        devise = self.currency_id or societe.currency_id
        libelle = self._ov_libelle()
        avec_matricule = 'registration_number' in self.env['hr.employee']._fields
        format_montant = '#,##0' if not devise.decimal_places else '#,##0.%s' % ('0' * devise.decimal_places)

        flux = io.BytesIO()
        classeur = xlsxwriter.Workbook(flux, {'in_memory': True})
        f_titre = classeur.add_format({'bold': True, 'font_size': 14})
        f_info = classeur.add_format({'italic': True, 'font_color': '#555555'})
        f_entete = classeur.add_format({'bold': True, 'bg_color': '#1F1C83', 'font_color': '#FFFFFF',
                                        'border': 1, 'align': 'center', 'valign': 'vcenter',
                                        'text_wrap': True})
        f_texte = classeur.add_format({'border': 1})
        f_montant = classeur.add_format({'border': 1, 'num_format': format_montant})
        f_sous_total = classeur.add_format({'bold': True, 'bg_color': '#E8E8F3', 'border': 1})
        f_sous_total_mt = classeur.add_format({'bold': True, 'bg_color': '#E8E8F3', 'border': 1,
                                               'num_format': format_montant})
        f_total = classeur.add_format({'bold': True, 'bg_color': '#1F1C83', 'font_color': '#FFFFFF',
                                       'border': 1})
        f_total_mt = classeur.add_format({'bold': True, 'bg_color': '#1F1C83', 'font_color': '#FFFFFF',
                                          'border': 1, 'num_format': format_montant})

        banques = sorted(par_banque, key=lambda b: (b.name or '').upper())
        periode = "%s – %s" % (format_date(self.env, self.date_start),
                               format_date(self.env, self.date_end))
        entete_lot = [
            _("Société : %s", societe.name or ""),
            _("Lot : %s", self.name or ""),
            _("Période : %s", periode),
            _("Banque source : %s", self.bank_id.name or _("à préciser")),
            _("Édité le %s", format_date(self.env, fields.Date.context_today(self))),
        ]

        # --- Feuille 1 : les virements, banque par banque -------------------
        feuille = classeur.add_worksheet(_("Virements"))
        feuille.write(0, 0, _("Virements des salaires — %s", self.name or ""), f_titre)
        feuille.write(1, 0, "   ·   ".join(entete_lot), f_info)
        colonnes = [_("N°"), _("Matricule"), _("Nom et prénoms"), _("Banque"),
                    _("Code banque"), _("Compte / RIB"), _("Montant (%s)", devise.name),
                    _("Libellé")]
        largeurs = [5, 12, 34, 34, 12, 28, 16, 26]
        for col, (titre, largeur) in enumerate(zip(colonnes, largeurs)):
            feuille.write(3, col, titre, f_entete)
            feuille.set_column(col, col, largeur)
        feuille.freeze_panes(4, 0)
        ligne_xl, numero, total, nombre = 4, 0, 0.0, 0
        for banque in banques:
            lignes = par_banque[banque]
            for virement in lignes:
                numero += 1
                salarie = virement['salarie']
                feuille.write_number(ligne_xl, 0, numero, f_texte)
                feuille.write_string(ligne_xl, 1, (salarie.registration_number or "")
                                     if avec_matricule else "", f_texte)
                feuille.write_string(ligne_xl, 2, salarie.name or "", f_texte)
                feuille.write_string(ligne_xl, 3, banque.name or "", f_texte)
                feuille.write_string(ligne_xl, 4, banque.bic or "", f_texte)
                # Écrit comme du texte : un numéro de compte lu comme un
                # nombre perd ses zéros de tête et passe en notation 1,1E+11.
                feuille.write_string(ligne_xl, 5, "".join((virement['compte'].acc_number or "").split()),
                                     f_texte)
                feuille.write_number(ligne_xl, 6, virement['montant'], f_montant)
                feuille.write_string(ligne_xl, 7, libelle, f_texte)
                ligne_xl += 1
            sous_total = sum(v['montant'] for v in lignes)
            total += sous_total
            nombre += len(lignes)
            feuille.merge_range(ligne_xl, 0, ligne_xl, 5,
                                _("Total %(banque)s — %(n)s bénéficiaire(s)",
                                  banque=banque.name or "", n=len(lignes)), f_sous_total)
            feuille.write_number(ligne_xl, 6, sous_total, f_sous_total_mt)
            feuille.write_blank(ligne_xl, 7, None, f_sous_total)
            ligne_xl += 1
        feuille.merge_range(ligne_xl, 0, ligne_xl, 5,
                            _("TOTAL GÉNÉRAL — %s bénéficiaire(s)", nombre), f_total)
        feuille.write_number(ligne_xl, 6, total, f_total_mt)
        feuille.write_blank(ligne_xl, 7, None, f_total)

        # --- Feuille 2 : le récapitulatif par banque -------------------------
        recap = classeur.add_worksheet(_("Par banque"))
        recap.write(0, 0, _("Récapitulatif par banque — %s", self.name or ""), f_titre)
        for col, (titre, largeur) in enumerate(zip(
                [_("Banque"), _("Code banque"), _("Bénéficiaires"), _("Montant (%s)", devise.name)],
                [40, 14, 14, 18])):
            recap.write(2, col, titre, f_entete)
            recap.set_column(col, col, largeur)
        ligne_xl = 3
        for banque in banques:
            lignes = par_banque[banque]
            recap.write_string(ligne_xl, 0, banque.name or "", f_texte)
            recap.write_string(ligne_xl, 1, banque.bic or "", f_texte)
            recap.write_number(ligne_xl, 2, len(lignes), f_texte)
            recap.write_number(ligne_xl, 3, sum(v['montant'] for v in lignes), f_montant)
            ligne_xl += 1
        recap.write(ligne_xl, 0, _("TOTAL"), f_total)
        recap.write_blank(ligne_xl, 1, None, f_total)
        recap.write_number(ligne_xl, 2, nombre, f_total)
        recap.write_number(ligne_xl, 3, total, f_total_mt)

        # --- Feuille 3 : les salariés que ce fichier ne paie pas -------------
        if ecartes:
            feuille_ec = classeur.add_worksheet(_("Écartés"))
            feuille_ec.write(0, 0, _("Salariés du lot absents des virements"), f_titre)
            feuille_ec.write(1, 0, _("Ils ne seront pas payés par ce fichier. Complétez leur "
                                     "fiche, puis exportez de nouveau."), f_info)
            for col, (titre, largeur) in enumerate(zip(
                    [_("Matricule"), _("Nom et prénoms"), _("Motif"),
                     _("Net du bulletin (%s)", devise.name)], [12, 34, 40, 20])):
                feuille_ec.write(3, col, titre, f_entete)
                feuille_ec.set_column(col, col, largeur)
            for rang, (salarie, motif, net) in enumerate(ecartes, start=4):
                feuille_ec.write_string(rang, 0, (salarie.registration_number or "")
                                        if avec_matricule else "", f_texte)
                feuille_ec.write_string(rang, 1, salarie.name or "", f_texte)
                feuille_ec.write_string(rang, 2, motif, f_texte)
                feuille_ec.write_number(rang, 3, net, f_montant)

        classeur.close()
        return flux.getvalue()
