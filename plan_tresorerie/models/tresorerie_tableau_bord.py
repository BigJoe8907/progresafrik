# -*- coding: utf-8 -*-
"""Donnees du tableau de bord de tresorerie (action client OWL).

Une seule lecture par affichage : le composant ne fait que mettre en forme
ce que renvoie ``get_tableau_bord``. Tout est lu avec les droits de
l'utilisateur ; seul le recalcul du plan courant passe en sudo, comme depuis
le formulaire du plan.
"""
from datetime import datetime, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .tresorerie_config import (
    GROUPE_DIRECTION, GROUPE_LECTURE, GROUPE_RAF, a_le_role)

NB_VERSIONS = 12
NB_DECAISSEMENTS = 10
NB_ANOMALIES = 8
NB_RUBRIQUES = 7
JOURS_A_VENIR = 14


def _iso(valeur):
    return fields.Date.to_string(valeur) if valeur else False


def _jj(valeur):
    return valeur.strftime('%d/%m/%Y') if valeur else False


class TresoreriePlanTableauBord(models.Model):
    _inherit = 'tresorerie.plan'

    @api.model
    def get_tableau_bord(self, plan_id=False):
        """Tout ce qu'affiche le tableau de bord, pour la societe courante.

        Sans ``plan_id`` : le plan courant. Un RAF le recalcule s'il date
        d'un autre jour (ou s'il n'existe pas encore) ; un lecteur voit le
        dernier calcul.
        """
        company = self.env.company
        if not a_le_role(self.env, GROUPE_LECTURE, company):
            raise AccessError(_("Le tableau de bord de tresorerie de "
                                "%(societe)s est reserve aux utilisateurs "
                                "du plan de cette societe.",
                                societe=company.name))
        raf = a_le_role(self.env, GROUPE_RAF, company)
        droits = {
            'raf': raf,
            'direction': a_le_role(self.env, GROUPE_DIRECTION, company),
        }
        nb_comptes = self.env['tresorerie.compte'].search_count(
            [('company_id', '=', company.id)])
        base = {
            'droits': droits,
            'societe': company.name,
            'currency_id': company.currency_id.id,
            'nb_comptes': nb_comptes,
            'versions': self._tdb_versions(company),
        }

        if plan_id:
            plan = self.search([('id', '=', plan_id),
                                ('company_id', '=', company.id)], limit=1)
        else:
            plan = self.search([('company_id', '=', company.id),
                                ('state', '=', 'courant')], limit=1)
            aujourdhui = self._tdb_aujourdhui(company)
            if raf and nb_comptes and (not plan or
                                       plan.date_ref != aujourdhui):
                # Un calcul qui echoue ne doit pas fermer la page d'accueil
                # a ceux qui doivent le corriger : on montre le dernier
                # calcul, avec le motif.
                try:
                    with self.env.cr.savepoint():
                        self._plan_courant(company)
                except UserError as erreur:
                    base['erreur_calcul'] = str(erreur)
                plan = self.search([('company_id', '=', company.id),
                                    ('state', '=', 'courant')], limit=1)
                base['versions'] = self._tdb_versions(company)
        base['groupe'] = self._tdb_groupe()
        if not plan:
            return dict(base, plan=False)
        return dict(base, **plan._tdb_donnees())

    @api.model
    def _tdb_groupe(self):
        """Une ligne par societe selectionnee (plan courant), quand
        l'utilisateur en a coche plusieurs. Les flux entre societes du groupe
        ne sont pas elimines."""
        societes = self.env.companies
        if len(societes) < 2:
            return []
        plans = self.search([('company_id', 'in', societes.ids),
                             ('state', '=', 'courant')])
        lignes = []
        for plan in plans.sorted(lambda p: p.company_id.sequence):
            semaines = plan.semaine_ids
            point_bas = min(semaines, key=lambda s: s.solde_final) \
                if semaines else False
            lignes.append({
                'plan_id': plan.id,
                'societe': plan.company_id.name,
                'courante': plan.company_id == self.env.company,
                'company_id': plan.company_id.id,
                'tresorerie': plan.tresorerie_actuelle,
                'solde_fin': plan.solde_fin,
                'point_bas': point_bas.solde_final if point_bas else 0.0,
                'tension_date': _jj(plan.tension_date),
                'date_calcul': _jj(plan.date_ref),
            })
        return lignes

    @api.model
    def _tdb_aujourdhui(self, company):
        """Le « jour » du moteur de calcul : fuseau de la societe."""
        forcee = self.env.context.get('tresorerie_aujourdhui')
        if forcee:
            return fields.Date.to_date(forcee)
        fuseau = pytz.timezone(company.partner_id.tz or 'Africa/Porto-Novo')
        return datetime.now(fuseau).date()

    @api.model
    def _tdb_versions(self, company):
        courant = self.search([('company_id', '=', company.id),
                               ('state', '=', 'courant')], limit=1)
        figees = self.search([('company_id', '=', company.id),
                              ('state', '=', 'fige')],
                             order='date_calcul desc, id desc',
                             limit=NB_VERSIONS)
        return [{'id': p.id, 'name': p.name, 'state': p.state}
                for p in courant | figees]

    def _tdb_donnees(self):
        self.ensure_one()
        plan = self
        date_calcul = plan.date_calcul and fields.Datetime.context_timestamp(
            plan, plan.date_calcul)
        semaines = plan.semaine_ids.sorted('date_debut')
        jours = plan.jour_ids.sorted('date_debut')
        comptes = plan.compte_ids.sorted(lambda c: (c.sequence, c.id))

        point_bas = min(semaines, key=lambda s: s.solde_final) \
            if semaines else False
        semaine_1 = semaines[:1]
        reste_semaine = plan._tdb_reste_semaine(semaine_1)

        retenus = comptes.filtered('inclure_total')
        return {
            'plan': {
                'id': plan.id,
                'name': plan.name,
                'state': plan.state,
                'date_ref': _iso(plan.date_ref),
                'date_debut': _jj(plan.date_debut),
                'date_fin': _jj(plan.date_fin),
                'date_calcul': date_calcul and date_calcul.strftime(
                    '%d/%m/%Y a %H:%M'),
                'calcule_par': plan.calcule_par_id.sudo().name or False,
                'seuil': plan.seuil_alerte,
                'seuil_confirme': plan.seuil_confirme,
                'tresorerie_actuelle': plan.tresorerie_actuelle,
                'plafond_total': plan.plafond_total,
                'capacite_actuelle': plan.capacite_actuelle,
                'solde_debut': plan.solde_debut,
                'solde_fin': plan.solde_fin,
                'tension_date': _jj(plan.tension_date),
                'tension_motif': plan.tension_motif or False,
            },
            'kpi': {
                'disponible': sum(retenus.mapped('disponible')),
                'en_transit': sum(retenus.mapped('en_transit')),
                'point_bas': {
                    'montant': point_bas.solde_final,
                    'libelle': point_bas.libelle,
                    'au': _jj(point_bas.date_fin),
                    'alerte': point_bas.alerte,
                } if point_bas else False,
                'semaine_1': dict(reste_semaine, libelle=semaine_1.libelle)
                if semaine_1 else False,
                'nb_semaines_alerte': len(semaines.filtered('alerte')),
            },
            'semaines': [{
                'id': s.id,
                'court': "S%s" % s.date_debut.isocalendar()[1],
                'du_court': s.date_debut.strftime('%d/%m'),
                'libelle': s.libelle,
                'du': _iso(s.date_debut),
                'au_jj': _jj(s.date_fin),
                'solde_initial': s.solde_initial,
                'encaissements': s.encaissements,
                'decaissements': s.decaissements,
                'p1': s.decaissements_p1,
                'p2': s.decaissements_p2,
                'p3': s.decaissements_p3,
                'solde_final': s.solde_final,
                'seuil': s.seuil,
                'marge': s.marge,
                'capacite': s.capacite,
                'alerte': s.alerte,
                'motif': s.alerte_motif or False,
            } for s in semaines],
            'jours': [{
                'libelle': j.libelle,
                'date': _iso(j.date_debut),
                'statut': j.statut_jour,
                'encaissements': j.encaissements,
                'decaissements': j.decaissements,
                'solde_final': j.solde_final,
                'alerte': j.alerte,
            } for j in jours],
            'comptes': plan._tdb_comptes(comptes),
            'decaissements': plan._tdb_decaissements(),
            'rubriques': {
                'sortie': plan._tdb_rubriques('sortie'),
                'entree': plan._tdb_rubriques('entree'),
            },
            'anomalies': plan._tdb_anomalies(),
            'saisies_a_valider': self.env['tresorerie.saisie'].search_count([
                ('company_id', '=', plan.company_id.id),
                ('state', '=', 'soumise'),
            ]),
            'nb_semaines': len(semaines),
            'mois': [plan._tdb_periode(m) for m in
                     plan.mois_ids.sorted('date_debut')],
            'banques': plan._tdb_banques(semaines),
            'note': plan._tdb_note(),
            'synthese': plan._tdb_synthese(),
            'reports': plan._tdb_reports(),
        }

    def _tdb_periode(self, periode):
        return {
            'id': periode.id,
            'court': periode.libelle.split(' ')[0][:3],
            'du_court': periode.date_debut.strftime('%Y'),
            'libelle': periode.libelle,
            'du': _iso(periode.date_debut),
            'au': _iso(periode.date_fin),
            'encaissements': periode.encaissements,
            'decaissements': periode.decaissements,
            'solde_final': periode.solde_final,
            'seuil': periode.seuil,
            'marge': periode.marge,
            'alerte': periode.alerte,
            'motif': periode.alerte_motif or False,
        }

    def _tdb_banques(self, semaines):
        """Le meme plan, vu des seuls comptes bancaires : depart = solde des
        banques retenues ; flux = ceux d'un compte bancaire et ceux sans
        compte designe (prevision de reglement, supposee passer par la
        banque). Approximation : une vente encaissee en especes ne compte
        qu'une fois versee en banque."""
        self.ensure_one()
        comptes = self.compte_ids.filtered(
            lambda c: c.inclure_total and c.type == 'banque')
        if not comptes or not semaines:
            return False
        banques = comptes.compte_id
        flux = self.flux_ids.filtered(
            lambda f: not f.compte_id or f.compte_id in banques)
        tresorerie = sum(comptes.mapped('disponible')) + \
            sum(comptes.mapped('en_transit'))
        depart = tresorerie - sum(flux.filtered('dans_solde').mapped(
            'montant'))
        minimum = sum(banques.mapped('solde_minimum'))
        par_jour = {}
        for f in flux:
            jour = par_jour.setdefault(f.date, [0.0, 0.0])
            jour[0 if f.montant > 0 else 1] += abs(f.montant)
        jours = sorted(par_jour)

        def serie(periodes, premier_jour):
            lignes, solde = [], depart
            for index, periode in enumerate(periodes):
                debut = premier_jour if index == 0 else periode.date_debut
                enc = dec = 0.0
                for jour in jours:
                    if (index == 0 or jour >= debut) and \
                            jour <= periode.date_fin:
                        enc += par_jour[jour][0]
                        dec += par_jour[jour][1]
                solde += enc - dec
                lignes.append({
                    'id': periode.id, 'du': _iso(periode.date_debut),
                    'au': _iso(periode.date_fin),
                    'encaissements': enc, 'decaissements': dec,
                    'solde_final': solde, 'seuil': minimum,
                    'marge': solde - minimum, 'alerte': solde < minimum,
                    'motif': _("Sous le minimum des comptes bancaires")
                    if solde < minimum else False,
                })
            return lignes

        lignes_semaines = serie(semaines, semaines[0].date_debut)
        mois = self.mois_ids.sorted('date_debut')
        point_bas = min(lignes_semaines, key=lambda l: l['solde_final'])
        tension = next((l for l in lignes_semaines if l['alerte']), False)
        return {
            'tresorerie': tresorerie,
            'nb_comptes': len(comptes),
            'minimum': minimum,
            'semaines': lignes_semaines,
            'mois': serie(mois, mois[0].date_debut) if mois else [],
            'solde_fin': lignes_semaines[-1]['solde_final'],
            'point_bas': point_bas['solde_final'],
            'point_bas_au': _jj(fields.Date.to_date(point_bas['au'])),
            'tension_au': _jj(fields.Date.to_date(tension['au']))
            if tension else False,
        }

    def _tdb_note(self):
        self.ensure_one()
        return {
            'texte': self.note_semaine or '',
            'par': self.note_par_id.sudo().name or False,
            'peut_modifier': self.state == 'courant' and
            a_le_role(self.env, GROUPE_RAF, self.company_id),
        }

    def _tdb_synthese(self):
        self.ensure_one()
        le = self.synthese_le and fields.Datetime.context_timestamp(
            self, self.synthese_le)
        motif = self.env['tresorerie.ia']._disponible(self.company_id)[1]
        return {
            'html': self.synthese or False,
            'le': le and le.strftime('%d/%m/%Y a %H:%M'),
            'source': self.synthese_source or False,
            'peut_rediger': self.state == 'courant' and
            a_le_role(self.env, GROUPE_RAF, self.company_id),
            'ia_active': not motif,
        }

    def _tdb_reports(self):
        """Reports proposes au-dela de l'echeance, en attente de la
        direction."""
        self.ensure_one()
        if self.state != 'courant':
            return {'nombre': 0, 'montant': 0.0}
        # Compteurs seulement : lus en sudo (les pieces sont des factures
        # et commandes qu'un lecteur du plan ne voit pas forcement).
        plan = self.sudo()
        flux = plan.flux_ids.filtered(
            lambda f: f.sens == 'sortie' and f.etat != 'realise'
            and f.statut_report == 'propose')
        return {
            'nombre': len(plan._reports_a_valider()),
            'montant': sum(flux.mapped('decaissement')),
        }

    def _tdb_reste_semaine(self, semaine):
        """Ce qui reste a payer d'ici dimanche : les sorties de la semaine 1
        datees du jour du calcul ou apres, hors mouvements deja passes."""
        self.ensure_one()
        if not semaine:
            return {'total': 0.0, 'p1': 0.0, 'du': False, 'au': False}
        debut = self.date_ref or semaine.date_debut
        domaine = [('plan_id', '=', self.id), ('sens', '=', 'sortie'),
                   ('etat', '!=', 'realise'), ('date', '>=', debut),
                   ('date', '<=', semaine.date_fin)]
        groupes = self.env['tresorerie.flux']._read_group(
            domaine, groupby=['priorite'], aggregates=['decaissement:sum'])
        par_priorite = {priorite: montant or 0.0
                        for priorite, montant in groupes}
        return {
            'total': sum(par_priorite.values()),
            'p1': par_priorite.get('p1', 0.0),
            'du': _iso(debut),
            'au': _iso(semaine.date_fin),
        }

    def _tdb_comptes(self, comptes):
        types = dict(self.env['tresorerie.plan.compte']._fields[
            'type']._description_selection(self.env))
        fiabilites = dict(self.env['tresorerie.plan.compte']._fields[
            'fiabilite']._description_selection(self.env))
        return [{
            'id': c.id,
            'compte_id': c.compte_id.id,
            'name': c.name,
            'type': c.type,
            'type_libelle': types.get(c.type, ''),
            'disponible': c.disponible,
            'en_transit': c.en_transit,
            'plafond': c.plafond,
            'capacite': c.capacite,
            'fiabilite': c.fiabilite,
            'fiabilite_libelle': fiabilites.get(c.fiabilite, ''),
            'fiabilite_motif': c.fiabilite_motif or False,
            'dernier_releve': _jj(c.dernier_releve_date),
            'nb_non_rapprochees': c.nb_non_rapprochees,
            'inclure_total': c.inclure_total,
        } for c in comptes]

    def _tdb_decaissements(self):
        """Prochains decaissements non encore passes : 14 jours a partir de
        la date du calcul, arrieres compris (ils sont ramenes a ce jour)."""
        self.ensure_one()
        debut = self.date_ref or self._tdb_aujourdhui(self.company_id)
        fin = debut + timedelta(days=JOURS_A_VENIR - 1)
        domaine = [('plan_id', '=', self.id), ('sens', '=', 'sortie'),
                   ('etat', '!=', 'realise'), ('date', '>=', debut),
                   ('date', '<=', fin)]
        Flux = self.env['tresorerie.flux']
        total = Flux._read_group(domaine, aggregates=['decaissement:sum',
                                                      '__count'])
        somme, nombre = total[0] if total else (0.0, 0)
        priorites = dict(Flux._fields['priorite']._description_selection(
            self.env))
        etats = dict(Flux._fields['etat']._description_selection(self.env))
        lignes = Flux.search(domaine, order='date, decaissement desc, id',
                             limit=NB_DECAISSEMENTS)
        # Noms lus en sudo, comme le fait un champ many2one en liste : la
        # ligne a deja passe le controle d'acces, pas forcement la rubrique
        # ou le tiers (autre societe).
        noms = lignes.sudo()
        return {
            'du': _iso(debut),
            'au': _iso(fin),
            'total': somme or 0.0,
            'nombre': nombre,
            'lignes': [{
                'id': f.id,
                'date': _jj(f.date),
                'tiers': f.partner_id.display_name or False,
                'libelle': f.libelle or f.rubrique_id.display_name,
                'rubrique': f.rubrique_id.display_name,
                'priorite': f.priorite or False,
                'priorite_libelle': priorites.get(f.priorite, ''),
                'etat': f.etat,
                'etat_libelle': etats.get(f.etat, ''),
                'montant': f.decaissement,
                'en_retard': f.en_retard,
                'source': bool(f.source_ref),
            } for f in noms],
        }

    def _tdb_rubriques(self, sens):
        """Montants des 13 semaines par rubrique, les plus gros d'abord ; au
        dela de NB_RUBRIQUES, le reste est regroupe."""
        self.ensure_one()
        mesure = 'decaissement' if sens == 'sortie' else 'encaissement'
        groupes = self.env['tresorerie.flux']._read_group(
            [('plan_id', '=', self.id), ('sens', '=', sens)],
            groupby=['rubrique_id'], aggregates=['%s:sum' % mesure])
        lignes = sorted(
            ({'rubrique_id': rubrique.id,
              'name': rubrique.sudo().display_name,
              'montant': montant or 0.0} for rubrique, montant in groupes),
            key=lambda l: -l['montant'])
        lignes = [l for l in lignes if l['montant']]
        if len(lignes) > NB_RUBRIQUES:
            reste = lignes[NB_RUBRIQUES - 1:]
            lignes = lignes[:NB_RUBRIQUES - 1] + [{
                'rubrique_id': False,
                'ids': [l['rubrique_id'] for l in reste],
                'name': _("Autres (%s)", len(reste)),
                'montant': sum(l['montant'] for l in reste),
            }]
        return lignes

    def _tdb_anomalies(self):
        self.ensure_one()
        anomalies = self.anomalie_ids
        categories = dict(self.env['tresorerie.anomalie']._fields[
            'categorie']._description_selection(self.env))
        a_traiter = anomalies.filtered(
            lambda a: a.gravite in ('bloquant', 'attention'))
        return {
            'bloquant': len(anomalies.filtered(
                lambda a: a.gravite == 'bloquant')),
            'attention': len(anomalies.filtered(
                lambda a: a.gravite == 'attention')),
            'info': len(anomalies.filtered(lambda a: a.gravite == 'info')),
            'lignes': [{
                'id': a.id,
                'gravite': a.gravite,
                'categorie': categories.get(a.categorie, ''),
                'message': a.message,
                'montant': a.montant,
                'source': bool(a.source_ref),
            } for a in a_traiter[:NB_ANOMALIES]],
        }
