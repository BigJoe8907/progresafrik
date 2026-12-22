# -*- coding: utf-8 -*-
"""Moteur de calcul du plan de tresorerie.

Principe, pour eviter tout double compte :

* La tresorerie de depart est celle de l'instant (``T``) : disponible des
  comptes retenus (solde comptable + emis non debites) + fonds en transit
  recents. Un cheque emis y est deja deduit ; son debit, plus tard, deplace
  le montant du compte d'attente vers la banque sans changer ``T``.
* Les mouvements deja comptabilises de la semaine en cours sont repris
  comme flux « realises » (ou « engages » tant qu'ils dorment dans un compte
  d'attente) ; le solde du lundi s'en deduit a rebours. Un mouvement dont
  toutes les jambes sont dans des comptes de tresorerie (virement interne)
  est neutre.
* Les flux a venir ne portent que sur ce qui n'est pas encore comptabilise
  en tresorerie : reste a payer des factures, part non facturee des
  commandes, estimations non remplacees par une facture, previsions de
  ventes des jours non clotures.
"""
from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz
from markupsafe import Markup, escape

from odoo import _, api, fields, models

from ..tools import prevision as calc
from .tresorerie_imprevus import comparer_realise

JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi",
         "dimanche"]
JOURS_COURTS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
MOIS = ["Janvier", "Fevrier", "Mars", "Avril", "Mai", "Juin", "Juillet",
        "Aout", "Septembre", "Octobre", "Novembre", "Decembre"]
RETARD_MIN, RETARD_MAX = -30, 120  # bornes du retard client observe
NB_SEMAINES = 13
NB_JOURS_DETAILLES = 14


def _fmt(montant):
    return "{:,.0f}".format(montant or 0.0).replace(",", " ")


def _jour(valeur):
    """Jour d'un regroupement ``:day`` (datetime naif en heure locale)."""
    return valeur.date() if isinstance(valeur, datetime) else valeur


def _jj(jour):
    return jour.strftime('%d/%m/%Y') if jour else ''


