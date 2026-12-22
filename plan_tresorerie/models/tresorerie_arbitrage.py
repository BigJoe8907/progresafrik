# -*- coding: utf-8 -*-
"""Arbitrage des paiements : proposer des reports, en mesurer l'effet avant
de les enregistrer, et laisser l'assistant chercher les reports qui levent
une tension (P3 d'abord, puis P2 ; jamais P1)."""
from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .tresorerie_config import GROUPE_RAF, a_le_role, est_valideur
from .tresorerie_rubrique import PRIORITES


def _fmt(montant):
    return "{:,.0f}".format(montant or 0.0).replace(",", " ")


def _jj(jour):
    return jour.strftime('%d/%m/%Y') if jour else '-'


class TresorerieReportWizard(models.TransientModel):
    _name = 'tresorerie.report.wizard'
    _description = "Proposer des reports de paiement"

    plan_id = fields.Many2one('tresorerie.plan', string="Plan",
                              required=True)
    currency_id = fields.Many2one(related='plan_id.currency_id')
    origine = fields.Selection([('manuel', "Selection"),
                                ('assistant', "Assistant")],
                               default='manuel', required=True)
    ligne_ids = fields.One2many('tresorerie.report.wizard.ligne',
                                'wizard_id', string="Paiements")
    mode = fields.Selection([('jours', "Decaler de"),
                             ('date', "Reporter au")],
                            string="Nouvelle date", default='jours',
                            required=True)
    nb_jours = fields.Integer(string="Nombre de jours", default=7)
    nouvelle_date = fields.Date(string="Date")
    motif = fields.Char(string="Motif",
                        help="Repris dans l'historique de chaque piece.")
    valider = fields.Boolean(
        string="Valider aussitot",
        help="Reserve a la direction (ou a son delegue) : le report est "
             "pris en compte sans attendre.")
    peut_valider = fields.Boolean(compute='_compute_peut_valider')
    ignores = fields.Text(string="Lignes ignorees", readonly=True)
    explication = fields.Text(string="Explication", readonly=True)

    simule = fields.Boolean(readonly=True)
    avant_tension = fields.Date(string="Tension avant", readonly=True)
    apres_tension = fields.Date(string="Tension apres", readonly=True)
    avant_point_bas = fields.Monetary(string="Point bas avant",
                                      readonly=True)
    apres_point_bas = fields.Monetary(string="Point bas apres",
                                      readonly=True)
    avant_jours_negatifs = fields.Integer(string="Jours negatifs avant",
                                          readonly=True)
    apres_jours_negatifs = fields.Integer(string="Jours negatifs apres",
                                          readonly=True)
    avant_solde_fin = fields.Monetary(string="Solde final avant",
                                      readonly=True)
    apres_solde_fin = fields.Monetary(string="Solde final apres",
                                      readonly=True)

    def _compute_peut_valider(self):
        for wizard in self:
            wizard.peut_valider = est_valideur(
                self.env, company=wizard.plan_id.company_id)

    # ------------------------------------------------------------------
    # Ouverture
    # ------------------------------------------------------------------
    @api.model
    def default_get(self, champs):
        valeurs = super().default_get(champs)
        flux_ids = self.env.context.get('tresorerie_flux_ids')
        if not flux_ids or valeurs.get('ligne_ids'):
            return valeurs
        flux = self.env['tresorerie.flux'].browse(flux_ids).exists()
        plans = flux.plan_id
        if len(plans) != 1 or plans.state != 'courant':
            raise UserError(_("Selectionnez des paiements du plan courant."))
        valeurs['plan_id'] = plans.id
        lignes, ignores = self._lignes_depuis_flux(flux)
        if not lignes:
            raise UserError(_(
                "Aucun paiement reportable dans la selection : seules les "
                "factures et les commandes fournisseurs se reportent "
                "depuis le plan."))
        nb_jours = valeurs.get('nb_jours', 7)
        for ligne in lignes:
            ligne['nouvelle_date'] = ligne['date_actuelle'] + timedelta(
                days=nb_jours)
        valeurs['ligne_ids'] = [(0, 0, l) for l in lignes]
        if ignores:
            valeurs['ignores'] = "\n".join(ignores)
        return valeurs

    @api.model
    def _lignes_depuis_flux(self, flux):
        """Une ligne par piece reportable (une facture peut avoir plusieurs
        echeances, donc plusieurs flux)."""
        par_piece = {}
        ignores = []
        sorties = flux.filtered(lambda f: f.sens == 'sortie')
        sources = sorties._sources_reportables()
        for f in sorties:
            source = sources[f.id]
            if not source:
                ignores.append("%s - %s" % (f.libelle or '', _fmt(
                    f.decaissement)))
                continue
            cle = '%s,%s' % (source._name, source.id)
            ligne = par_piece.setdefault(cle, {
                'source_ref': cle,
                'libelle': f.libelle,
                'partner_id': f.partner_id.id,
                'priorite': f.priorite,
                'montant': 0.0,
                'date_actuelle': f.date,
                'date_echeance': f.date_echeance or f.date,
            })
            ligne['montant'] += f.decaissement
            ligne['date_actuelle'] = min(ligne['date_actuelle'], f.date)
            if f.date_echeance:
                ligne['date_echeance'] = min(ligne['date_echeance'],
                                             f.date_echeance)
        return list(par_piece.values()), ignores

    # ------------------------------------------------------------------
    # Edition
    # ------------------------------------------------------------------
    @api.onchange('mode', 'nb_jours', 'nouvelle_date')
    def _onchange_mode(self):
        for ligne in self.ligne_ids:
            if self.mode == 'jours':
                ligne.nouvelle_date = ligne.date_actuelle + timedelta(
                    days=self.nb_jours or 0)
            elif self.nouvelle_date:
                ligne.nouvelle_date = self.nouvelle_date
        self.simule = False

    def _dates_simulees(self):
        self.ensure_one()
        return {l.source_ref: fields.Date.to_string(l.nouvelle_date)
                for l in self.ligne_ids if l.retenue and l.nouvelle_date}

    def _rouvrir(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
            'name': _("Proposer un report"),
        }

    def action_simuler(self):
        self.ensure_one()
        plan = self.plan_id
        # Avant et apres calcules au meme instant : seul l'effet des
        # reports est compare.
        avant = plan._simuler({})
        apres = plan._simuler({'dates': self._dates_simulees()})
        self.write({
            'simule': True,
            'avant_tension': avant['tension_date'],
            'apres_tension': apres['tension_date'],
            'avant_point_bas': avant['point_bas'],
            'apres_point_bas': apres['point_bas'],
            'avant_jours_negatifs': avant['jours_negatifs'],
            'apres_jours_negatifs': apres['jours_negatifs'],
            'avant_solde_fin': avant['solde_fin'],
            'apres_solde_fin': apres['solde_fin'],
        })
        return self._rouvrir()

    def action_appliquer(self):
        self.ensure_one()
        if not a_le_role(self.env, GROUPE_RAF, self.plan_id.company_id):
            raise UserError(_("Seuls le RAF et la direction proposent un "
                              "report."))
        if self.valider and not self.peut_valider:
            raise UserError(_("Seule la direction (ou son delegue) valide un "
                              "report."))
        lignes = self.ligne_ids.filtered(
            lambda l: l.retenue and l.nouvelle_date)
        if not lignes:
            raise UserError(_("Aucune ligne retenue."))
        for ligne in lignes:
            piece = ligne._piece()
            if not piece:
                continue
            valeurs = {'tresorerie_date_proposee': ligne.nouvelle_date}
            if self.valider:
                valeurs['tresorerie_report_valide'] = True
            piece.write(valeurs)
            piece.message_post(body=_(
                "Plan de tresorerie : reglement propose le %(date)s%(valide)s"
                "%(motif)s.", date=_jj(ligne.nouvelle_date),
                valide=_(" (report valide)") if self.valider else "",
                motif=(" - %s" % self.motif) if self.motif else ""))
        self.plan_id.sudo()._calculer()
        message = _("%s date(s) de reglement proposee(s).", len(lignes))
        if not self.valider and any(
                l.nouvelle_date > (l.date_echeance or l.date_actuelle)
                for l in lignes):
            message += " " + _("Les reports au-dela de l'echeance attendent "
                               "la validation de la direction.")
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': message,
                'next': {'type': 'ir.actions.client', 'tag': 'reload'},
            },
        }

    # ------------------------------------------------------------------
    # Assistant
    # ------------------------------------------------------------------
    @api.model
    def action_assistant(self, plan=None):
        """Cherche les reports (P3 puis P2, jamais P1) qui levent la tension
        du plan courant et les presente pour relecture."""
        if not a_le_role(self.env, GROUPE_RAF,
                         plan.company_id if plan else None):
            raise UserError(_("Seuls le RAF et la direction utilisent "
                              "l'assistant d'arbitrage."))
        plan = plan or self.env['tresorerie.plan']._plan_courant(
            self.env.company, recalculer=False)
        proposition = plan._proposer_reports()
        if not proposition['lignes']:
            raise UserError(proposition['explication'])
        wizard = self.create({
            'plan_id': plan.id,
            'origine': 'assistant',
            'ligne_ids': [(0, 0, l) for l in proposition['lignes']],
            'explication': proposition['explication'],
        })
        wizard.action_simuler()
        return wizard._rouvrir()


