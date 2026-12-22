# -*- coding: utf-8 -*-
"""Scenarios : « et si... » sur le plan courant, sans rien enregistrer dans
le plan. Chaque scenario combine des hypotheses (ventes en baisse, clients
qui paient plus tard, depense supplementaire, rubrique retiree) et garde le
resultat de son dernier calcul pour la comparaison."""
import io
import json
import re

import xlsxwriter
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .tresorerie_config import GROUPE_RAF, a_le_role

TYPES_HYPOTHESE = [
    ('ajustement', "Variation d'une rubrique (%)"),
    ('decalage', "Decalage d'une rubrique (jours)"),
    ('ajout', "Flux supplementaire"),
    ('exclusion', "Rubrique retiree"),
]


def _fmt(montant):
    return "{:,.0f}".format(montant or 0.0).replace(",", " ")


class TresorerieScenario(models.Model):
    _name = 'tresorerie.scenario'
    _description = "Scenario de tresorerie"
    _inherit = ['tresorerie.societe.mixin']
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    name = fields.Char(string="Scenario", required=True)
    description = fields.Text(string="Description")
    company_id = fields.Many2one('res.company', string="Societe",
                                 required=True, index=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    active = fields.Boolean(default=True)
    ligne_ids = fields.One2many('tresorerie.scenario.ligne', 'scenario_id',
                                string="Hypotheses", copy=True)
    # --- Resultat du dernier calcul --------------------------------------
    date_calcul = fields.Datetime(string="Calcule le", readonly=True,
                                  copy=False)
    tension_date = fields.Date(string="Tension", readonly=True, copy=False)
    point_bas = fields.Monetary(string="Point bas", readonly=True,
                                copy=False)
    point_bas_au = fields.Date(string="Point bas au", readonly=True,
                               copy=False)
    solde_fin = fields.Monetary(string="Solde final", readonly=True,
                                copy=False)
    jours_negatifs = fields.Integer(string="Jours negatifs (14 j)",
                                    readonly=True, copy=False)
    semaines_alerte = fields.Integer(string="Semaines sous le seuil",
                                     readonly=True, copy=False)
    plan_tension_date = fields.Date(string="Tension du plan", readonly=True,
                                    copy=False)
    plan_solde_fin = fields.Monetary(string="Solde final du plan",
                                     readonly=True, copy=False)
    ecart_solde_fin = fields.Monetary(string="Ecart de solde final",
                                      readonly=True, copy=False)
    resultat = fields.Html(string="Semaine par semaine", readonly=True,
                           sanitize=True, copy=False)
    # Chiffres du dernier calcul, tels qu'ils sont exportes : semaines et
    # hypotheses qui les ont produits.
    donnees = fields.Json(readonly=True, copy=False)
    a_recalculer = fields.Boolean(
        string="A recalculer", compute='_compute_a_recalculer',
        help="Les hypotheses ont change depuis le dernier calcul : le "
             "resultat affiche ne leur correspond plus.")

    @api.depends('donnees', 'ligne_ids.type', 'ligne_ids.rubrique_id',
                 'ligne_ids.date_debut', 'ligne_ids.date_fin',
                 'ligne_ids.pourcentage', 'ligne_ids.jours',
                 'ligne_ids.date', 'ligne_ids.sens', 'ligne_ids.montant')
    def _compute_a_recalculer(self):
        for scenario in self:
            scenario.a_recalculer = (scenario.donnees or {}).get(
                'empreinte') != scenario._empreinte()

    def _empreinte(self):
        """Hypotheses sous une forme comparable (sans les libelles)."""
        simulation = self._simulation()
        for ajout in simulation['ajouts']:
            ajout.pop('libelle')
        return json.dumps(simulation, sort_keys=True)

    def _texte_hypotheses(self):
        """Une phrase par hypothese, pour les exports."""
        self.ensure_one()
        textes = []
        for ligne in self.ligne_ids:
            rubrique = ligne.rubrique_id.name or _("Toutes les rubriques")
            periode = ""
            if ligne.type in ('ajustement', 'decalage'):
                if ligne.date_debut:
                    periode += _(" a partir du %s",
                                 ligne.date_debut.strftime('%d/%m/%Y'))
                if ligne.date_fin:
                    periode += _(" jusqu'au %s",
                                 ligne.date_fin.strftime('%d/%m/%Y'))
            if ligne.type == 'ajustement':
                textes.append(_(
                    "%(rubrique)s : %(pct)s %%%(periode)s", rubrique=rubrique,
                    pct='%+g' % ligne.pourcentage, periode=periode))
            elif ligne.type == 'decalage':
                textes.append(_(
                    "%(rubrique)s : decalage de %(jours)s jour(s)%(periode)s",
                    rubrique=rubrique, jours='%+d' % ligne.jours,
                    periode=periode))
            elif ligne.type == 'exclusion':
                textes.append(_("%s : retiree", rubrique))
            else:
                textes.append(_(
                    "%(sens)s supplementaire de %(montant)s le %(date)s"
                    "%(libelle)s",
                    sens=_("Encaissement") if ligne.sens == 'entree'
                    else _("Decaissement"),
                    montant=_fmt(abs(ligne.montant)),
                    date=ligne.date.strftime('%d/%m/%Y'),
                    libelle=" (%s)" % ligne.libelle if ligne.libelle
                    else ""))
        return textes

    def _simulation(self):
        self.ensure_one()
        simulation = {'ajustements': [], 'decalages': [], 'ajouts': [],
                      'exclure_rubriques': []}
        for ligne in self.ligne_ids:
            rubrique = ligne.rubrique_id.id or False
            du = fields.Date.to_string(ligne.date_debut) \
                if ligne.date_debut else False
            au = fields.Date.to_string(ligne.date_fin) \
                if ligne.date_fin else False
            if ligne.type == 'ajustement':
                simulation['ajustements'].append({
                    'rubrique_id': rubrique, 'du': du, 'au': au,
                    'pct': ligne.pourcentage})
            elif ligne.type == 'decalage':
                simulation['decalages'].append({
                    'rubrique_id': rubrique, 'du': du, 'au': au,
                    'jours': ligne.jours})
            elif ligne.type == 'ajout':
                simulation['ajouts'].append({
                    'date': fields.Date.to_string(ligne.date),
                    'montant': ligne.montant if ligne.sens == 'entree'
                    else -abs(ligne.montant),
                    'rubrique_id': rubrique,
                    'libelle': ligne.libelle or self.name})
            elif ligne.type == 'exclusion' and rubrique:
                simulation['exclure_rubriques'].append(rubrique)
        return simulation

    def action_calculer(self):
        if not a_le_role(self.env, GROUPE_RAF, self.company_id):
            raise UserError(_("Seuls le RAF et la direction calculent un "
                              "scenario."))
        Plan = self.env['tresorerie.plan']
        for scenario in self:
            plan = Plan._plan_courant(scenario.company_id, recalculer=False)
            if not plan.date_calcul:
                plan._calculer()
            # Reference recalculee au meme instant que le scenario : l'ecart
            # ne mesure que l'effet des hypotheses, pas les pieces passees
            # depuis le dernier calcul du plan.
            base = plan._simuler({})
            resume = plan._simuler(scenario._simulation())
            reference = {debut: solde for debut, solde, __ in base['semaines']}
            lignes = Markup("").join(
                Markup("<tr><td>%s</td><td class='text-end'>%s</td>"
                       "<td class='text-end'>%s</td>"
                       "<td class='text-end'>%s</td></tr>") % (
                    debut.strftime('%d/%m'), _fmt(reference.get(debut)),
                    _fmt(solde), _fmt(solde - reference.get(debut, 0.0)))
                for debut, solde, __ in resume['semaines'])
            tableau = Markup(
                "<table class='table table-sm o_tresorerie_scenario'>"
                "<thead><tr><th>%s</th><th class='text-end'>%s</th>"
                "<th class='text-end'>%s</th><th class='text-end'>%s</th>"
                "</tr></thead><tbody>%s</tbody></table>") % (
                _("Semaine du"), _("Plan"), _("Scenario"), _("Ecart"),
                lignes)
            scenario.sudo().write({
                'date_calcul': fields.Datetime.now(),
                'tension_date': resume['tension_date'],
                'point_bas': resume['point_bas'],
                'point_bas_au': resume['point_bas_au'],
                'solde_fin': resume['solde_fin'],
                'jours_negatifs': resume['jours_negatifs'],
                'semaines_alerte': resume['semaines_alerte'],
                'plan_tension_date': base['tension_date'],
                'plan_solde_fin': base['solde_fin'],
                'ecart_solde_fin': resume['solde_fin'] - base['solde_fin'],
                'resultat': tableau,
                'donnees': {
                    'empreinte': scenario._empreinte(),
                    'hypotheses': scenario._texte_hypotheses(),
                    'semaines': [
                        [fields.Date.to_string(debut),
                         reference.get(debut, 0.0), solde, seuil]
                        for debut, solde, seuil in resume['semaines']],
                },
            })
        return True

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------
    def _verifier_exportable(self):
        """Un export porte des chiffres qui correspondent aux hypotheses
        ecrites a cote."""
        self.ensure_one()
        self.check_access('read')
        if not self.date_calcul or self.a_recalculer:
            raise UserError(_(
                "« %s » : calculer d'abord le scenario, ses hypotheses ont "
                "change depuis le dernier calcul.", self.name))

    def _calcule_le(self):
        """Date et heure du calcul, a l'heure de l'utilisateur."""
        self.ensure_one()
        return fields.Datetime.context_timestamp(
            self, self.date_calcul).strftime('%d/%m/%Y %H:%M')

    def _semaines_export(self):
        self.ensure_one()
        return [{
            'debut': fields.Date.to_date(debut), 'plan': plan,
            'scenario': solde, 'ecart': solde - plan, 'seuil': seuil,
            'alerte': solde < seuil,
        } for debut, plan, solde, seuil in
            (self.donnees or {}).get('semaines', [])]

    def action_exporter_xlsx(self):
        self._verifier_exportable()
        return {
            'type': 'ir.actions.act_url',
            'url': '/plan_tresorerie/scenario/%s' % self.id,
            'target': 'self',
        }

    def action_imprimer(self):
        self._verifier_exportable()
        return self.env.ref('plan_tresorerie.action_report_tresorerie_'
                            'scenario').report_action(self)

    def _nom_export(self):
        self.ensure_one()
        nom = re.sub(r'[^A-Za-z0-9_-]+', '_', "%s_%s" % (
            self.company_id.name, self.name)).strip('_')
        return "Scenario_%s_%s.xlsx" % (
            nom, self.date_calcul.strftime('%Y-%m-%d'))

    def _export_xlsx(self):
        """Classeur d'une feuille : nom et date du scenario, hypotheses,
        synthese face au plan, puis semaine par semaine."""
        self._verifier_exportable()
        sortie = io.BytesIO()
        classeur = xlsxwriter.Workbook(sortie, {
            'in_memory': True, 'strings_to_formulas': False,
            'strings_to_urls': False})
        titre = classeur.add_format({'bold': True, 'font_size': 14})
        gras = classeur.add_format({'bold': True})
        entete = classeur.add_format({
            'bold': True, 'bg_color': '#1F3A5F', 'font_color': '#FFFFFF',
            'border': 1, 'text_wrap': True, 'valign': 'vcenter'})
        montant = classeur.add_format({'num_format': '#,##0;[Red]-#,##0'})
        alerte = classeur.add_format({
            'num_format': '#,##0;[Red]-#,##0', 'bg_color': '#FDE2E1'})
        date_fmt = classeur.add_format({'num_format': 'dd/mm/yyyy',
                                        'align': 'left'})
        feuille = classeur.add_worksheet(_("Scenario"))
        feuille.write(0, 0, _("Scenario de tresorerie : %s", self.name),
                      titre)
        infos = [(_("Societe"), self.company_id.name),
                 (_("Calcule le"), self._calcule_le()),
                 (_("Description"), self.description or '')]
        ligne = 2
        for libelle, valeur in infos:
            feuille.write(ligne, 0, libelle, gras)
            feuille.write(ligne, 1, valeur)
            ligne += 1
        ligne += 1
        feuille.write(ligne, 0, _("Hypotheses"), gras)
        for texte in self.donnees.get('hypotheses') or [_("Aucune")]:
            feuille.write(ligne, 1, texte)
            ligne += 1
        ligne += 1
        for col, nom in enumerate(["", _("Plan"), _("Scenario")]):
            feuille.write(ligne, col, nom, entete)
        for libelle, plan, scenario in (
                (_("Solde en fin d'horizon"), self.plan_solde_fin,
                 self.solde_fin),
                (_("Premiere tension"), self.plan_tension_date or _("Aucune"),
                 self.tension_date or _("Aucune")),
                (_("Point bas"), None, self.point_bas),
                (_("Point bas au"), None, self.point_bas_au),
                (_("Semaines sous le seuil"), None, self.semaines_alerte)):
            ligne += 1
            feuille.write(ligne, 0, libelle, gras)
            for col, valeur in ((1, plan), (2, scenario)):
                if valeur is None or valeur is False:
                    continue
                if hasattr(valeur, 'strftime'):
                    feuille.write_datetime(ligne, col, valeur, date_fmt)
                else:
                    feuille.write(ligne, col, valeur, montant)
        ligne += 2
        for col, nom in enumerate([
                _("Semaine du"), _("Solde du plan"), _("Solde du scenario"),
                _("Ecart"), _("Seuil d'alerte")]):
            feuille.write(ligne, col, nom, entete)
        for semaine in self._semaines_export():
            ligne += 1
            feuille.write_datetime(ligne, 0, semaine['debut'], date_fmt)
            feuille.write_number(ligne, 1, semaine['plan'], montant)
            feuille.write_number(ligne, 2, semaine['scenario'],
                                 alerte if semaine['alerte'] else montant)
            feuille.write_number(ligne, 3, semaine['ecart'], montant)
            feuille.write_number(ligne, 4, semaine['seuil'], montant)
        feuille.set_column(0, 0, 26)
        feuille.set_column(1, 4, 20)
        classeur.close()
        return sortie.getvalue()


class TresorerieScenarioLigne(models.Model):
    _name = 'tresorerie.scenario.ligne'
    _description = "Hypothese d'un scenario de tresorerie"
    _inherit = ['tresorerie.societe.mixin']
    _order = 'sequence, id'

    scenario_id = fields.Many2one('tresorerie.scenario', required=True,
                                  ondelete='cascade', index=True)
    company_id = fields.Many2one(related='scenario_id.company_id',
                                 store=True)
    currency_id = fields.Many2one(related='scenario_id.currency_id')
    sequence = fields.Integer(default=10)
    type = fields.Selection(TYPES_HYPOTHESE, string="Hypothese",
                            required=True, default='ajustement')
    rubrique_id = fields.Many2one(
        'tresorerie.rubrique', string="Rubrique",
        help="Vide : toutes les rubriques (variation et decalage).")
    date_debut = fields.Date(string="Du")
    date_fin = fields.Date(string="Au")
    pourcentage = fields.Float(string="Variation (%)",
                               help="-20 = montants reduits de 20 %.")
    jours = fields.Integer(string="Jours",
                           help="15 = flux prevus 15 jours plus tard.")
    date = fields.Date(string="Date")
    sens = fields.Selection([('entree', "Encaissement"),
                             ('sortie', "Decaissement")],
                            string="Sens", default='sortie')
    montant = fields.Monetary(string="Montant")
    libelle = fields.Char(string="Libelle")

    @api.constrains('type', 'rubrique_id', 'date', 'montant', 'pourcentage',
                    'jours', 'date_debut', 'date_fin')
    def _check_hypothese(self):
        for ligne in self:
            if ligne.date_debut and ligne.date_fin and \
                    ligne.date_fin < ligne.date_debut:
                raise ValidationError(_("Periode incoherente."))
            if ligne.type == 'ajout' and not (ligne.date and ligne.montant):
                raise ValidationError(_(
                    "Un flux supplementaire a une date et un montant."))
            if ligne.type == 'exclusion' and not ligne.rubrique_id:
                raise ValidationError(_("Indiquer la rubrique retiree."))
            if ligne.type == 'ajustement' and not ligne.pourcentage:
                raise ValidationError(_("Indiquer la variation en %."))
            if ligne.type == 'ajustement' and ligne.pourcentage < -100:
                raise ValidationError(_(
                    "Une variation ne descend pas sous -100 %."))
            if ligne.type == 'decalage' and not ligne.jours:
                raise ValidationError(_("Indiquer le decalage en jours."))