class _Calcul(object):
    """Etat d'un calcul de plan (une societe, un instant)."""

    def __init__(self, plan):
        self.plan = plan
        self.env = plan.env
        self.company = plan.company_id
        self.config = self.env['tresorerie.config']._pour_societe(self.company)
        self.tz = pytz.timezone(self.company.partner_id.tz
                                or 'Africa/Porto-Novo')
        forcee = self.env.context.get('tresorerie_aujourdhui')
        self.aujourdhui = fields.Date.to_date(forcee) if forcee else \
            datetime.now(self.tz).date()
        self.d0 = calc.lundi(self.aujourdhui)
        self.nb_semaines = self.config.nb_semaines or NB_SEMAINES
        self.fin = self.d0 + timedelta(days=self.nb_semaines * 7 - 1)
        self.fin_detail = self.d0 + timedelta(days=NB_JOURS_DETAILLES - 1)
        # Simulation (arbitrage, scenarios) : rien n'est enregistre.
        #   dates       {"modele,id": date}  nouvelle date de reglement
        #   exclure     {"modele,id"}        flux retires
        #   ajustements [{rubrique_id, du, au, pct}]  montants corriges
        #   ajouts      [{date, montant, rubrique_id, libelle}]
        self.simulation = self.env.context.get('tresorerie_simulation') or {}
        self.regles = self.env['tresorerie.regle.priorite'].sudo().search(
            [('company_id', '=', self.company.id)])
        self.flux = []
        self.anomalies = []
        self.hypotheses = []
        self.statuts = {}
        self.avances_fournisseurs = {}
        # Depenses recurrentes reglees sans facture (paie, CNSS, impots) :
        # leurs comptes de dette sont suivis par elles, pas par les dettes
        # fournisseurs.
        self.recurrents_ecriture = self.env['tresorerie.recurrent'].sudo() \
            .search([('company_id', '=', self.company.id),
                     ('remplacement', '=', 'ecriture')])
        Rubrique = self.env['tresorerie.rubrique'].sudo()
        self.rubriques = {
            code: Rubrique._par_code(code, self.company)
            for code in ('ENC-VTE', 'ENC-CLI', 'ENC-AUT', 'DEC-FRS',
                         'DEC-CDE', 'DEC-ADI', 'DEC-AUT', 'MVT-ATT')
        }

    # ------------------------------------------------------------------
    # Outils
    # ------------------------------------------------------------------
    def utc(self, jour):
        """Minuit local de ``jour`` en datetime UTC naif."""
        local = self.tz.localize(datetime.combine(jour, time.min))
        return local.astimezone(pytz.utc).replace(tzinfo=None)

    def date_locale(self, moment):
        if not moment:
            return False
        return pytz.utc.localize(moment).astimezone(self.tz).date()

    def anomalie(self, categorie, message, gravite='attention', montant=0.0,
                 date=False, source=None, compte=None):
        self.anomalies.append({
            'categorie': categorie,
            'message': message,
            'gravite': gravite,
            'montant': montant,
            'date': date,
            'source_ref': '%s,%s' % (source._name, source.id)
            if source else False,
            'compte_id': compte.id if compte else False,
        })

    def ajouter(self, date, montant, rubrique, etat, libelle, source=None,
                partner=None, compte=None, priorite=None, hypothese=None,
                date_echeance=False, en_retard=False, date_valeur=False,
                dans_solde=False):
        rubrique = rubrique or self.rubriques[
            'ENC-AUT' if montant > 0 else 'DEC-AUT']
        ref = '%s,%s' % (source._name, source.id) if source else False
        if self.simulation and etat != 'realise':
            if ref and ref in self.simulation.get('exclure', ()):
                return
            if rubrique.id in self.simulation.get('exclure_rubriques', ()):
                return
            nouvelle = ref and self.simulation.get('dates', {}).get(ref)
            if nouvelle:
                nouvelle = fields.Date.to_date(nouvelle)
                hypothese = "%s\n%s" % (hypothese or '', _(
                    "Simulation : reglement deplace au %s.", _jj(nouvelle)))
                date, en_retard = max(nouvelle, self.aujourdhui), False
            else:
                for decalage in self.simulation.get('decalages', ()):
                    if decalage.get('rubrique_id') not in (False, None,
                                                           rubrique.id):
                        continue
                    du = fields.Date.to_date(decalage.get('du')) or self.d0
                    au = fields.Date.to_date(decalage.get('au')) or self.fin
                    if du <= date <= au:
                        date = max(date + timedelta(
                            days=decalage.get('jours') or 0), self.aujourdhui)
                        break
            for ajustement in self.simulation.get('ajustements', ()):
                if ajustement.get('rubrique_id') not in (False, None,
                                                         rubrique.id):
                    continue
                du = fields.Date.to_date(ajustement.get('du')) or self.d0
                au = fields.Date.to_date(ajustement.get('au')) or self.fin
                if du <= date <= au:
                    montant *= 1 + (ajustement.get('pct') or 0.0) / 100.0
        if abs(montant) < 0.5 or date > self.fin or date < self.d0:
            return
        sens = 'entree' if montant > 0 else 'sortie'
        self.flux.append({
            'date': date,
            'date_valeur': date_valeur or date,
            'semaine': calc.lundi(date),
            'jour_detaille': date <= self.fin_detail,
            'sens': sens,
            'montant': montant,
            'encaissement': montant if montant > 0 else 0.0,
            'decaissement': -montant if montant < 0 else 0.0,
            'rubrique_id': rubrique.id,
            'priorite': (priorite or rubrique.priorite or 'p2')
            if sens == 'sortie' else False,
            'etat': etat,
            'compte_id': compte.id if compte else False,
            'partner_id': partner.id if partner else False,
            'libelle': libelle,
            'source_ref': ref,
            'hypothese': hypothese or False,
            'date_echeance': date_echeance,
            'en_retard': en_retard,
            'dans_solde': dans_solde,
        })

    def priorite_regle(self, partner, codes, montant):
        """Premiere regle de priorite qui convient, ou rien."""
        for regle in self.regles:
            if regle._convient(partner, codes, montant):
                return regle
        return self.env['tresorerie.regle.priorite']

    def date_reglement(self, piece, echeance, reste, notes):
        """Date retenue pour regler ``piece`` (facture ou commande) : la
        date proposee si elle avance le reglement ou si le report est valide
        par la direction, sinon l'echeance."""
        proposee = piece.tresorerie_date_proposee
        if not proposee:
            return echeance
        if proposee <= echeance or piece.tresorerie_report_valide:
            notes.append(_("Date de reglement proposee : %s%s.",
                           _jj(proposee), _(" (report valide)")
                           if proposee > echeance else ""))
            return proposee
        self.anomalie('report', _(
            "%(piece)s : report au %(date)s non valide, reglement maintenu a "
            "l'echeance du %(echeance)s.", piece=piece.name,
            date=_jj(proposee), echeance=_jj(echeance)), montant=-reste,
            source=piece)
        return echeance

    def ramener(self, date):
        """Une date passee est ramenee a aujourd'hui (semaine 1)."""
        if date < self.aujourdhui:
            return self.aujourdhui, True
        return date, False

    # ------------------------------------------------------------------
    # Deroule
    # ------------------------------------------------------------------
    def executer(self):
        self.comptes_et_soldes()
        debut = len(self.flux)
        self.realises()
        self.mouvements = self.flux[debut:]
        self.ventes()
        self.creances()
        self.dettes()
        self.commandes()
        self.achats_directs()
        self.achats_courants()
        self.recurrents()
        self.saisies()
        self.ajouts_simules()
        return self.periodes()

    def ajouts_simules(self):
        Rubrique = self.env['tresorerie.rubrique'].sudo()
        for ajout in self.simulation.get('ajouts', ()):
            montant = ajout.get('montant') or 0.0
            date = fields.Date.to_date(ajout.get('date')) or self.aujourdhui
            rubrique = Rubrique.browse(ajout.get('rubrique_id')).exists() \
                if ajout.get('rubrique_id') else False
            self.ajouter(max(date, self.aujourdhui), montant, rubrique,
                         'prevu', ajout.get('libelle') or _("Hypothese"),
                         hypothese=_("Flux ajoute par simulation."))

    # ------------------------------------------------------------------
    # 1. Comptes et soldes de l'instant
    # ------------------------------------------------------------------
    def comptes_et_soldes(self):
        Compte = self.env['tresorerie.compte'].sudo()
        tous = Compte.search([('company_id', '=', self.company.id)])
        self.comptes = tous.filtered('inclure_total')
        self.etats = tous._calculer_etats(self.aujourdhui)
        self.lignes_comptes = []
        self.tresorerie = 0.0
        self.plafond = 0.0
        for sequence, compte in enumerate(tous):
            etat = self.etats[compte.id]
            self.lignes_comptes.append(dict(
                {k: v for k, v in etat.items()},
                sequence=sequence, compte_id=compte.id, name=compte.name,
                type=compte.type, inclure_total=compte.inclure_total))
            if compte.inclure_total:
                self.tresorerie += etat['disponible'] + etat['en_transit']
                self.plafond += etat['plafond']
                if compte.solde_minimum and \
                        etat['disponible'] < compte.solde_minimum:
                    self.anomalie('sous_seuil', _(
                        "%(compte)s : disponible de %(dispo)s, sous le "
                        "minimum fixe pour ce compte (%(mini)s).",
                        compte=compte.name, dispo=_fmt(etat['disponible']),
                        mini=_fmt(compte.solde_minimum)),
                        montant=etat['disponible'], compte=compte,
                        source=compte)
            if etat['fiabilite'] not in ('ok', 'sans_objet'):
                self.anomalie('releve', "%s : %s" % (
                    compte.name, etat['fiabilite_motif']),
                    montant=etat['solde_rapproche'],
                    date=etat['dernier_releve_date'], compte=compte,
                    source=compte)
            if etat['nb_cheques_anciens']:
                self.anomalie('cheque_ancien', _(
                    "%(compte)s : %(nb)s cheque(s) ou virement(s) emis en "
                    "attente depuis plus de %(jours)s jours.",
                    compte=compte.name, nb=etat['nb_cheques_anciens'],
                    jours=self.config.jours_cheque_max), compte=compte,
                    source=compte)
            if etat['transit_ancien']:
                self.anomalie('transit_ancien', _(
                    "%(compte)s : %(montant)s d'encaissements en attente "
                    "depuis plus de %(jours)s jours, non retenus dans la "
                    "tresorerie (reliquats a apurer).",
                    compte=compte.name,
                    montant=_fmt(etat['transit_ancien']),
                    jours=self.config.jours_transit_max),
                    gravite='info', montant=etat['transit_ancien'],
                    compte=compte, source=compte)
        if not tous:
            self.anomalie('configuration', _(
                "Aucun compte de tresorerie n'est configure : le plan part "
                "d'un solde nul. Configuration > Comptes de tresorerie > "
                "Initialiser."), gravite='bloquant')
        if not self.config.seuil_confirme:
            self.anomalie('configuration', _(
                "Le seuil d'alerte (%(seuil)s) n'est pas encore confirme par "
                "la direction.", seuil=_fmt(self.config.seuil_alerte)),
                source=self.config)

        # Comptes de liquidite mouvementes mais suivis par aucun compte.
        self.comptes_suivis = tous.account_id | tous.compte_attente_ids
        AML = self.env['account.move.line'].sudo()
        for account, balance in AML._read_group(
                [('company_id', '=', self.company.id),
                 ('parent_state', '=', 'posted'),
                 ('account_id.account_type', '=', 'asset_cash'),
                 ('account_id', 'not in', self.comptes_suivis.ids)],
                ['account_id'], ['balance:sum']):
            if abs(balance) >= 1:
                self.anomalie('compte_non_suivi', _(
                    "Le compte %(compte)s porte un solde de %(solde)s mais "
                    "n'est rattache a aucun compte de tresorerie : il est "
                    "absent du plan.", compte=account.display_name,
                    solde=_fmt(balance)), montant=balance, source=account)

        # Comptes de paiements en attente (banque, point de vente) suivis par
        # aucun compte : ce qui y attend n'est ni en tresorerie ni prevu.
        journaux_tresorerie = self.env['account.journal'].sudo().search([
            ('company_id', '=', self.company.id),
            ('type', 'in', ('bank', 'cash'))])
        attente = (journaux_tresorerie.inbound_payment_method_line_ids
                   | journaux_tresorerie.outbound_payment_method_line_ids
                   ).payment_account_id
        for champ in ('account_journal_payment_debit_account_id',
                      'account_journal_payment_credit_account_id'):
            if champ in self.company._fields:
                attente |= self.company[champ]
        if 'pos.payment.method' in self.env:
            attente |= self.env['pos.payment.method'].sudo().with_context(
                active_test=False).search([
                    ('company_id', '=', self.company.id)]
            ).outstanding_account_id
        attente = attente.filtered('reconcile') - self.comptes_suivis
        if attente:
            for account, residuel in AML._read_group(
                    [('company_id', '=', self.company.id),
                     ('parent_state', '=', 'posted'),
                     ('reconciled', '=', False),
                     ('account_id', 'in', attente.ids)],
                    ['account_id'], ['amount_residual:sum']):
                if abs(residuel) >= 1:
                    self.anomalie('compte_non_suivi', _(
                        "Le compte d'attente %(compte)s porte %(solde)s non "
                        "lettres mais n'est rattache a aucun compte de "
                        "tresorerie : ces paiements sont absents du plan.",
                        compte=account.display_name, solde=_fmt(residuel)),
                        montant=residuel, source=account)

        self.comptes_a = self.comptes.account_id | \
            self.comptes.compte_attente_ids
        self.compte_par_account = {}
        for compte in self.comptes:
            for account in compte.account_id | compte.compte_attente_ids:
                self.compte_par_account[account.id] = compte
        self.comptes_attente = self.comptes.compte_attente_ids

        Methode = self.env['pos.payment.method'].sudo().with_context(
            active_test=False)
        methodes = Methode.search([('company_id', '=', self.company.id)])
        self.comptes_pos = self.company.account_default_pos_receivable_account_id \
            | methodes.receivable_account_id
        self.methodes = methodes
        journaux = self.env['account.journal'].sudo().with_context(
            active_test=False).search([('company_id', '=', self.company.id)])
        self.comptes_suspens = journaux.suspense_account_id

    # ------------------------------------------------------------------
    # 2. Mouvements comptabilises de la semaine en cours (et dates futures)
    # ------------------------------------------------------------------
    def realises(self):
        if not self.comptes_a:
            return
        AML = self.env['account.move.line'].sudo()
        lignes = AML.search([
            ('company_id', '=', self.company.id),
            ('parent_state', '=', 'posted'),
            ('account_id', 'in', self.comptes_a.ids),
            ('date', '>=', self.d0),
            ('date', '<=', self.fin),
        ])
        classer = self.env['tresorerie.rubrique'].sudo()._classeur(
            self.company)
        virements = self.company.sudo().transfer_account_id
        par_piece = defaultdict(lambda: AML.browse())
        for ligne in lignes:
            par_piece[ligne.move_id] |= ligne
        for piece, lignes_a in par_piece.items():
            net = sum(lignes_a.mapped('balance'))
            if abs(net) < 0.5:
                continue
            autres = piece.line_ids.filtered(
                lambda l: l.account_id not in self.comptes_a)
            if not autres:
                continue  # virement interne entre comptes retenus
            sens = 'entree' if net > 0 else 'sortie'
            principale = max(autres, key=lambda l: abs(l.balance))
            if principale.account_id in self.comptes_pos:
                rubrique = self.rubriques['ENC-VTE'] if sens == 'entree' \
                    else classer(principale.account_id.code, sens)
            elif principale.account_id in self.comptes_suspens:
                rubrique = self.rubriques['MVT-ATT']
            else:
                rubrique = classer(principale.account_id.code, sens)
            en_attente = lignes_a.filtered(
                lambda l: l.account_id in self.comptes_attente)
            if en_attente == lignes_a and not all(
                    lignes_a.mapped('reconciled')):
                etat = 'engage'
            else:
                etat = 'realise'
            compte = self.compte_par_account.get(
                max(lignes_a, key=lambda l: abs(l.balance)).account_id.id)
            partner = piece.partner_id.commercial_partner_id or \
                principale.partner_id.commercial_partner_id
            dans_solde = piece.date <= self.aujourdhui
            libelle = piece.name
            if piece.ref:
                libelle = "%s - %s" % (piece.name, piece.ref)
            deja = len(self.flux)
            self.ajouter(
                piece.date, net, rubrique, etat, libelle, source=piece,
                partner=partner, compte=compte,
                hypothese=_("Mouvement comptabilise (contrepartie %s).",
                            principale.account_id.display_name),
                dans_solde=dans_solde)
            if len(self.flux) > deja and (
                    principale.account_id == virements or (
                        principale.account_id.code or '').startswith('58')):
                # Virement de fonds entre comptes : pas une depense.
                self.flux[-1]['_virement'] = True
            elif len(self.flux) > deja and \
                    principale.account_id in self.comptes_suspens:
                # Ligne de releve pas encore rapprochee : souvent un paiement
                # deja compte. Comparee a la prevision une fois identifiee.
                self.flux[-1]['_a_identifier'] = True

    def imprevus(self):
        """Paiements de la semaine en cours absents de la version figee du
        lundi, ou qui la depassent de plus de X % : une alerte chacun."""
        version = self.env['tresorerie.plan'].sudo().search([
            ('company_id', '=', self.company.id), ('state', '=', 'fige'),
            ('date_debut', '=', self.d0)],
            order='type_gel, date_calcul, id', limit=1)
        if not version:
            return
        faits = [m for m in self.mouvements if m['date'] <= self.aujourdhui]
        Partner = self.env['res.partner'].sudo()
        Rubrique = self.env['tresorerie.rubrique'].sudo()
        for constat in comparer_realise(
                version, faits, self.d0, self.d0 + timedelta(days=6),
                self.config.depassement_pct or 0.0,
                self.config.imprevu_montant or 0.0):
            qui = Partner.browse(constat['partner_id']).display_name \
                if constat['partner_id'] else \
                Rubrique.browse(constat['rubrique_id']).name
            if constat['type'] == 'imprevu':
                message = _(
                    "Paiement non prevu : %(montant)s a %(qui)s le %(date)s "
                    "(%(piece)s), absent de la version du lundi.",
                    montant=_fmt(constat['montant']), qui=qui,
                    date=_jj(constat['date']), piece=constat['libelle'])
            else:
                message = _(
                    "Paiement superieur a la prevision : %(montant)s regles "
                    "a %(qui)s cette semaine pour %(prevu)s prevus "
                    "(+%(pct)s %%).",
                    montant=_fmt(constat['montant']), qui=qui,
                    prevu=_fmt(constat['prevu']),
                    pct=round((constat['montant'] / constat['prevu'] - 1)
                              * 100))
            modele, ident = constat['source_ref'].split(',')
            self.anomalie('imprevu', message, montant=constat['montant'],
                          date=constat['date'],
                          source=self.env[modele].sudo().browse(int(ident)))

    # ------------------------------------------------------------------
    # 3. Ventes boutiques
    # ------------------------------------------------------------------
    def ventes(self):
        config = self.config
        rubrique = self.rubriques['ENC-VTE']
        # Moyens de paiement -> compte de tresorerie.
        compte_methode = {}
        for methode in self.methodes:
            account = methode.journal_id.default_account_id
            compte = self.compte_par_account.get(account.id)
            if compte:
                compte_methode[methode.id] = compte

        debut_hist = self.d0 - timedelta(weeks=config.semaines_historique)
        ventes = defaultdict(float)
        parts = defaultdict(lambda: defaultdict(float))
        Paiement = self.env['pos.payment'].sudo().with_context(
            tz=self.tz.zone)
        methodes_retenues = list(compte_methode)

        # Deja encaisse par jour de vente (sessions cloturees). Une session
        # cloturee le lendemain matin reste rattachee au jour de ses ventes.
        encaisse = defaultdict(float)
        for jour, montant in Paiement._read_group(
                [('company_id', '=', self.company.id),
                 ('session_id.state', '=', 'closed'),
                 ('payment_method_id', 'in', methodes_retenues),
                 ('payment_date', '>=', self.utc(self.d0)),
                 ('payment_date', '<',
                  self.utc(self.aujourdhui + timedelta(days=1)))],
                ['payment_date:day'], ['amount:sum']):
            encaisse[_jour(jour)] += montant

        # Ventes anterieures a la semaine d'une session encore ouverte : en
        # caisse, pas encore comptabilisees, hors de toute prevision.
        for session, methode, montant in Paiement._read_group(
                [('company_id', '=', self.company.id),
                 ('session_id.state', '!=', 'closed'),
                 ('payment_method_id', 'in', methodes_retenues),
                 ('payment_date', '<', self.utc(self.d0))],
                ['session_id', 'payment_method_id'], ['amount:sum']):
            self.ajouter(
                self.aujourdhui, montant, rubrique, 'engage',
                _("Ventes non cloturees - %s", session.name),
                source=session, compte=compte_methode[methode.id],
                hypothese=_(
                    "Encaissements anterieurs au %(lundi)s d'une session "
                    "encore ouverte : en caisse mais pas encore "
                    "comptabilises.", lundi=_jj(self.d0)))
        groupes = Paiement._read_group(
            [('company_id', '=', self.company.id),
             ('payment_date', '>=', self.utc(debut_hist)),
             ('payment_date', '<', self.utc(self.d0))],
            ['payment_date:day', 'payment_method_id'], ['amount:sum'])
        methodes_exclues_utilisees = self.env['pos.payment.method']
        for jour, methode, montant in groupes:
            jour = _jour(jour)
            compte = compte_methode.get(methode.id)
            if not compte:
                methodes_exclues_utilisees |= methode
                continue
            ventes[jour] += montant
            parts[jour][compte.id] += montant
        for methode in methodes_exclues_utilisees:
            self.anomalie('configuration', _(
                "Le moyen de paiement « %(methode)s » ne mene a aucun compte "
                "de tresorerie retenu : ses encaissements sont exclus de la "
                "prevision des ventes.", methode=methode.display_name),
                gravite='info', source=methode)

        speciaux = self.env['tresorerie.jour.special'].sudo().search([
            ('company_id', '=', self.company.id),
            ('date', '>=', debut_hist), ('date', '<=', self.fin)])
        exclus = set(speciaux.mapped('date'))
        fermetures = {j.date: j.name for j in speciaux
                      if j.type == 'fermeture'}
        coefficient = self.env['tresorerie.coef.saisonnier'].sudo(). \
            _coefficients(self.company, self.d0, self.fin)

        self._statuts_caisse()
        if not ventes:
            self.anomalie('historique', _(
                "Aucune vente de caisse sur les %(semaines)s dernieres "
                "semaines (moyens de paiement relies a un compte retenu) : "
                "pas de prevision des ventes.",
                semaines=config.semaines_historique), gravite='info')
            return
        comptes = self.env['tresorerie.compte'].sudo()
        insuffisants = {}
        jour = self.d0
        while jour <= self.fin:
            statut = self.statuts.get(jour, 'a_prevoir')
            if statut == 'cloture':
                jour += timedelta(days=1)
                continue
            if jour in fermetures:
                self.hypotheses.append(_(
                    "%(jour)s : fermeture prevue (%(motif)s), ventes a zero.",
                    jour=_jj(jour), motif=fermetures[jour]))
                jour += timedelta(days=1)
                continue
            observations = calc.observations_comparables(
                jour, ventes, exclus, config.nb_observations,
                config.semaines_historique, self.d0)
            if len(observations) < config.nb_observations:
                insuffisants[jour.weekday()] = len(observations)
            coef, libelle_coef = coefficient(jour)
            prevu, moyenne, retenues, retirees = calc.prevision_jour(
                [m for __, m in observations], coef)
            deja = encaisse.get(jour, 0.0)
            reste = max(0.0, prevu - deja)
            repartition = defaultdict(float)
            for date_obs, __ in observations:
                for compte_id, montant in parts[date_obs].items():
                    repartition[compte_id] += montant
            hypothese = self._texte_prevision(
                jour, observations, retirees, moyenne, coef, libelle_coef,
                prevu, deja, reste, repartition, statut)
            for compte_id, montant in calc.ventiler(
                    reste, repartition).items():
                compte = comptes.browse(compte_id)
                self.ajouter(
                    jour, montant, rubrique, 'prevu',
                    _("Ventes prevues du %(jour)s %(date)s - %(compte)s",
                      jour=JOURS_COURTS[jour.weekday()],
                      date=jour.strftime('%d/%m'), compte=compte.name),
                    compte=compte, hypothese=hypothese,
                    date_valeur=jour + timedelta(
                        days=compte.delai_encaissement))
            jour += timedelta(days=1)
        for jour_semaine, nb in sorted(insuffisants.items()):
            self.anomalie('historique', _(
                "Ventes du %(jour)s : %(nb)s observation(s) comparable(s) sur "
                "%(attendu)s dans les %(semaines)s dernieres semaines. "
                "Prevision moins fiable.", jour=JOURS[jour_semaine], nb=nb,
                attendu=config.nb_observations,
                semaines=config.semaines_historique))
        self.hypotheses.append(_(
            "Ventes : %(nb)s dernieres observations du meme jour, semaines "
            "completes du %(debut)s au %(fin)s, dates atypiques et jours "
            "sans vente ecartes ; minimum et maximum retires ; moyenne des "
            "autres x coefficient saisonnier ; ventilation selon les parts "
            "des moyens de paiement sur ces memes jours.",
            nb=config.nb_observations, debut=_jj(debut_hist),
            fin=_jj(self.d0 - timedelta(days=1))))

    def _statuts_caisse(self):
        """Statut de chaque jour : cloture (reel), caisse ouverte (prevision
        maintenue, alerte), a prevoir."""
        Session = self.env['pos.session'].sudo()
        sessions = Session.search([
            ('config_id.company_id', '=', self.company.id),
            '|', ('state', '!=', 'closed'),
            ('start_at', '>=', self.utc(self.d0 - timedelta(days=1))),
        ])
        ouvertes = sessions.filtered(lambda s: s.state != 'closed')
        # Boutiques actives : une session ouverte dans les 14 derniers jours.
        actives = Session.search([
            ('config_id.company_id', '=', self.company.id),
            ('start_at', '>=', self.utc(self.aujourdhui - timedelta(days=14))),
            ('start_at', '<', self.utc(self.aujourdhui)),
        ]).config_id
        debut_ouvertes = [self.date_locale(s.start_at) or self.aujourdhui
                          for s in ouvertes]
        jours_sessions = defaultdict(lambda: Session.browse())
        for session in sessions:
            jours_sessions[self.date_locale(session.start_at)] |= session
        jour = self.d0
        while jour <= self.fin:
            if jour > self.aujourdhui:
                statut = 'a_prevoir'
            elif any(debut <= jour for debut in debut_ouvertes):
                statut = 'en_cours'
            elif jours_sessions.get(jour):
                # Aujourd'hui, une boutique peut avoir clos avant qu'une
                # autre n'ouvre : le reste de la prevision est maintenu.
                complet = jour < self.aujourdhui or \
                    jours_sessions[jour].config_id >= actives
                statut = 'cloture' if complet else 'a_prevoir'
            elif jour < self.aujourdhui:
                statut = 'cloture'
            else:
                statut = 'a_prevoir'
            self.statuts[jour] = statut
            jour += timedelta(days=1)
        for session, debut in zip(ouvertes, debut_ouvertes):
            passee = debut < self.aujourdhui
            self.anomalie('caisse_ouverte', _(
                "Session %(session)s (%(caisse)s) ouverte depuis le "
                "%(date)s : la prevision du jour est maintenue tant que "
                "toutes les sessions ne sont pas cloturees et "
                "comptabilisees.", session=session.name,
                caisse=session.config_id.name, date=_jj(debut)),
                gravite='attention' if passee else 'info', date=debut,
                source=session)

    def _texte_prevision(self, jour, observations, retirees, moyenne, coef,
                         libelle_coef, prevu, deja, reste, repartition,
                         statut):
        lignes = [_("%(jour)s %(date)s - %(nb)s observation(s) : %(obs)s.",
                    jour=JOURS[jour.weekday()].capitalize(), date=_jj(jour),
                    nb=len(observations),
                    obs=", ".join("%s : %s" % (d.strftime('%d/%m/%y'),
                                               _fmt(m))
                                  for d, m in observations) or "aucune")]
        if retirees:
            lignes.append(_("Retires : minimum %(mini)s et maximum %(maxi)s.",
                            mini=_fmt(retirees[0]), maxi=_fmt(retirees[1])))
        lignes.append(_("Moyenne retenue : %(moy)s x coefficient %(coef)s%(lib)s"
                        " = %(prevu)s.", moy=_fmt(moyenne),
                        coef=("%.3f" % coef).replace('.', ','),
                        lib=(" (%s)" % libelle_coef) if libelle_coef else "",
                        prevu=_fmt(prevu)))
        if deja:
            lignes.append(_("Deja encaisse (sessions cloturees) : %(deja)s ; "
                            "reste prevu : %(reste)s.", deja=_fmt(deja),
                            reste=_fmt(reste)))
        if statut == 'en_cours':
            lignes.append(_("Une session de caisse est encore ouverte : "
                            "prevision maintenue."))
        total = sum(repartition.values())
        if total:
            comptes = self.env['tresorerie.compte'].sudo().browse(
                list(repartition))
            lignes.append(_("Ventilation : %s.", ", ".join(
                "%s %.0f %%" % (c.name, repartition[c.id] * 100 / total)
                for c in comptes)))
        return "\n".join(lignes)

    # ------------------------------------------------------------------
    # 4. Creances clients
    # ------------------------------------------------------------------
    def creances(self):
        AML = self.env['account.move.line'].sudo()
        lignes = AML.search([
            ('company_id', '=', self.company.id),
            ('parent_state', '=', 'posted'),
            ('reconciled', '=', False),
            ('account_id.account_type', '=', 'asset_receivable'),
            ('account_id', 'not in', self.comptes_pos.ids),
            ('amount_residual', '!=', 0),
        ])
        elements = [{
            'cle': l.id,
            'partenaire': l.partner_id.commercial_partner_id.id,
            'montant': l.amount_residual,
            'echeance': l.date_maturity or l.date,
        } for l in lignes]
        restes, avances = calc.imputer_avances(elements)
        retards = self.retards_clients() if self.config.delais_clients \
            else {}
        exclues = 0.0
        decales = 0
        for ligne in lignes:
            reste = restes.get(ligne.id, 0.0)
            if reste < 0.5:
                continue
            echeance = ligne.date_maturity or ligne.date
            if echeance < self.aujourdhui and \
                    self.config.creances_echues == 'exclure':
                exclues += reste
                continue
            partner = ligne.partner_id.commercial_partner_id
            note = _("Reste a encaisser %(reste)s (echeance %(echeance)s).",
                     reste=_fmt(reste), echeance=_jj(echeance))
            prevue = echeance
            if partner.id in retards:
                jours, nombre = retards[partner.id]
                if jours:
                    prevue = echeance + timedelta(days=jours)
                    decales += 1
                    note += " " + _(
                        "Retard moyen observe de ce client : %(jours)s j sur "
                        "%(nb)s facture(s) payee(s) en 12 mois ; prevu le "
                        "%(date)s.", jours="%+d" % jours, nb=nombre,
                        date=_jj(prevue))
            date, en_retard = self.ramener(prevue)
            self.ajouter(
                date, reste, self.rubriques['ENC-CLI'], 'engage',
                ligne.move_id.name, source=ligne.move_id, partner=partner,
                date_echeance=echeance, en_retard=en_retard, hypothese=note)
        if decales:
            self.hypotheses.append(_(
                "Creances : %s creance(s) prevue(s) a l'echeance augmentee du "
                "retard moyen observe du client (12 mois, au moins 3 "
                "factures payees).", decales))
        if exclues:
            self.anomalie('configuration', _(
                "Creances clients echues hors prevision active : %s.",
                _fmt(exclues)), gravite='info', montant=exclues)
        self._signaler_avances(avances, _("Reglements clients"))

    def retards_clients(self):
        """Retard moyen de reglement de chaque client (jours, pondere par le
        montant) sur ses factures soldees des 12 derniers mois, s'il en a au
        moins 3 : ``{partenaire: (jours, nombre)}``."""
        AML = self.env['account.move.line'].sudo()
        lignes = AML.search([
            ('company_id', '=', self.company.id),
            ('parent_state', '=', 'posted'),
            ('move_id.move_type', '=', 'out_invoice'),
            ('account_id.account_type', '=', 'asset_receivable'),
            ('account_id', 'not in', self.comptes_pos.ids),
            ('reconciled', '=', True),
            ('date_maturity', '!=', False),
            ('date', '>=', self.aujourdhui - timedelta(days=365)),
        ])
        cumul = defaultdict(lambda: [0.0, 0.0, 0])
        for ligne in lignes:
            dates = ligne.matched_credit_ids.mapped('max_date')
            if not dates:
                continue
            retard = (max(dates) - ligne.date_maturity).days
            poids = abs(ligne.balance) or 1.0
            stat = cumul[ligne.partner_id.commercial_partner_id.id]
            stat[0] += retard * poids
            stat[1] += poids
            stat[2] += 1
        return {
            partner_id: (max(RETARD_MIN, min(RETARD_MAX,
                                             round(somme / poids))), nombre)
            for partner_id, (somme, poids, nombre) in cumul.items()
            if nombre >= 3 and poids
        }

    # ------------------------------------------------------------------
    # 5. Factures fournisseurs ouvertes
    # ------------------------------------------------------------------
    def dettes(self):
        AML = self.env['account.move.line'].sudo()
        lignes = AML.search([
            ('company_id', '=', self.company.id),
            ('parent_state', '=', 'posted'),
            ('reconciled', '=', False),
            ('account_id.account_type', '=', 'liability_payable'),
            ('account_id', 'not in',
             self.recurrents_ecriture.compte_dette_ids.ids),
            ('amount_residual', '!=', 0),
        ])
        litiges = lignes.filtered(lambda l: l.move_id.tresorerie_litige)
        for piece in litiges.move_id:
            montant = -sum(litiges.filtered(
                lambda l: l.move_id == piece).mapped('amount_residual'))
            self.anomalie('litige', _(
                "%(piece)s (%(tiers)s) en litige : %(motif)s. Hors prevision "
                "active.", piece=piece.name,
                tiers=piece.partner_id.display_name,
                motif=piece.tresorerie_litige_motif or ''),
                gravite='info', montant=montant, source=piece)
        lignes -= litiges
        elements = [{
            'cle': l.id,
            'partenaire': l.partner_id.commercial_partner_id.id,
            'montant': -l.amount_residual,
            'echeance': l.date_maturity or l.date,
        } for l in lignes]
        restes, avances = calc.imputer_avances(elements)
        self.avances_fournisseurs = calc.avances_restantes(elements, avances)
        arrieres, nb_arrieres = 0.0, 0
        rubrique_defaut = self.rubriques['DEC-FRS']
        for ligne in lignes:
            reste = restes.get(ligne.id, 0.0)
            if reste < 0.5:
                continue
            piece = ligne.move_id
            echeance = ligne.date_maturity or piece.invoice_date_due or \
                ligne.date
            notes = [_("Reste a payer %(reste)s (echeance initiale "
                       "%(echeance)s).", reste=_fmt(reste),
                       echeance=_jj(echeance))]
            date = self.date_reglement(piece, echeance, reste, notes)
            date, en_retard = self.ramener(date)
            if en_retard:
                arrieres += reste
                nb_arrieres += 1
                notes.append(_("Echu : ramene en semaine 1."))
            partner = ligne.partner_id.commercial_partner_id.with_company(
                self.company)
            rubrique = partner.tresorerie_rubrique_id or rubrique_defaut
            priorite = piece.tresorerie_priorite or \
                partner.tresorerie_priorite
            if not priorite:
                regle = self.priorite_regle(
                    partner, piece.invoice_line_ids.account_id.mapped('code'),
                    reste)
                if regle:
                    priorite = regle.priorite
                    notes.append(_("Priorite %(p)s par la regle « %(r)s ».",
                                   p=priorite.upper(), r=regle.name))
            priorite = priorite or rubrique.priorite
            libelle = piece.name
            if piece.ref:
                libelle = "%s - %s" % (piece.name, piece.ref)
            self.ajouter(date, -reste, rubrique, 'engage', libelle,
                         source=piece, partner=partner, priorite=priorite,
                         hypothese="\n".join(notes), date_echeance=echeance,
                         en_retard=en_retard)
        if nb_arrieres:
            self.anomalie('report', _(
                "%(nb)s echeance(s) fournisseur depassee(s) pour %(montant)s, "
                "presentee(s) en semaine 1.", nb=nb_arrieres,
                montant=_fmt(arrieres)), gravite='info', montant=-arrieres)
        self.inhabituels(lignes.move_id)
        self._signaler_avances(avances, _("Avances et reglements "
                                          "fournisseurs"))

    def inhabituels(self, pieces):
        """Factures fournisseurs ouvertes qui meritent un second regard :
        doublon possible, montant atypique, nouveau fournisseur."""
        pieces = pieces.filtered(
            lambda m: m.move_type in ('in_invoice', 'in_receipt'))
        if not pieces:
            return
        def jour_de(piece):
            return piece.invoice_date or piece.date
        # 1. Doublons : meme fournisseur, meme montant, a moins de 30 jours
        #    d'ecart ou sous la meme reference.
        groupes = defaultdict(list)
        for piece in pieces:
            groupes[(piece.partner_id.commercial_partner_id.id,
                     round(piece.amount_total))].append(piece)
        for (__, montant), groupe in groupes.items():
            groupe.sort(key=lambda m: (jour_de(m), m.id))
            for avant, apres in zip(groupe, groupe[1:]):
                ecart = (jour_de(apres) - jour_de(avant)).days
                meme_ref = avant.ref and apres.ref and \
                    avant.ref.strip().lower() == apres.ref.strip().lower()
                if ecart <= 30 or meme_ref:
                    self.anomalie('inhabituel', _(
                        "Doublon possible : %(a)s et %(b)s (%(tiers)s, "
                        "%(montant)s chacune, %(ecart)s j d'ecart%(ref)s). "
                        "A verifier avant de payer.", a=avant.name,
                        b=apres.name, tiers=apres.partner_id.display_name,
                        montant=_fmt(montant), ecart=ecart,
                        ref=_(", meme reference") if meme_ref else ""),
                        montant=-montant, source=apres)
        # 2. Montant atypique au regard des 12 derniers mois du fournisseur.
        Move = self.env['account.move'].sudo()
        partenaires = pieces.partner_id.commercial_partner_id
        historique = defaultdict(list)
        for move in Move.search([
                ('company_id', '=', self.company.id),
                ('move_type', '=', 'in_invoice'), ('state', '=', 'posted'),
                ('commercial_partner_id', 'in', partenaires.ids),
                ('invoice_date', '>=',
                 self.aujourdhui - timedelta(days=365))]):
            historique[move.commercial_partner_id.id].append(
                (move.id, move.amount_total))
        facteur = self.config.inhabituel_facteur or 3.0
        for piece in pieces:
            montants = sorted(m for mid, m in historique[
                piece.commercial_partner_id.id] if mid != piece.id)
            if len(montants) < 5:
                continue
            milieu = len(montants) // 2
            mediane = montants[milieu] if len(montants) % 2 else \
                (montants[milieu - 1] + montants[milieu]) / 2
            if mediane > 0 and piece.amount_total > facteur * mediane:
                self.anomalie('inhabituel', _(
                    "%(piece)s (%(tiers)s) : %(montant)s, soit %(x)s fois "
                    "la facture habituelle de ce fournisseur (mediane "
                    "%(med)s sur 12 mois).", piece=piece.name,
                    tiers=piece.partner_id.display_name,
                    montant=_fmt(piece.amount_total),
                    x=("%.1f" % (piece.amount_total / mediane)).replace(
                        '.', ','), med=_fmt(mediane)),
                    montant=-piece.amount_total, source=piece)
        # 3. Nouveau fournisseur avec un montant important.
        plancher = self.config.inhabituel_nouveau
        if plancher:
            premieres = dict(Move._read_group(
                [('company_id', '=', self.company.id),
                 ('move_type', '=', 'in_invoice'), ('state', '=', 'posted'),
                 ('commercial_partner_id', 'in', partenaires.ids)],
                ['commercial_partner_id'], ['invoice_date:min']))
            limite = self.aujourdhui - timedelta(days=30)
            for piece in pieces:
                premiere = premieres.get(piece.commercial_partner_id)
                if premiere and premiere >= limite and \
                        piece.amount_total >= plancher:
                    self.anomalie('inhabituel', _(
                        "%(piece)s : %(montant)s pour %(tiers)s, fournisseur "
                        "facture pour la premiere fois le %(date)s. Verifier "
                        "la fiche (coordonnees bancaires) avant de payer.",
                        piece=piece.name, montant=_fmt(piece.amount_total),
                        tiers=piece.partner_id.display_name,
                        date=_jj(premiere)),
                        montant=-piece.amount_total, source=piece)

    def _signaler_avances(self, avances, libelle):
        Partner = self.env['res.partner'].sudo()
        for partner_id, montant in avances.items():
            partner = Partner.browse(partner_id)
            self.anomalie('avance', _(
                "%(libelle)s non lettres de %(tiers)s (%(montant)s) imputes "
                "sur ses echeances les plus anciennes : a lettrer.",
                libelle=libelle, tiers=partner.display_name or _("sans tiers"),
                montant=_fmt(montant)), gravite='info', montant=montant,
                source=partner if partner else None)

    # ------------------------------------------------------------------
    # 6. Commandes fournisseurs confirmees
    # ------------------------------------------------------------------
    def _reste_commande(self, commande):
        """(reste a facturer, deja facture et comptabilise, total) TTC.

        Une ligne dont toutes les receptions sont faites ou annulees (reliquat
        abandonne) n'attend plus que ce qui a ete recu.
        """
        restant = facture = total = 0.0
        for ligne in commande.order_line.filtered(
                lambda l: not l.display_type and l.product_qty > 0):
            ligne_restant, ligne_facture = self._reste_ligne(ligne)
            restant += ligne_restant
            facture += ligne_facture
            total += ligne.price_total * self._taux(commande.currency_id)
        return restant, facture, total

    def _taux(self, devise):
        """Cours d'une devise en monnaie de la societe ; l'euro au taux fixe
        des parametres."""
        monnaie = self.company.currency_id
        if not devise or devise == monnaie:
            return 1.0
        if devise.name == 'EUR' and monnaie.name in ('XOF', 'XAF'):
            return self.config.taux_eur
        return devise._convert(1.0, monnaie, self.company, self.aujourdhui,
                               round=False)

    def _quantites_ligne(self, ligne):
        """(quantite attendue, quantite facturee) d'une ligne de commande."""
        deja = 0.0
        for facture_ligne in ligne.invoice_lines.filtered(
                lambda l: l.parent_state == 'posted'):
            qte = facture_ligne.product_uom_id._compute_quantity(
                facture_ligne.quantity, ligne.product_uom_id) \
                if facture_ligne.product_uom_id and \
                ligne.product_uom_id else facture_ligne.quantity
            signe = -1 if facture_ligne.move_id.move_type == \
                'in_refund' else 1
            deja += signe * qte
        attendu = ligne.product_qty
        mouvements = ligne.move_ids if 'move_ids' in ligne._fields \
            else False
        if mouvements and not mouvements.filtered(
                lambda m: m.state not in ('done', 'cancel')):
            attendu = min(attendu, ligne.qty_received)
        return attendu, deja

    def _reste_ligne(self, ligne):
        """(reste a facturer, deja facture) TTC d'une ligne de commande, en
        monnaie de la societe."""
        attendu, deja = self._quantites_ligne(ligne)
        total = ligne.price_total * self._taux(ligne.order_id.currency_id)
        return (total * max(0.0, attendu - deja) / ligne.product_qty,
                total * min(1.0, deja / ligne.product_qty))

    def commandes(self):
        Commande = self.env['purchase.order'].sudo()
        limite = self.aujourdhui - timedelta(
            days=self.config.jours_commande_max)
        limite_utc = self.utc(limite)
        a_effective = 'effective_date' in Commande._fields
        base = [('company_id', '=', self.company.id),
                ('state', '=', 'purchase')]
        recentes = [('date_order', '>=', limite_utc),
                    ('date_approve', '>=', limite_utc)]
        anciennes = [('date_order', '<', limite_utc),
                     '|', ('date_approve', '=', False),
                     ('date_approve', '<', limite_utc)]
        if a_effective:
            recentes.append(('effective_date', '>=', limite_utc))
            anciennes += ['|', ('effective_date', '=', False),
                          ('effective_date', '<', limite_utc)]
        recentes = ['|'] * (len(recentes) - 1) + recentes

        # Anciennes : hors prevision, signalees. Le statut de facturation
        # suffit a les reperer (approximation sans effet sur le plan).
        noms_anciennes, total_anciennes = [], 0.0
        for commande in Commande.search(
                base + anciennes + [('invoice_status', '!=', 'invoiced')],
                order='date_order'):
            restant = self._reste_commande(commande)[0]
            if restant >= 0.5:
                noms_anciennes.append(commande.name)
                total_anciennes += restant
        if noms_anciennes:
            self.anomalie('commande_ancienne', _(
                "%(nb)s commande(s) confirmee(s) depuis plus de %(jours)s "
                "jours sans facture comptabilisee (%(montant)s) ecartee(s) "
                "de la prevision : a solder ou a relancer. %(liste)s%(suite)s",
                nb=len(noms_anciennes), jours=self.config.jours_commande_max,
                montant=_fmt(total_anciennes),
                liste=", ".join(noms_anciennes[:15]),
                suite=" ..." if len(noms_anciennes) > 15 else ""),
                montant=-total_anciennes)

        rubrique = self.rubriques['DEC-CDE']
        self.commandes_prevues = Commande.browse()
        a_prevoir = []
        for commande in Commande.search(base + recentes):
            restant, facture, total = self._reste_commande(commande)
            if restant < 0.5:
                continue
            self.commandes_prevues |= commande
            effective = commande.effective_date if a_effective else False
            base_date = self.date_locale(effective or commande.date_planned
                                         or commande.date_order)
            terme = commande.payment_term_id or \
                commande.partner_id.with_company(
                    self.company).property_supplier_payment_term_id
            delai = max(terme.line_ids.mapped('nb_days'), default=0) \
                if terme else self.config.delai_paiement_defaut
            a_prevoir.append((base_date + timedelta(days=delai), commande,
                              restant, facture, total, effective, base_date,
                              delai))

        # Les avances fournisseurs non imputees sur des factures sont deja
        # sorties de la tresorerie : elles s'imputent sur les commandes.
        imputees = defaultdict(float)
        for echeance, commande, restant, facture, total, effective, \
                base_date, delai in sorted(a_prevoir, key=lambda x: (
                    x[0], x[1].id)):
            partner = commande.partner_id.commercial_partner_id.with_company(
                self.company)
            avance = min(self.avances_fournisseurs.get(partner.id, 0.0),
                         restant)
            notes = [_(
                "Commande %(cde)s : %(total)s, deja facture et comptabilise "
                "%(fact)s, reste %(reste)s. %(base_lib)s le %(base)s + delai "
                "fournisseur %(delai)s j.", cde=commande.name,
                total=_fmt(total), fact=_fmt(facture), reste=_fmt(restant),
                base_lib=_("Reception") if effective
                else _("Livraison prevue"), base=_jj(base_date),
                delai=delai)]
            if avance:
                self.avances_fournisseurs[partner.id] -= avance
                imputees[partner.id] += avance
                notes.append(_("Avance non lettree deja versee deduite : "
                               "%s.", _fmt(avance)))
            date = self.date_reglement(commande, echeance, restant - avance,
                                       notes)
            date, en_retard = self.ramener(date)
            priorite = commande.tresorerie_priorite or \
                partner.tresorerie_priorite
            if not priorite:
                regle = self.priorite_regle(partner, [], restant - avance)
                if regle:
                    priorite = regle.priorite
                    notes.append(_("Priorite %(p)s par la regle « %(r)s ».",
                                   p=priorite.upper(), r=regle.name))
            self.ajouter(
                date, -(restant - avance), rubrique, 'engage',
                _("%s (reste a facturer)", commande.name), source=commande,
                partner=partner, priorite=priorite or rubrique.priorite,
                date_echeance=echeance, en_retard=en_retard,
                hypothese="\n".join(notes))
        self._signaler_avances(imputees, _(
            "Avances fournisseurs (deduites des commandes)"))
        Partner = self.env['res.partner'].sudo()
        for partner_id, reste in self.avances_fournisseurs.items():
            if reste < 0.5:
                continue
            partner = Partner.browse(partner_id)
            self.anomalie('avance', _(
                "%(tiers)s : %(montant)s verses ou avoirs non lettres, sans "
                "facture ni commande ouverte a imputer. Deja hors de la "
                "tresorerie ; a lettrer.",
                tiers=partner.display_name or _("sans tiers"),
                montant=_fmt(reste)), gravite='info', montant=reste,
                source=partner if partner else None)

    # ------------------------------------------------------------------
    # 7. Demandes d'achat direct autorisees (module avance_achat)
    # ------------------------------------------------------------------
    def achats_directs(self):
        if 'avance.achat' not in self.env:
            return
        demandes = self.env['avance.achat'].sudo().search([
            ('company_id', '=', self.company.id),
            ('state', 'in', ('approved', 'received')),
        ])
        rubrique = self.rubriques['DEC-ADI']
        Ligne = self.env['avance.achat.line'] \
            if 'avance.achat.line' in self.env else None
        par_lignes = Ligne is not None and 'bill_line_ids' in Ligne._fields
        for demande in demandes:
            base = demande.amount_authorized or demande.amount_estimated or \
                demande.amount_total
            if par_lignes:
                # Une facture brouillon n'est pas encore dans les dettes.
                facture = sum(
                    (-1 if l.move_id.move_type == 'in_refund' else 1)
                    * l.price_subtotal
                    for l in demande.line_ids.bill_line_ids
                    if l.parent_state == 'posted')
            else:
                facture = demande.amount_invoiced
            reste = base - facture
            if reste < 0.5:
                continue
            reference = self.date_locale(demande.approve_date) or \
                demande.request_date
            date, en_retard = self.ramener(reference)
            self.ajouter(
                date, -reste, rubrique, 'engage',
                _("%s (achat direct autorise)", demande.name),
                source=demande, en_retard=en_retard,
                hypothese=_("Autorise %(base)s, deja facture et comptabilise "
                            "%(fact)s.", base=_fmt(base), fact=_fmt(facture)))

    # ------------------------------------------------------------------
    # 7 bis. Achats courants par famille : besoin habituel moins ce qui est
    #        deja facture, commande ou autorise sur la meme periode
    # ------------------------------------------------------------------
    def achats_courants(self):
        familles = self.env['tresorerie.achat.famille'].sudo().with_context(
            active_test=True).search([('company_id', '=', self.company.id)])
        self._familles_qui_se_recoupent(familles)
        for famille in familles:
            besoin, detail = famille._estimer(self.aujourdhui)
            if besoin < 0.5:
                self.anomalie('configuration', _(
                    "Achats courants « %(nom)s » : %(detail)s, aucun besoin "
                    "prevu.", nom=famille.name, detail=detail),
                    gravite='info', source=famille)
                continue
            periodes = famille._periodes_a_venir(self.aujourdhui, self.fin)
            couverts = self._achats_couverts(famille, periodes)
            fournisseur = famille._partenaires()
            for debut, fin in periodes:
                facture, commande, direct = couverts[debut]
                # Un avoir sur une livraison passee n'augmente pas le besoin.
                facture = max(0.0, facture)
                deja = facture + commande + direct
                reste = max(0.0, besoin - deja)
                if reste < 0.5:
                    continue
                achat = max(debut, self.aujourdhui)
                date = achat + timedelta(days=famille.delai_paiement)
                self.ajouter(
                    date, -reste, famille.rubrique_id, 'prevu',
                    _("%(nom)s - besoin du %(du)s au %(au)s",
                      nom=famille.name, du=_jj(debut), au=_jj(fin)),
                    source=famille, compte=famille.compte_id,
                    partner=fournisseur if len(fournisseur) == 1 else None,
                    priorite=famille.priorite,
                    hypothese=_(
                        "Besoin habituel %(besoin)s (%(detail)s), deja "
                        "couvert %(deja)s sur la periode (factures "
                        "%(facture)s, commandes %(commande)s, achats directs "
                        "%(direct)s) : reste %(reste)s. Achat du %(du)s au "
                        "%(au)s, paiement %(delai)s jour(s) apres le "
                        "%(achat)s.", besoin=_fmt(besoin), detail=detail,
                        deja=_fmt(deja), facture=_fmt(facture),
                        commande=_fmt(commande), direct=_fmt(direct),
                        reste=_fmt(reste), du=_jj(debut), au=_jj(fin),
                        delai=famille.delai_paiement, achat=_jj(achat)))

    def _familles_qui_se_recoupent(self, familles):
        """Une categorie et un compte peuvent designer les memes achats : une
        ligne prise dans deux familles compterait le besoin deux fois."""
        if self.simulation or len(familles) < 2:
            return
        vues = {}
        for famille in familles:
            for ligne in famille._lignes_observees(self.aujourdhui):
                autre = vues.setdefault(ligne.id, famille)
                if autre != famille:
                    self.anomalie('configuration', _(
                        "Achats courants : « %(une)s » et « %(autre)s » "
                        "comptent les memes achats (ex. %(piece)s), le "
                        "besoin est compte deux fois.", une=autre.name,
                        autre=famille.name, piece=ligne.move_id.name),
                        source=famille)
                    break

    def _achats_couverts(self, famille, periodes):
        """{debut: [factures, commandes, achats directs]} deja engages sur
        chaque periode. Seules les pieces que le plan compte deja couvrent
        le besoin (une commande abandonnee ne couvre rien)."""
        couverts = {debut: [0.0, 0.0, 0.0] for debut, __ in periodes}
        premiere = periodes[0][0]

        def periode_de(jour):
            return famille._periode_de(max(jour, premiere))[0]

        for ligne in famille._lignes_facturees(premiere, periodes[-1][1]):
            debut = periode_de(famille._jour_achat(ligne))
            couverts[debut][0] += famille._montant_facture(ligne)
        categories = famille._categories()
        for commande in self.commandes_prevues:
            for ligne in commande.order_line:
                if ligne.display_type or ligne.product_qty <= 0 or \
                        not famille._article_convient(
                            ligne.product_id, commande.partner_id,
                            categories):
                    continue
                jour = self.date_locale(ligne.date_planned
                                        or commande.date_order)
                debut = periode_de(jour)
                if debut not in couverts:
                    continue
                if jour < premiere:
                    # En retard : seul ce qui reste a livrer couvre la
                    # periode en cours ; ce qui est recu repondait au besoin
                    # d'une periode passee.
                    attendu, facturee = self._quantites_ligne(ligne)
                    couverts[debut][1] += ligne.price_total * self._taux(
                        commande.currency_id) * max(0.0, attendu - max(
                            ligne.qty_received, facturee)) / ligne.product_qty
                else:
                    couverts[debut][1] += self._reste_ligne(ligne)[0]
        if 'avance.achat.line' in self.env:
            for ligne in self.env['avance.achat.line'].sudo().search([
                    ('company_id', '=', self.company.id),
                    ('avance_id.state', 'in', ('approved', 'received'))]):
                jour = ligne.purchase_date or self.date_locale(
                    ligne.avance_id.approve_date) or \
                    ligne.avance_id.request_date
                if not famille._article_convient(
                        ligne.product_id, ligne.partner_id, categories) or \
                        not jour or (jour < premiere and (
                            ligne.purchase_date
                            or ligne.qty_received >= ligne.quantity)):
                    continue  # deja achete : besoin d'une periode passee
                debut = periode_de(jour)
                if debut in couverts:
                    # Comme pour les achats directs : une facture brouillon
                    # n'est pas encore comptee dans les factures.
                    facture = sum(
                        (-1 if l.move_id.move_type == 'in_refund' else 1)
                        * l.price_subtotal for l in ligne.bill_line_ids
                        if l.parent_state == 'posted')
                    couverts[debut][2] += max(
                        0.0, ligne.price_subtotal - facture)
        return couverts

    # ------------------------------------------------------------------
    # 8. Depenses recurrentes
    # ------------------------------------------------------------------
    def recurrents(self):
        modeles = self.env['tresorerie.recurrent'].sudo().search(
            [('company_id', '=', self.company.id)])
        remplacees = 0
        for modele in modeles:
            ecriture = modele.remplacement == 'ecriture'
            comptes = ", ".join(modele.compte_dette_ids.mapped('code'))
            constatees = []
            for debut, fin, echeance in modele._periodes(self.aujourdhui,
                                                         self.fin):
                if ecriture:
                    dette = modele._dette_de_la_periode(debut, fin)
                    if dette >= 0.5:
                        remplacees += 1
                        constatees.append((debut, echeance, dette))
                        continue
                    manque = _("aucune dette comptabilisee sur %s sur la "
                               "periode.", comptes)
                elif modele._facture_de_la_periode(debut, fin):
                    remplacees += 1
                    continue
                else:
                    manque = _("aucune facture de %s comptabilisee sur la "
                               "periode.", modele.partner_id.display_name)
                date, en_retard = self.ramener(echeance)
                self.ajouter(
                    date, -modele.montant, modele.rubrique_id, 'prevu',
                    _("%(nom)s - periode du %(debut)s", nom=modele.name,
                      debut=debut.strftime('%m/%Y')),
                    source=modele, partner=modele.partner_id,
                    compte=modele.compte_id, priorite=modele.priorite,
                    date_echeance=echeance, en_retard=en_retard,
                    hypothese=_(
                        "Estimation %(montant)s, periode du %(debut)s au "
                        "%(fin)s : %(manque)s%(retard)s",
                        montant=_fmt(modele.montant), debut=_jj(debut),
                        fin=_jj(fin), manque=manque,
                        retard=_(" Echeance depassee : piece attendue.")
                        if en_retard else ""))
            if ecriture:
                self._reste_du(modele, comptes, constatees)
        if remplacees:
            self.hypotheses.append(_(
                "%s estimation(s) recurrente(s) remplacee(s) par la facture "
                "ou l'ecriture reelle de la periode.", remplacees))

    def _reste_du(self, modele, comptes, constatees):
        """Reste du sur les comptes de dette d'une depense recurrente.

        Il se lit sur le solde des comptes (lettrables ou non) et s'impute
        des periodes les plus recentes vers les plus anciennes : un reglement
        solde d'abord la dette la plus ancienne. Ce qui depasse les dettes
        constatees sur les periodes du plan est un arriere, presente en
        semaine 1.
        """
        AML = self.env['account.move.line'].sudo()
        [(solde,)] = AML._read_group([
            ('company_id', '=', self.company.id),
            ('parent_state', '=', 'posted'),
            ('account_id', 'in', modele.compte_dette_ids.ids),
        ], aggregates=['balance:sum'])
        reste = -(solde or 0.0)
        if reste <= -0.5:
            self.anomalie('avance', _(
                "%(nom)s : solde debiteur de %(montant)s sur %(comptes)s "
                "(reglement d'avance, ou ecriture de dette manquante).",
                nom=modele.name, montant=_fmt(-reste), comptes=comptes),
                gravite='info', montant=-reste, source=modele)
            return
        commun = dict(source=modele, partner=modele.partner_id,
                      compte=modele.compte_id, priorite=modele.priorite)
        for debut, echeance, dette in reversed(constatees):
            part = min(reste, dette)
            if part < 0.5:
                break
            reste -= part
            date, en_retard = self.ramener(echeance)
            self.ajouter(
                date, -part, modele.rubrique_id, 'engage',
                _("%(nom)s - periode du %(debut)s (comptabilise)",
                  nom=modele.name, debut=debut.strftime('%m/%Y')),
                date_echeance=echeance, en_retard=en_retard,
                hypothese=_(
                    "Dette comptabilisee %(dette)s sur %(comptes)s, reste a "
                    "regler %(part)s (solde des comptes).%(retard)s",
                    dette=_fmt(dette), comptes=comptes, part=_fmt(part),
                    retard=_(" Echeance depassee : ramene en semaine 1.")
                    if en_retard else ""), **commun)
        if reste >= 0.5:
            self.ajouter(
                self.aujourdhui, -reste, modele.rubrique_id, 'engage',
                _("%s - reste du des periodes anterieures", modele.name),
                en_retard=True,
                hypothese=_(
                    "Solde de %(comptes)s non regle au titre de periodes "
                    "anterieures au plan : %(reste)s, presente en semaine 1.",
                    comptes=comptes, reste=_fmt(reste)), **commun)
            self.anomalie('report', _(
                "%(nom)s : %(reste)s restent dus sur %(comptes)s au titre de "
                "periodes anterieures, presentes en semaine 1.",
                nom=modele.name, reste=_fmt(reste), comptes=comptes),
                gravite='info', montant=-reste, source=modele)

    # ------------------------------------------------------------------
    # 9. Saisies exceptionnelles validees
    # ------------------------------------------------------------------
    def saisies(self):
        saisies = self.env['tresorerie.saisie'].sudo().search([
            ('company_id', '=', self.company.id),
            ('state', '=', 'validee'),
        ])
        for saisie in saisies:
            if saisie._remplacee():
                continue
            date, en_retard = self.ramener(saisie.date)
            if en_retard:
                self.anomalie('saisie', _(
                    "Saisie « %(nom)s » du %(date)s validee mais pas encore "
                    "rapprochee de sa piece : ramenee a aujourd'hui.",
                    nom=saisie.name, date=_jj(saisie.date)),
                    montant=saisie.montant, source=saisie)
            montant = saisie.montant if saisie.sens == 'entree' \
                else -saisie.montant
            self.ajouter(
                date, montant, saisie.rubrique_id, 'prevu', saisie.name,
                source=saisie, partner=saisie.partner_id,
                compte=saisie.compte_id, priorite=saisie.priorite,
                date_echeance=saisie.date, en_retard=en_retard,
                hypothese=_("Saisie de %(auteur)s validee par %(valideur)s "
                            "le %(date)s.", auteur=saisie.auteur_id.name,
                            valideur=saisie.valide_par_id.name,
                            date=_jj(saisie.valide_le.date())
                            if saisie.valide_le else ''))

    # ------------------------------------------------------------------
    # 10. Tableau : 14 jours, 13 semaines, premiere date de tension
    # ------------------------------------------------------------------
    def periodes(self):
        config = self.config
        dans_solde = sum(f['montant'] for f in self.flux if f['dans_solde'])
        solde_debut = self.tresorerie - dans_solde
        par_jour = defaultdict(lambda: defaultdict(float))
        for flux in self.flux:
            cumul = par_jour[flux['date']]
            if flux['montant'] > 0:
                cumul['enc'] += flux['montant']
            else:
                cumul['dec'] += -flux['montant']
                cumul[flux['priorite'] or 'p2'] += -flux['montant']

        comptes = self.comptes

        def plafond_au(jour):
            return sum(l.plafond for l in comptes.ligne_credit_ids
                       if l._en_vigueur(jour))

        def nouvelle_periode(type_periode, debut, fin, libelle, initial):
            return {
                'type': type_periode, 'date_debut': debut, 'date_fin': fin,
                'libelle': libelle, 'solde_initial': initial,
                'encaissements': 0.0, 'decaissements': 0.0,
                'decaissements_p1': 0.0, 'decaissements_p2': 0.0,
                'decaissements_p3': 0.0,
            }

        def cumuler(periode, cumul, solde):
            periode['encaissements'] += cumul.get('enc', 0.0)
            periode['decaissements'] += cumul.get('dec', 0.0)
            for p in ('p1', 'p2', 'p3'):
                periode['decaissements_' + p] += cumul.get(p, 0.0)
            periode['solde_final'] = solde

        jours, semaines, mois = [], [], []
        solde = solde_debut
        tension_date, tension_motif = False, False
        sous_seuil_date, seuil_tension = False, 0.0
        semaine = periode_mois = None
        jour = self.d0
        while jour <= self.fin:
            seuil = config.seuil_au(jour)
            cumul = par_jour.get(jour, {})
            initial = solde
            solde = initial + cumul.get('enc', 0.0) - cumul.get('dec', 0.0)
            if solde < 0 and not tension_date:
                tension_date = jour
                tension_motif = _("Solde projete de %(solde)s le %(date)s.",
                                  solde=_fmt(solde), date=_jj(jour))
            if solde < seuil and not sous_seuil_date:
                sous_seuil_date, seuil_tension = jour, seuil
            if jour <= self.fin_detail:
                alerte = solde < 0
                jours.append(dict(
                    nouvelle_periode(
                        'jour', jour, jour, "%s %s" % (
                            JOURS_COURTS[jour.weekday()],
                            jour.strftime('%d/%m')), initial),
                    statut_jour=self.statuts.get(jour, 'a_prevoir'),
                    encaissements=cumul.get('enc', 0.0),
                    decaissements=cumul.get('dec', 0.0),
                    decaissements_p1=cumul.get('p1', 0.0),
                    decaissements_p2=cumul.get('p2', 0.0),
                    decaissements_p3=cumul.get('p3', 0.0),
                    solde_final=solde, seuil=seuil, marge=solde - seuil,
                    capacite=solde + plafond_au(jour), alerte=alerte,
                    alerte_motif=_("Solde journalier negatif")
                    if alerte else False))
                if alerte:
                    self.anomalie('solde_negatif', _(
                        "Solde de fin de journee negatif le %(date)s : "
                        "%(solde)s.", date=_jj(jour), solde=_fmt(solde)),
                        gravite='bloquant', montant=solde, date=jour)
            if jour.weekday() == 0:
                semaine = nouvelle_periode(
                    'semaine', jour, jour + timedelta(days=6),
                    _("S%(num)s - du %(du)s au %(au)s",
                      num=jour.isocalendar()[1], du=jour.strftime('%d/%m'),
                      au=(jour + timedelta(days=6)).strftime('%d/%m')),
                    initial)
                semaines.append(semaine)
            cumuler(semaine, cumul, solde)
            if periode_mois is None or jour.month != \
                    periode_mois['date_debut'].month:
                periode_mois = nouvelle_periode(
                    'mois', jour, jour, "%s %s" % (MOIS[jour.month - 1],
                                                   jour.year), initial)
                mois.append(periode_mois)
            periode_mois['date_fin'] = jour
            cumuler(periode_mois, cumul, solde)
            jour += timedelta(days=1)

        for periode in semaines + mois:
            seuil = config.seuil_au(periode['date_fin'])
            periode['seuil'] = seuil
            periode['marge'] = periode['solde_final'] - seuil
            periode['capacite'] = periode['solde_final'] + plafond_au(
                periode['date_fin'])
            periode['alerte'] = periode['solde_final'] < seuil
            periode['alerte_motif'] = _("Sous le seuil d'alerte") \
                if periode['alerte'] else False
            if periode['alerte'] and periode['type'] == 'semaine':
                self.anomalie('sous_seuil', _(
                    "%(semaine)s : solde de fin de semaine %(solde)s, sous le "
                    "seuil de %(seuil)s.", semaine=periode['libelle'],
                    solde=_fmt(periode['solde_final']), seuil=_fmt(seuil)),
                    montant=periode['solde_final'],
                    date=periode['date_fin'])
        if not tension_date and sous_seuil_date:
            tension_date = sous_seuil_date
            tension_motif = _("Solde sous le seuil d'alerte (%(seuil)s) a "
                              "partir du %(date)s.", seuil=_fmt(seuil_tension),
                              date=_jj(sous_seuil_date))
        return {
            'solde_debut': solde_debut,
            'solde_fin': solde,
            'jours': jours,
            'semaines': semaines,
            'mois': mois,
            'tension_date': tension_date,
            'tension_motif': tension_motif,
        }

    def texte_hypotheses(self):
        config = self.config
        regles = [
            _("Calcul du %(date)s : tresorerie de l'instant (disponible des "
              "comptes retenus + fonds en transit de moins de %(jours)s "
              "jours) = %(tresorerie)s.", date=_jj(self.aujourdhui),
              jours=config.jours_transit_max,
              tresorerie=_fmt(self.tresorerie)),
            _("Cheques et virements emis : deduits du disponible des leur "
              "emission, une seule fois."),
            _("Factures fournisseurs : reste a payer seul, avances non "
              "lettrees imputees, litiges hors prevision, echeances "
              "depassees presentees en semaine 1 sauf report valide."),
            _("Commandes : part non encore facturee et comptabilisee ; "
              "commandes de plus de %s jours sans facture ecartees.",
              config.jours_commande_max),
            _("Creances clients echues : %s.",
              dict(config._fields['creances_echues'].selection).get(
                  config.creances_echues)),
            _("Horizon : %(nb)s semaines, du %(du)s au %(au)s.",
              nb=self.nb_semaines, du=_jj(self.d0), au=_jj(self.fin)),
            _("Seuil d'alerte : %(seuil)s%(etat)s.",
              seuil=_fmt(config.seuil_alerte),
              etat="" if config.seuil_confirme
              else _(" (a confirmer par la direction)")),
        ] + [
            _("Seuil de %(montant)s du %(du)s au %(au)s (%(motif)s).",
              montant=_fmt(p.montant), du=_jj(p.date_debut),
              au=_jj(p.date_fin), motif=p.name)
            for p in config.seuil_periode_ids
            if p.date_fin >= self.d0 and p.date_debut <= self.fin
        ] + [
            _("Lignes de credit : seules les lignes confirmees et en "
              "vigueur augmentent la capacite ; une autorisation de "
              "decouvert n'est jamais un encaissement."),
        ] + self.hypotheses
        return Markup("<ul>%s</ul>") % Markup("").join(
            Markup("<li>%s</li>") % escape(r) for r in regles)