class TresorerieReportWizardLigne(models.TransientModel):
    _name = 'tresorerie.report.wizard.ligne'
    _description = "Paiement a reporter"
    _order = 'date_actuelle, id'

    wizard_id = fields.Many2one('tresorerie.report.wizard', required=True,
                                ondelete='cascade')
    currency_id = fields.Many2one(related='wizard_id.currency_id')
    retenue = fields.Boolean(string="Retenue", default=True)
    source_ref = fields.Char(string="Piece (reference)", required=True)
    libelle = fields.Char(string="Paiement", readonly=True)
    partner_id = fields.Many2one('res.partner', string="Tiers",
                                 readonly=True)
    priorite = fields.Selection(PRIORITES, string="Priorite", readonly=True)
    montant = fields.Monetary(string="Montant", readonly=True)
    date_echeance = fields.Date(string="Echeance", readonly=True)
    date_actuelle = fields.Date(string="Prevu le", readonly=True)
    nouvelle_date = fields.Date(string="Nouvelle date")
    au_dela_echeance = fields.Boolean(compute='_compute_au_dela')

    @api.depends('nouvelle_date', 'date_echeance')
    def _compute_au_dela(self):
        for ligne in self:
            ligne.au_dela_echeance = bool(
                ligne.nouvelle_date and ligne.date_echeance
                and ligne.nouvelle_date > ligne.date_echeance)

    def _piece(self):
        self.ensure_one()
        modele, __, ident = (self.source_ref or '').partition(',')
        if modele not in ('account.move', 'purchase.order') or \
                not ident.isdigit():
            return False
        return self.env[modele].browse(int(ident)).exists()


