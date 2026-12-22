# -*- coding: utf-8 -*-
"""Alertes et synthese du plan de tresorerie.

* Apres chaque calcul du plan courant : si une tension apparait ou se
  rapproche, si une facture inhabituelle apparait, ou si un paiement est
  passe sans avoir ete prevu (ou depasse la prevision), un message est poste
  sur le plan pour les destinataires (boite de reception ou courriel selon
  leur preference Odoo) et une activite leur est confiee.
* Chaque matin : recalcul du plan et rappel des reports a valider.
* Chaque lundi, apres la version figee : synthese de la semaine envoyee a la
  direction, et analyse des ecarts de la semaine ecoulee.
"""
import logging
import zlib

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .tresorerie_config import (
    GROUPE_LECTURE, GROUPE_RAF, a_le_role, valideurs)

_logger = logging.getLogger(__name__)


def _fmt(montant):
    return "{:,.0f}".format(montant or 0.0).replace(",", " ")


def _jj(jour):
    return jour.strftime('%d/%m/%Y') if jour else '-'


def _liste(elements):
    return Markup("<ul>%s</ul>") % Markup("").join(
        Markup("<li>%s</li>") % e for e in elements)


class TresoreriePlanAlertes(models.Model):
    _name = 'tresorerie.plan'
    _inherit = ['tresorerie.plan', 'mail.thread', 'mail.activity.mixin']

    alerte_tension_du = fields.Date(
        string="Tension deja signalee", readonly=True, copy=False,
        help="Date de tension du dernier signalement : on ne previent a "
             "nouveau que si la tension se rapproche.")
    alertes_inhabituels = fields.Text(readonly=True, copy=False)
    synthese = fields.Html(string="Synthese de la semaine", readonly=True,
                           sanitize=True)
    synthese_le = fields.Datetime(string="Synthese du", readonly=True)
    synthese_source = fields.Selection(
        [('regles', "Calculee"), ('ia', "Redigee par l'assistant IA")],
        string="Synthese", readonly=True)

    # ------------------------------------------------------------------
    # Destinataires
    # ------------------------------------------------------------------
    def _destinataires_alertes(self):
        self.ensure_one()
        config = self.env['tresorerie.config']._pour_societe(self.company_id)
        if config.alertes_user_ids:
            # Sans acces a la tresorerie de cette societe, ni message ni
            # activite : Odoo refuserait l'activite et bloquerait le calcul.
            users = config.alertes_user_ids.filtered(
                lambda u: a_le_role(self.env, GROUPE_LECTURE,
                                    self.company_id, u))
        else:
            users = self.env.ref(GROUPE_RAF).sudo().all_user_ids.filtered(
                lambda u: self.company_id in u.company_ids and u.active
                and not u.share
                and a_le_role(self.env, GROUPE_RAF, self.company_id, u))
        return users

    def _confier(self, users, resume, note):
        """Une activite par destinataire, sauf s'il en a deja une ouverte
        avec le meme objet sur ce plan."""
        self.ensure_one()
        type_todo = self.env.ref('mail.mail_activity_data_todo')
        ouvertes = self.activity_ids.filtered(
            lambda a: a.summary == resume and a.activity_type_id == type_todo)
        for user in users - ouvertes.user_id:
            self.activity_schedule('mail.mail_activity_data_todo',
                                   user_id=user.id, summary=resume, note=note)

    def _poster(self, users, sujet, corps):
        """Message aux seuls destinataires. En note interne : un commentaire
        partirait aussi a tous les abonnes du plan, dont ceux qui n'ont plus
        de role dans la societe."""
        self.ensure_one()
        self.message_post(
            body=corps, subject=sujet, partner_ids=users.partner_id.ids,
            message_type='comment', subtype_xmlid='mail.mt_note')

    # ------------------------------------------------------------------
    # Apres calcul
    # ------------------------------------------------------------------
    def _etat_alertes(self):
        self.ensure_one()
        return {'tension': self.tension_date}

    def _apres_calcul(self, avant):
        """Previent si la situation se degrade (appele apres chaque calcul
        du plan courant, jamais pendant une simulation)."""
        self.ensure_one()
        if self.state != 'courant' or self.env.context.get(
                'tresorerie_sans_alerte'):
            return
        config = self.env['tresorerie.config']._pour_societe(self.company_id)
        vals = {}
        motifs = []
        if not self.tension_date:
            if self.alerte_tension_du:
                vals['alerte_tension_du'] = False
        elif not self.alerte_tension_du or \
                self.tension_date < self.alerte_tension_du:
            vals['alerte_tension_du'] = self.tension_date
            motifs.append(_(
                "Tension de tresorerie le %(date)s%(avant)s : %(motif)s",
                date=_jj(self.tension_date),
                avant=_(" (prevue jusqu'ici le %s)", _jj(avant['tension']))
                if avant.get('tension') and
                avant['tension'] != self.tension_date else "",
                motif=self.tension_motif or ''))
        deja = set((self.alertes_inhabituels or '').split())
        inhabituels = self.anomalie_ids.filtered(
            lambda a: a.categorie in ('inhabituel', 'imprevu'))
        cles = {a._cle_alerte() for a in inhabituels}
        nouveaux = inhabituels.filtered(lambda a: a._cle_alerte() not in deja)
        if cles != deja:
            vals['alertes_inhabituels'] = ' '.join(sorted(cles)) or False
        motifs += nouveaux.mapped('message')
        if vals:
            self.write(vals)
        if not motifs or not config.alertes_actives:
            return
        users = self._destinataires_alertes()
        if not users:
            return
        corps = Markup("<p>%s</p>%s<p>%s</p>") % (
            _("Plan de tresorerie de %s :", self.company_id.name),
            _liste(motifs),
            _("Ouvrir le tableau de bord ou l'arbitrage des paiements pour "
              "decider des mesures."))
        self._poster(users, _("Tresorerie %s : alerte", self.company_id.name),
                     corps)
        if vals.get('alerte_tension_du'):
            self._confier(users, _("Tension de tresorerie a traiter"), corps)
        paiements = nouveaux.filtered(lambda a: a.categorie == 'imprevu')
        if paiements:
            self._confier(users, _("Paiement imprevu a expliquer"),
                          _liste(paiements.mapped('message')))

    # ------------------------------------------------------------------
    # Reports en attente de validation
    # ------------------------------------------------------------------
    def _reports_a_valider(self):
        """Pieces dont le report au-dela de l'echeance attend la direction."""
        self.ensure_one()
        proposes = self.flux_ids.filtered(
            lambda f: f.sens == 'sortie' and f.etat != 'realise'
            and f.statut_report == 'propose')
        return proposes._pieces_reportables()

    # ------------------------------------------------------------------
    # Synthese
    # ------------------------------------------------------------------
    def _faits_synthese(self):
        """Faits chiffres de la synthese, communs au texte calcule et a la
        redaction par l'assistant IA."""
        self.ensure_one()
        semaines = self.semaine_ids.sorted('date_debut')
        point_bas = min(semaines, key=lambda s: s.solde_final) \
            if semaines else False
        semaine_1 = semaines[:1]
        anomalies = self.anomalie_ids
        reports = self._reports_a_valider()
        return {
            'societe': self.company_id.name,
            'date_calcul': self.date_ref,
            'horizon': self.nb_semaines,
            'tresorerie': self.tresorerie_actuelle,
            'capacite': self.capacite_actuelle,
            'seuil': self.seuil_alerte,
            'tension_date': self.tension_date,
            'tension_motif': self.tension_motif,
            'point_bas': point_bas.solde_final if point_bas else 0.0,
            'point_bas_semaine': point_bas.libelle if point_bas else '',
            'solde_fin': self.solde_fin,
            'semaine_1': {
                'encaissements': semaine_1.encaissements,
                'decaissements': semaine_1.decaissements,
                'p1': semaine_1.decaissements_p1,
                'p2': semaine_1.decaissements_p2,
                'p3': semaine_1.decaissements_p3,
                'solde_final': semaine_1.solde_final,
            } if semaine_1 else {},
            'semaines': [{
                'semaine': s.libelle, 'encaissements': s.encaissements,
                'decaissements': s.decaissements,
                'solde_final': s.solde_final, 'seuil': s.seuil,
                'alerte': s.alerte} for s in semaines],
            'bloquants': anomalies.filtered(
                lambda a: a.gravite == 'bloquant').mapped('message')[:5],
            'nb_bloquants': len(anomalies.filtered(
                lambda a: a.gravite == 'bloquant')),
            'attention': anomalies.filtered(
                lambda a: a.gravite == 'attention').mapped('message')[:8],
            'nb_attention': len(anomalies.filtered(
                lambda a: a.gravite == 'attention')),
            'reports_a_valider': len(reports),
            'reports_montant': sum(
                -f.montant for f in self.flux_ids
                if f.statut_report == 'propose'),
            'note_semaine': self.note_semaine or '',
        }

    def _synthese_calculee(self, faits):
        """Synthese sans IA, toujours disponible."""
        points = [
            _("Tresorerie de l'instant : %(t)s ; capacite avec lignes de "
              "credit : %(c)s.", t=_fmt(faits['tresorerie']),
              c=_fmt(faits['capacite'])),
        ]
        if faits['tension_date']:
            points.append(_("Premiere tension le %(date)s. %(motif)s",
                            date=_jj(faits['tension_date']),
                            motif=faits['tension_motif'] or ''))
        else:
            points.append(_("Aucune tension sur les %s semaines du plan.",
                            faits['horizon']))
        if faits['point_bas_semaine']:
            points.append(_("Point bas : %(montant)s (%(semaine)s). Solde en "
                            "fin d'horizon : %(fin)s.",
                            montant=_fmt(faits['point_bas']),
                            semaine=faits['point_bas_semaine'],
                            fin=_fmt(faits['solde_fin'])))
        s1 = faits['semaine_1']
        if s1:
            points.append(_(
                "Cette semaine : %(enc)s d'encaissements, %(dec)s de "
                "decaissements (P1 %(p1)s, P2 %(p2)s, P3 %(p3)s).",
                enc=_fmt(s1['encaissements']), dec=_fmt(s1['decaissements']),
                p1=_fmt(s1['p1']), p2=_fmt(s1['p2']), p3=_fmt(s1['p3'])))
        if faits['nb_bloquants'] or faits['nb_attention']:
            points.append(_("%(b)s alerte(s) bloquante(s), %(a)s a "
                            "surveiller.", b=faits['nb_bloquants'],
                            a=faits['nb_attention']))
        if faits['reports_a_valider']:
            points.append(_("%(nb)s report(s) de paiement attendent la "
                            "validation de la direction (%(montant)s).",
                            nb=faits['reports_a_valider'],
                            montant=_fmt(faits['reports_montant'])))
        corps = _liste([escape(p) for p in points])
        if faits['note_semaine']:
            corps += Markup("<p><strong>%s</strong> %s</p>") % (
                _("Note du RAF :"), faits['note_semaine'])
        return corps

    def _rediger_synthese(self, ia=True):
        """Redige la synthese (assistant IA si active et autorise, sinon
        calcul) et l'enregistre sur le plan."""
        self.ensure_one()
        faits = self._faits_synthese()
        corps, source = False, 'regles'
        if ia:
            corps = self._synthese_ia(faits)
            source = 'ia' if corps else 'regles'
        if not corps:
            corps = self._synthese_calculee(faits)
        self.sudo().write({
            'synthese': corps, 'synthese_le': fields.Datetime.now(),
            'synthese_source': source})
        return corps

    def _synthese_ia(self, faits):
        """Surcharge par l'assistant IA (tresorerie_ia.py)."""
        return False

    def action_rediger_synthese(self):
        self.ensure_one()
        if not a_le_role(self.env, GROUPE_RAF, self.company_id):
            raise UserError(_("Seuls le RAF et la direction redigent la "
                              "synthese."))
        if self.state != 'courant':
            raise UserError(_("Une version figee ne se modifie pas."))
        self._rediger_synthese()
        return True

    def action_envoyer_synthese(self):
        """Envoie la synthese a la direction (bouton du RAF)."""
        self.ensure_one()
        if not a_le_role(self.env, GROUPE_RAF, self.company_id):
            raise UserError(_("Seuls le RAF et la direction envoient la "
                              "synthese."))
        if self.state != 'courant':
            raise UserError(_("Une version figee ne s'envoie pas : ouvrir "
                              "le plan courant."))
        if not self.synthese:
            self._rediger_synthese()
        self.sudo()._diffuser_synthese()
        return True

    def _diffuser_synthese(self):
        self.ensure_one()
        users = self._destinataires_alertes() | valideurs(
            self.env, self.company_id)
        if not users:
            return
        corps = Markup("<p>%s</p>%s") % (
            _("Synthese de tresorerie de %(societe)s au %(date)s :",
              societe=self.company_id.name, date=_jj(self.date_ref)),
            self.synthese)
        self._poster(users, _("Tresorerie %(societe)s : synthese de la "
                              "semaine", societe=self.company_id.name), corps)

    # ------------------------------------------------------------------
    # Taches planifiees
    # ------------------------------------------------------------------
    @api.model
    def _cron_alertes_quotidiennes(self):
        """Chaque matin : recalcul (qui alerte si besoin) et rappel des
        reports a valider."""
        for company in self.env['res.company'].search([]):
            if not self.env['tresorerie.compte'].sudo().search_count(
                    [('company_id', '=', company.id)]):
                continue
            try:
                with self.env.cr.savepoint():
                    self._alertes_du_jour(company)
            except Exception:
                _logger.exception("Plan de tresorerie : alertes du jour en "
                                  "echec pour %s", company.name)
                continue
            self._etape_cron_terminee()

    @api.model
    def _alertes_du_jour(self, company):
        plan = self.with_company(company)._plan_courant(company)
        config = self.env['tresorerie.config']._pour_societe(company)
        pieces = plan._reports_a_valider()
        if pieces and config.alertes_actives:
            plan._confier(valideurs(self.env, company),
                          _("Reports de paiement a valider"),
                          Markup("<p>%s</p>") % _(
                              "%s report(s) de paiement au-dela de "
                              "l'echeance attendent votre decision "
                              "(menu Arbitrage des paiements).",
                              len(pieces)))

    def _apres_gel_lundi(self, fige):
        """Appele par la tache du lundi apres la version figee."""
        self.ensure_one()
        config = self.env['tresorerie.config']._pour_societe(self.company_id)
        if config.synthese_lundi:
            self._rediger_synthese()
            fige.with_context(tresorerie_creation_fige=True).write({
                'synthese': self.synthese, 'synthese_le': self.synthese_le,
                'synthese_source': self.synthese_source})
            if config.alertes_actives:
                self._diffuser_synthese()
        Ecart = self.env['tresorerie.ecart']
        Ecart._analyser_semaine_ecoulee(self.company_id, self.date_debut)
        Ecart._analyser_mois_ecoule(self.company_id, self.date_debut)


class TresorerieAnomalieAlerte(models.Model):
    _inherit = 'tresorerie.anomalie'

    def _cle_alerte(self):
        self.ensure_one()
        source = self.source_ref
        return '%s,%s' % (source._name, source.id) if source else \
            'm%s' % zlib.crc32((self.message or '').encode())
