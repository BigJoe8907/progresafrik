# -*- coding: utf-8 -*-
"""Écran de l'ordre de virement (maquette « Ordre de virement — salaires » du 22/10/2026).

Le lot de paie vu depuis Banques Employés › Ordres de virement : les ordres générés, un par
banque, leurs totaux, les salariés écartés faute de compte et ce qu'il reste à vérifier avant
l'envoi à la banque.

Affichage seulement : rien ici ne change la génération des ordres ni l'export.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import formatLang

# Couleurs des barres « Totaux par banque », de la banque la plus servie à la moins servie
COULEURS_BANQUES = ['#1F1C83', '#2F8A57', '#B54708', '#B42318', '#7A2E9E', '#44465A']


def masquer_compte(numero):
    """« 1412 •••• 0457 » : le début et la fin du compte, le milieu masqué à l'écran.

    Le numéro complet reste sur la fiche du salarié, l'ordre imprimé et l'export Excel.
    """
    brut = "".join((numero or "").split())
    if len(brut) <= 8:
        return brut
    return "%s •••• %s" % (brut[:4], brut[-4:])


class HrPayslipRunEcran(models.Model):
    _inherit = 'hr.payslip.run'

    vf_ov_etat = fields.Selection([('a_generer', "À générer"), ('genere', "Généré")],
                                  string="Ordre de virement", compute='_compute_vf_ov')
    vf_ov_kicker = fields.Char(string="Ordres du lot", compute='_compute_vf_ov')
    vf_ov_titre = fields.Char(string="Intitulé", compute='_compute_vf_ov')
    vf_ov_objet = fields.Char(string="Objet", compute='_compute_vf_ov')
    vf_ov_banque_source = fields.Char(string="Banque Source (nom)", compute='_compute_vf_ov')
    vf_ov_total = fields.Monetary(string="Montant Total (Net)", compute='_compute_vf_ov')
    vf_ov_net_lot = fields.Monetary(string="Net du lot", compute='_compute_vf_ov_net_lot')
    vf_ov_nb_beneficiaires = fields.Integer(string="Bénéficiaires", compute='_compute_vf_ov')
    vf_ov_nb_banques = fields.Integer(string="Banques", compute='_compute_vf_ov')
    vf_ov_nb_ecartes = fields.Integer(string="Écartés", compute='_compute_vf_ov')
    vf_ov_lot_label = fields.Char(string="Lot de paie", compute='_compute_vf_ov')
    vf_ov_line_ids = fields.Many2many('hr.virement.ordre.line', string="Lignes de distribution",
                                      compute='_compute_vf_ov')
    vf_ov_alerte_html = fields.Html(string="Salariés écartés (alerte)", sanitize=False,
                                    compute='_compute_vf_ov')
    vf_ov_banques_html = fields.Html(string="Totaux par banque", sanitize=False,
                                     compute='_compute_vf_ov')
    vf_ov_ecartes_html = fields.Html(string="Salariés écartés", sanitize=False,
                                     compute='_compute_vf_ov')
    vf_ov_controles_html = fields.Html(string="Avant l'envoi à la banque", sanitize=False,
                                       compute='_compute_vf_ov')

    @api.depends('slip_ids.state', 'slip_ids.line_ids.total')
    def _compute_vf_ov_net_lot(self):
        """Net à payer du lot : la somme des lignes NET des bulletins non annulés."""
        for rec in self:
            bulletins = rec.slip_ids.filtered(lambda s: s.state != 'cancel')
            rec.vf_ov_net_lot = sum(
                bulletins.line_ids.filtered(lambda l: l.code == 'NET').mapped('total'))

    def _vf_ov_ecartes(self):
        """Salariés du lot que l'ordre de virement laisse de côté : [(salarié, motif, net)].

        La règle est celle de la génération et de l'export : la même
        répartition, lue au même endroit.
        """
        self.ensure_one()
        return self._ov_repartition()[1]

    @api.depends('name', 'bank_id', 'company_id', 'slip_ids.state', 'virement_ordre_ids.amount',
                 'virement_ordre_ids.line_ids')
    def _compute_vf_ov(self):
        for rec in self:
            ordres = rec.virement_ordre_ids.sorted(lambda o: (-o.amount, o.name or ''))
            bulletins = rec.slip_ids.filtered(lambda s: s.state != 'cancel')
            ecartes = rec._vf_ov_ecartes() if rec._origin.id else []
            noms = sorted(ordres.mapped('name'))
            objet = ordres[:1].objet or _("salaires nets")

            rec.vf_ov_etat = 'genere' if ordres else 'a_generer'
            if noms:
                plage = noms[0] if len(noms) == 1 else _("%(first)s à %(last)s", first=noms[0], last=noms[-1])
                rec.vf_ov_kicker = _("%(plage)s · un ordre par banque", plage=plage)
            else:
                rec.vf_ov_kicker = _("Aucun ordre généré · un ordre par banque")
            rec.vf_ov_objet = objet
            rec.vf_ov_titre = _("Virement de fonds pour %s", objet)
            rec.vf_ov_banque_source = rec.bank_id.name or ''
            rec.vf_ov_total = sum(ordres.mapped('amount'))
            rec.vf_ov_nb_beneficiaires = len(ordres.line_ids)
            rec.vf_ov_nb_banques = len(ordres)
            rec.vf_ov_nb_ecartes = len(ecartes)
            rec.vf_ov_lot_label = _("%(lot)s · %(n)s bulletins", lot=rec.name or '', n=len(bulletins))
            rec.vf_ov_line_ids = ordres.line_ids
            rec.vf_ov_alerte_html = rec._vf_ov_alerte_html(ecartes, bool(ordres))
            rec.vf_ov_banques_html = rec._vf_ov_banques_html(ordres)
            rec.vf_ov_ecartes_html = rec._vf_ov_ecartes_html(ecartes)
            rec.vf_ov_controles_html = rec._vf_ov_controles_html(bulletins, ecartes, ordres)

    def _vf_ov_montant(self, montant):
        return formatLang(self.env, montant, digits=0)

    def _vf_ov_alerte_html(self, ecartes, genere):
        if not ecartes:
            return False
        noms = [salarie.name for salarie, _motif, _net in ecartes]
        liste = ", ".join(noms[:10]) + (", …" if len(noms) > 10 else "")
        if genere:
            return Markup(_("<b>Ordre de virement généré sans %(n)s salarié(s)</b>, faute de compte "
                            "bancaire renseigné : %(liste)s.")) % {'n': len(noms), 'liste': liste}
        return Markup(_("<b>%(n)s salarié(s) sans compte bancaire</b> seront écartés de l'ordre "
                        "de virement : %(liste)s.")) % {'n': len(noms), 'liste': liste}

    def _vf_ov_banques_html(self, ordres):
        if not ordres:
            return Markup('<p class="vf_ov_empty">%s</p>') % _(
                "Aucun ordre de virement pour ce lot : « Générer Ordre de virement » en produit "
                "un par banque.")
        plus_gros = max(ordres.mapped('amount')) or 1.0
        lignes = Markup('').join(
            Markup('<div class="vf_ov_bank" title="%s"><span class="vf_ov_bank_name">%s</span>'
                   '<span class="vf_ov_bank_count">%s</span><span class="vf_ov_bank_track">'
                   '<span class="vf_ov_bank_fill" style="width: %s%%; background: %s"></span></span>'
                   '<span class="vf_ov_bank_amount">%s</span></div>') % (
                ordre.name, ordre.target_bank_id.name or _("Banque non renseignée"), len(ordre.line_ids),
                max(2, round(ordre.amount / plus_gros * 100)), COULEURS_BANQUES[index % len(COULEURS_BANQUES)],
                self._vf_ov_montant(ordre.amount))
            for index, ordre in enumerate(ordres))
        total = Markup('<div class="vf_ov_bank vf_ov_bank_total"><span class="vf_ov_bank_name">%s</span>'
                       '<span class="vf_ov_bank_count">%s</span><span></span>'
                       '<span class="vf_ov_bank_amount">%s</span></div>') % (
            _("Toutes les banques"), len(ordres.line_ids), self._vf_ov_montant(sum(ordres.mapped('amount'))))
        return Markup('<div class="vf_ov_banks">%s%s</div>') % (lignes, total)

    def _vf_ov_ecartes_html(self, ecartes):
        if not ecartes:
            return Markup('<p class="vf_ov_empty">%s</p>') % _(
                "Aucun salarié écarté : chaque salarié du lot a un compte bancaire avec sa banque.")
        lignes = Markup('').join(
            Markup('<tr><td><b>%s</b></td><td>%s</td><td class="text-end">%s</td>'
                   '<td class="text-end"><a href="/odoo/hr.employee/%s">%s</a></td></tr>') % (
                salarie.name, motif, self._vf_ov_montant(net), salarie.id, _("Ouvrir la fiche ›"))
            for salarie, motif, net in ecartes)
        return Markup(
            '<p class="vf_ov_note">%s</p><table class="table vf_ov_table"><thead><tr><th>%s</th>'
            '<th>%s</th><th class="text-end">%s</th><th></th></tr></thead><tbody>%s</tbody></table>') % (
            _("Ils ne figurent dans aucun ordre de ce lot et ne seront pas payés par virement tant que "
              "leur fiche n'a pas de compte bancaire exploitable (onglet Informations personnelles)."),
            _("Employé"), _("Motif"), _("Net du bulletin"), lignes)

    def _vf_ov_controles_html(self, bulletins, ecartes, ordres):
        a_calculer = bulletins.filtered(lambda s: not s.line_ids)
        items = []
        if a_calculer:
            items.append(('warn', _("Bulletins du lot à calculer"), str(len(a_calculer))))
        else:
            items.append(('ok' if bulletins else 'todo', _("Bulletins du lot calculés"), str(len(bulletins))))
        items.append(('danger' if ecartes else 'ok', _("Salariés sans compte bancaire"), str(len(ecartes))))
        if ordres:
            items.append(('ok', _("Ordres de virement générés"),
                          _("%s banque(s)", len(ordres))))
        else:
            items.append(('warn', _("Ordres de virement générés"), _("À faire")))
        return Markup('<div class="vf_checklist">%s</div>') % Markup('').join(
            Markup('<div class="vf_check vf_check_%s"><span class="vf_check_dot"></span>'
                   '<span class="vf_check_label">%s</span><span class="vf_check_code">%s</span></div>')
            % item for item in items)

    def action_imprimer_ordres_virement(self):
        """Imprime les ordres déjà générés, sans les refaire (« Générer » les recalcule)."""
        self.ensure_one()
        if not self.virement_ordre_ids:
            raise UserError(_("Aucun ordre de virement n'a encore été généré pour ce lot."))
        return self.env.ref('ordre_virement.action_report_virement_ordre').report_action(
            self.virement_ordre_ids)

    def action_voir_salaries_ecartes(self):
        """Les fiches des salariés écartés, pour leur saisir un compte bancaire."""
        self.ensure_one()
        salaries = [salarie.id for salarie, _motif, _net in self._vf_ov_ecartes()]
        return {
            'type': 'ir.actions.act_window',
            'name': _("Salariés écartés de l'ordre de virement"),
            'res_model': 'hr.employee',
            'view_mode': 'list,form',
            'views': [(False, 'list'), (False, 'form')],
            'domain': [('id', 'in', salaries)],
        }


class HrVirementOrdreLineEcran(models.Model):
    _inherit = 'hr.virement.ordre.line'

    target_bank_id = fields.Many2one(related='ordre_id.target_bank_id', string="Banque Destination")
    vf_compte_masque = fields.Char(string="Numéro de Compte / IBAN", compute='_compute_vf_compte_masque')

    @api.depends('account_number')
    def _compute_vf_compte_masque(self):
        for ligne in self:
            ligne.vf_compte_masque = masquer_compte(ligne.account_number)