class TresoreriePlanArbitrage(models.Model):
    _inherit = 'tresorerie.plan'

    def _proposer_reports(self):
        """Assistant d'arbitrage, sur les flux du plan enregistre.

        Tant qu'un jour finit negatif ou sous le seuil du jour (la regle du
        moteur pour la date de tension), on cherche, parmi les paiements reportables prevus au plus
        tard ce jour-la (P3 puis P2, le plus gros d'abord), celui dont le
        report leve ce point de tension, a la date la plus proche qui le
        leve, sans depasser l'echeance + le report maximal ni la fin du plan.
        Le calcul se fait en memoire : deplacer un reglement ne change que
        la date de son montant.
        """
        self.ensure_one()
        config = self.env['tresorerie.config']._pour_societe(self.company_id)
        maxi = config.report_max_jours or 30
        debut, fin = self.date_debut, self.date_fin
        aujourdhui = self.date_ref or debut
        jours = [debut + timedelta(days=i)
                 for i in range((fin - debut).days + 1)]
        seuils = {jour: config.seuil_au(jour) for jour in jours}
        net = defaultdict(float)
        for flux in self.flux_ids:
            net[flux.date] += flux.montant

        candidats = {}
        reportables = self.flux_ids.filtered(
            lambda f: f.sens == 'sortie' and f.etat != 'realise'
            and f.priorite in ('p2', 'p3'))
        sources = reportables._sources_reportables()
        for flux in reportables:
            source = sources[flux.id]
            if not source or (source.tresorerie_date_proposee
                              and source.tresorerie_report_valide):
                continue
            cle = '%s,%s' % (source._name, source.id)
            c = candidats.setdefault(cle, {
                'cle': cle, 'flux': [], 'montant': 0.0,
                'priorite': flux.priorite, 'libelle': flux.libelle,
                'partner_id': flux.partner_id.id,
                'echeance': flux.date_echeance or flux.date,
                'date': flux.date,
            })
            c['flux'].append((flux.date, flux.montant))
            c['montant'] += flux.decaissement
            c['date'] = min(c['date'], flux.date)
            if flux.date_echeance:
                c['echeance'] = min(c['echeance'], flux.date_echeance)

        def soldes(deplacements):
            courant = dict(net)
            for cle, nouvelle in deplacements.items():
                for jour, montant in candidats[cle]['flux']:
                    courant[jour] -= montant
                    courant[nouvelle] = courant.get(nouvelle, 0.0) + montant
            resultat = []
            solde = self.solde_debut
            for jour in jours:
                solde += courant.get(jour, 0.0)
                resultat.append((jour, solde))
            return resultat

        def premiere_tension(series):
            for jour, solde in series:
                if jour < aujourdhui:
                    continue
                if solde < 0:
                    return jour, 'negatif'
                if solde < seuils[jour]:
                    return jour, 'seuil'
            return False, False

        deplacements = {}
        series = soldes(deplacements)
        tension, nature = premiere_tension(series)
        if not tension:
            return {'lignes': [], 'explication': _(
                "Aucune tension sur l'horizon du plan : rien a arbitrer.")}
        tension_initiale = tension
        rang = {'p3': 0, 'p2': 1}
        for __ in range(len(candidats)):
            if not tension:
                break
            possibles = sorted(
                (c for c in candidats.values()
                 if c['cle'] not in deplacements and c['date'] <= tension),
                key=lambda c: (rang[c['priorite']], -c['montant']))
            possibles = possibles[:40]
            retenu = None
            # 1. Un report qui leve la tension, au moins jusqu'a la nouvelle
            #    date du paiement (il ne recree pas la tension en tombant).
            for c in possibles:
                limite = min(c['echeance'] + timedelta(days=maxi), fin)
                jour = tension + timedelta(days=1)
                while jour <= limite:
                    essai = {**deplacements, c['cle']: jour}
                    nouvelle = premiere_tension(soldes(essai))[0]
                    if not nouvelle or nouvelle > jour:
                        retenu = (c, jour)
                        break
                    jour += timedelta(days=1)
                if retenu:
                    break
            # 2. Sinon, aucun report seul ne suffit : on recule au plus loin
            #    le premier paiement qui repousse la tension, puis on
            #    continue avec les suivants.
            if not retenu:
                for c in possibles:
                    limite = min(c['echeance'] + timedelta(days=maxi), fin)
                    if limite <= tension:
                        continue
                    essai = {**deplacements, c['cle']: limite}
                    nouvelle = premiere_tension(soldes(essai))[0]
                    if not nouvelle or nouvelle > tension:
                        retenu = (c, limite)
                        break
            if not retenu:
                break
            deplacements[retenu[0]['cle']] = retenu[1]
            series = soldes(deplacements)
            tension, nature = premiere_tension(series)

        lignes = [{
            'source_ref': cle,
            'libelle': candidats[cle]['libelle'],
            'partner_id': candidats[cle]['partner_id'],
            'priorite': candidats[cle]['priorite'],
            'montant': candidats[cle]['montant'],
            'date_actuelle': candidats[cle]['date'],
            'date_echeance': candidats[cle]['echeance'],
            'nouvelle_date': jour,
        } for cle, jour in deplacements.items()]
        lignes.sort(key=lambda l: l['date_actuelle'])
        explication = self._expliquer_proposition(
            lignes, tension_initiale, tension, nature, maxi)
        return {'lignes': lignes, 'explication': explication}

    def _expliquer_proposition(self, lignes, tension_initiale, tension,
                               nature, maxi):
        """Explication en clair de la proposition de l'assistant."""
        if not lignes:
            return _(
                "Tension le %(date)s : aucun paiement P3 ou P2 reportable "
                "(facture ou commande, dans la limite de l'echeance + "
                "%(maxi)s jours) ne suffit a la lever. Pistes : relancer les "
                "clients, mobiliser une ligne de credit, ou revoir les "
                "priorites avec la direction.",
                date=_jj(tension_initiale), maxi=maxi)
        total = sum(l['montant'] for l in lignes)
        p3 = [l for l in lignes if l['priorite'] == 'p3']
        texte = [_(
            "Premiere tension le %(date)s. L'assistant propose de decaler "
            "%(nb)s paiement(s) pour %(total)s (%(p3)s en P3, %(p2)s en P2, "
            "aucun P1), chacun a la date la plus proche qui leve la tension "
            "et au plus %(maxi)s jours apres son echeance.",
            date=_jj(tension_initiale), nb=len(lignes), total=_fmt(total),
            p3=len(p3), p2=len(lignes) - len(p3), maxi=maxi)]
        if tension:
            texte.append(_(
                "Une tension subsiste le %(date)s (%(nature)s) : les reports "
                "possibles ne suffisent pas. Il faudra un encaissement "
                "supplementaire ou un financement.", date=_jj(tension),
                nature=_("solde negatif") if nature == 'negatif'
                else _("sous le seuil")))
        else:
            texte.append(_("Avec ces reports, plus aucun jour negatif ni "
                           "sous le seuil d'alerte sur l'horizon du plan."))
        texte.append(_("Les reports au-dela de l'echeance devront etre "
                       "valides par la direction ; prevenir les "
                       "fournisseurs concernes."))
        return "\n".join(texte)