class TresoreriePlanMoteur(models.Model):
    _inherit = 'tresorerie.plan'

    def _calculer(self):
        for plan in self:
            plan._calculer_un()
        return True

    def _calculer_un(self):
        self.ensure_one()
        plan = self.sudo().with_company(self.company_id)
        calcul = _Calcul(plan.with_context(tresorerie_simulation=False))
        tableau = calcul.executer()
        calcul.imprevus()
        avant = plan._etat_alertes()
        plan.flux_ids.unlink()
        plan.semaine_ids.unlink()
        plan.jour_ids.unlink()
        plan.mois_ids.unlink()
        plan.compte_ids.unlink()
        plan.anomalie_ids.unlink()
        flux = []
        for valeurs in calcul.flux:
            valeurs = {k: v for k, v in valeurs.items()
                       if not k.startswith('_')}
            valeurs['plan_id'] = plan.id
            flux.append(valeurs)
        self.env['tresorerie.flux'].sudo().create(flux)
        gravites = {'bloquant': 0, 'attention': 1, 'info': 2}
        anomalies = sorted(calcul.anomalies,
                           key=lambda a: gravites[a['gravite']])
        vals = {
            'name': _("Plan courant au %s",
                      calcul.aujourdhui.strftime('%d/%m/%Y')),
            'date_ref': calcul.aujourdhui,
            'date_debut': calcul.d0,
            'date_fin': calcul.fin,
            'nb_semaines': calcul.nb_semaines,
            'date_calcul': fields.Datetime.now(),
            'calcule_par_id': self.env.user.id,
            'seuil_alerte': calcul.config.seuil_alerte,
            'seuil_confirme': calcul.config.seuil_confirme,
            'tresorerie_actuelle': calcul.tresorerie,
            'plafond_total': calcul.plafond,
            'capacite_actuelle': calcul.tresorerie + calcul.plafond,
            'solde_debut': tableau['solde_debut'],
            'solde_fin': tableau['solde_fin'],
            'tension_date': tableau['tension_date'],
            'tension_motif': tableau['tension_motif'],
            'hypotheses': calcul.texte_hypotheses(),
            'semaine_ids': [(0, 0, v) for v in tableau['semaines']],
            'jour_ids': [(0, 0, v) for v in tableau['jours']],
            'mois_ids': [(0, 0, v) for v in tableau['mois']],
            'compte_ids': [(0, 0, v) for v in calcul.lignes_comptes],
            'anomalie_ids': [(0, 0, dict(a, sequence=i))
                             for i, a in enumerate(anomalies)],
        }
        # La note du RAF commente une semaine : elle s'efface quand le plan
        # passe a la suivante (la version figee du lundi la conserve).
        if plan.note_semaine_du and plan.note_semaine_du != calcul.d0:
            vals.update(note_semaine=False, note_semaine_du=False,
                        note_par_id=False)
        plan.write(vals)
        plan._apres_calcul(avant)
        return True

    def _simuler(self, simulation):
        """Recalcule le plan avec des hypotheses (reglements deplaces, flux
        retires, ajoutes ou corriges) sans rien enregistrer. Renvoie la
        synthese : tension, point bas, solde final, jours negatifs et soldes
        de fin de semaine."""
        self.ensure_one()
        plan = self.sudo().with_company(self.company_id).with_context(
            tresorerie_simulation=simulation or {})
        calcul = _Calcul(plan)
        tableau = calcul.executer()
        return self._resume_tableau(tableau)

    @api.model
    def _resume_tableau(self, tableau):
        semaines = tableau['semaines']
        point_bas = min(semaines, key=lambda s: s['solde_final']) \
            if semaines else None
        return {
            'tension_date': tableau['tension_date'],
            'tension_motif': tableau['tension_motif'],
            'solde_fin': tableau['solde_fin'],
            'point_bas': point_bas['solde_final'] if point_bas else 0.0,
            'point_bas_au': point_bas['date_fin'] if point_bas else False,
            'jours_negatifs': len([j for j in tableau['jours']
                                   if j['solde_final'] < 0]),
            'semaines_alerte': len([s for s in semaines if s['alerte']]),
            'semaines': [(s['date_debut'], s['solde_final'], s['seuil'])
                         for s in semaines],
        }