class TresorerieFluxPaiement(models.Model):
    _inherit = 'tresorerie.flux'

    def action_preparer_paiements(self):
        """Du plan au paiement : ouvre l'enregistrement des paiements Odoo
        pour les factures fournisseurs selectionnees. Les controles de la
        comptabilite (circuit de validation des paiements, droits) restent
        ceux d'Odoo : le plan ne paie rien lui-meme."""
        if not a_le_role(self.env, GROUPE_RAF, self.company_id):
            raise UserError(_("Seuls le RAF et la direction preparent les "
                              "paiements depuis le plan."))
        Move = self.env['account.move']
        factures = Move
        sorties = self.filtered(lambda f: f.sens == 'sortie')
        sources = sorties._sources_reportables()
        for flux in sorties:
            source = sources[flux.id]
            if source and source._name == 'account.move' and \
                    source.state == 'posted' and \
                    source.payment_state in ('not_paid', 'partial') and \
                    not source.tresorerie_litige:
                factures |= source
        if not factures:
            raise UserError(_(
                "Aucune facture fournisseur a payer dans la selection (les "
                "commandes non facturees, les saisies et les flux prevus ne "
                "se paient pas depuis le plan)."))
        if 'sf_pay_locked' in Move._fields:
            bloquees = factures.filtered('sf_pay_locked')
            if bloquees:
                raise UserError(_(
                    "Ces factures n'ont pas encore franchi le circuit de "
                    "validation des paiements : %s. Retirez-les de la "
                    "selection ou soumettez-les pour paiement.",
                    ", ".join(bloquees.mapped('name'))))
        return factures.action_register_payment()
