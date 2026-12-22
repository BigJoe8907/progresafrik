# -*- coding: utf-8 -*-
"""Paiements sans prevision, ou nettement superieurs a la prevision.

La meme comparaison sert deux fois :

* chaque jour, les paiements de la semaine en cours sont rapproches de la
  version figee du lundi ; un paiement absent de cette version, ou qui la
  depasse de plus de X %, devient une alerte du plan (activite et message
  au RAF et a la direction) ;
* dans l'analyse des ecarts, les depenses sans prevision de la periode sont
  isolees une par une.

A quelle prevision se rattache un paiement, dans l'ordre :

1. la depense ponctuelle (saisie exceptionnelle, achat direct autorise)
   dont il regle la piece, ou dont ce tiers est le vendeur prevu ;
2. ce que la version prevoyait pour ce tiers : ses echeances de la periode,
   celles que le paiement solde en avance, puis le besoin des familles
   d'achat dont il est un fournisseur habituel ;
3. une depense ponctuelle sans tiers du meme montant ;
4. ce qui etait prevu par rubrique sans tiers (paie, impots, frais), ou
   pour le tiers d'une depense recurrente que personne n'a paye.

Ni les virements entre comptes, ni les lignes de releve encore a identifier
ne sont des depenses : ces dernieres sont comparees une fois rapprochees."""
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.tools import SQL


def refs_des_flux(flux):
    """{flux.id: "modele,id"} lu en base, en une requete : lire le champ
    Reference verifierait l'existence de chaque piece une par une. A
    l'appelant de verifier l'existence, par lots."""
    refs = {}
    reels = []
    for ligne in flux:
        if isinstance(ligne.id, int):
            reels.append(ligne.id)
        elif ligne.source_ref:
            refs[ligne.id] = '%s,%s' % (ligne.source_ref._name,
                                        ligne.source_ref.id)
    if reels:
        flux.env['tresorerie.flux'].flush_model(['source_ref'])
        refs.update(flux.env.execute_query(SQL(
            "SELECT id, source_ref FROM tresorerie_flux WHERE id IN %s",
            tuple(reels))))
    return {ident: ref for ident, ref in refs.items() if ref}


def _pieces_reglees(env, sorties):
    """{"account.move,id" du reglement: {"modele,id" des pieces soldees}} :
    factures lettrees avec le reglement, leurs commandes, leurs demandes
    d'achat direct et les saisies exceptionnelles qui y sont rattachees."""
    Move = env['account.move'].sudo()
    Saisie = env['tresorerie.saisie'].sudo()
    par_achat_direct = 'avance_line_id' in env['account.move.line']._fields
    reglees = {}
    for ref in {m['source_ref'] for m in sorties if m['source_ref']}:
        modele, ident = ref.split(',')
        if modele != 'account.move':
            continue
        reglement = Move.browse(int(ident)).exists()
        factures = reglement.line_ids.matched_credit_ids.credit_move_id \
            .move_id - reglement
        commandes = factures.invoice_line_ids.purchase_line_id.order_id
        pieces = {'account.move,%s' % f.id for f in factures}
        pieces |= {'purchase.order,%s' % c.id for c in commandes}
        if par_achat_direct:
            pieces |= {'avance.achat,%s' % a.id for a in
                       factures.invoice_line_ids.avance_line_id.avance_id}
        pieces |= {'tresorerie.saisie,%s' % s.id for s in Saisie.search([
            '|', ('piece_id', 'in', (factures | reglement).ids),
            ('commande_id', 'in', commandes.ids)])}
        reglees[ref] = pieces
    return reglees


def _attendu(previsions, soldees=()):
    """Montant attendu sur la periode : les echeances de la periode et
    celles que le paiement solde en avance. S'il n'y en a aucune, le
    paiement est en avance sur les pieces deja connues et sur la prochaine
    echeance de chaque estimation (un loyer paye le 30 pour le 5, pas les
    trois loyers de l'horizon)."""
    retenues = [p for p in previsions if p['dedans'] or p['ref'] in soldees]
    if not retenues:
        prochaines = {}
        for p in previsions:
            if p['engage']:
                retenues.append(p)
            elif p['ref'] not in prochaines or \
                    p['date'] < prochaines[p['ref']]['date']:
                prochaines[p['ref']] = p
        retenues += prochaines.values()
    return sum(p['montant'] for p in retenues)


def comparer_realise(version, mouvements, debut, fin, tolerance, minimum):
    """Compare des sorties realisees (dictionnaires du moteur) a la version
    figee ``version``. Renvoie les depenses sans prevision (une par
    mouvement) et les depassements (un par tiers, rubrique ou depense
    ponctuelle)."""
    env = version.env
    sorties = [m for m in mouvements
               if m['montant'] < 0 and debut <= m['date'] <= fin
               and not m.get('_virement') and not m.get('_a_identifier')]
    if not sorties:
        return []
    flux_version = version.sudo().flux_ids
    refs = refs_des_flux(flux_version)
    refs_sorties = {m['source_ref'] for m in sorties}
    connus = set()                      # deja passes dans la version
    par_tiers = defaultdict(list)
    par_rubrique = defaultdict(list)    # prevu sans tiers
    recurrents = []                     # recurrent d'un tiers
    ponctuelles = []                    # saisie, achat direct sans tiers
    besoin_famille = defaultdict(float)
    for flux in flux_version:
        ref = refs.get(flux.id) or ''
        if ref in refs_sorties or flux.etat == 'realise' or flux.dans_solde:
            connus.add(ref)
            continue
        if flux.sens != 'sortie':
            continue
        modele = ref.split(',')[0]
        dedans = debut <= flux.date <= fin
        if modele == 'tresorerie.achat.famille':
            if dedans:
                besoin_famille[int(ref.split(',')[1])] += flux.decaissement
            continue
        prevision = {
            'ref': ref, 'montant': flux.decaissement, 'date': flux.date,
            'dedans': dedans, 'engage': flux.etat == 'engage',
            'rubrique_id': flux.rubrique_id.id,
            'tiers': flux.partner_id.commercial_partner_id.id}
        if prevision['tiers']:
            par_tiers[prevision['tiers']].append(prevision)
            if modele == 'tresorerie.recurrent':
                recurrents.append(prevision)
        elif modele in ('tresorerie.saisie', 'avance.achat'):
            ponctuelles.append(prevision)
        else:
            par_rubrique[flux.rubrique_id.id].append(prevision)
    # Fournisseurs prevus sur les demandes d'achat direct.
    vendeurs = {}
    demandes = [int(p['ref'].split(',')[1]) for p in ponctuelles
                if p['ref'].startswith('avance.achat,')]
    if demandes and 'avance.achat' in env:
        for demande in env['avance.achat'].sudo().browse(demandes).exists():
            vendeurs['avance.achat,%s' % demande.id] = set(
                demande.line_ids.partner_id.commercial_partner_id.ids)
    payes = {m['partner_id'] for m in sorties}
    for prevision in recurrents:
        if prevision['tiers'] not in payes:
            par_rubrique[prevision['rubrique_id']].append(prevision)
    familles_du_tiers = defaultdict(list)
    if besoin_famille:
        for famille in env['tresorerie.achat.famille'].sudo().browse(
                list(besoin_famille)).exists():
            for partner in famille._fournisseurs():
                familles_du_tiers[partner.id].append(famille.id)

    marge = 1 + tolerance / 100.0
    reglees = _pieces_reglees(env, sorties)
    groupes = defaultdict(list)
    for mvt in sorted(sorties, key=lambda m: m['montant']):
        if mvt['source_ref'] in connus:
            continue
        montant, tiers = -mvt['montant'], mvt['partner_id']
        soldees = reglees.get(mvt['source_ref'], ())
        liee = next((p for p in ponctuelles if p['ref'] in soldees), None)
        if not liee and tiers not in par_tiers:
            # Reglement pas encore lettre avec sa facture.
            liee = next((p for p in ponctuelles
                         if tiers in vendeurs.get(p['ref'], ())), None)
        if liee:
            groupes['p', liee['ref']].append(mvt)
            continue
        connu = tiers and (tiers in par_tiers or tiers in familles_du_tiers)
        total = sum(p['montant'] for p in par_tiers.get(tiers, ())) + sum(
            besoin_famille[f] for f in familles_du_tiers.get(tiers, ()))
        if not connu or montant > total * marge:
            jumelle = next((
                p for p in ponctuelles if ('p', p['ref']) not in groupes
                and abs(p['montant'] - montant) <= max(
                    1.0, p['montant'] * tolerance / 100.0)), None)
            if jumelle:
                groupes['p', jumelle['ref']].append(mvt)
                continue
        if connu:
            groupes['t', tiers].append(mvt)
        elif not tiers or mvt['rubrique_id'] in par_rubrique:
            groupes['r', mvt['rubrique_id']].append(mvt)
        else:
            groupes['t', tiers].append(mvt)

    constats = []
    for (nature, ident), mvts in groupes.items():
        regle = -sum(m['montant'] for m in mvts)
        soldees = set().union(*(reglees.get(m['source_ref'], ())
                                for m in mvts))
        if nature == 'p':
            prevu = sum(p['montant'] for p in ponctuelles
                        if p['ref'] == ident)
        elif nature == 'r':
            prevu = _attendu(par_rubrique.get(ident, ()))
        else:
            prevu = _attendu(par_tiers.get(ident, ()), soldees)
            for famille in familles_du_tiers.get(ident, ()):
                pris = min(max(regle - prevu, 0.0), besoin_famille[famille])
                besoin_famille[famille] -= pris
                prevu += pris
        if prevu < 0.5:
            for m in mvts:
                if -m['montant'] >= minimum:
                    constats.append(dict(_constat(m), type='imprevu',
                                         montant=-m['montant'], prevu=0.0))
        elif regle > prevu * marge and regle >= minimum:
            dernier = max(mvts, key=lambda m: m['date'])
            constats.append(dict(_constat(dernier), type='depassement',
                                 montant=regle, prevu=prevu))
    constats.sort(key=lambda c: (c['type'] != 'imprevu', -c['montant']))
    return constats


def _constat(mvt):
    return {'date': mvt['date'], 'partner_id': mvt['partner_id'],
            'rubrique_id': mvt['rubrique_id'], 'libelle': mvt['libelle'],
            'source_ref': mvt['source_ref']}


class TresorerieEcartImprevu(models.Model):
    _name = 'tresorerie.ecart.imprevu'
    _description = "Depense sans prevision ou au-dela de la prevision"
    _order = 'type desc, montant desc, id'

    ecart_id = fields.Many2one('tresorerie.ecart', string="Analyse",
                               required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='ecart_id.company_id', store=True)
    currency_id = fields.Many2one(related='ecart_id.currency_id')
    type = fields.Selection(
        [('imprevu', "Sans prevision"),
         ('depassement', "Au-dela de la prevision")],
        string="Constat", required=True, readonly=True)
    date = fields.Date(string="Date", readonly=True)
    partner_id = fields.Many2one('res.partner', string="Tiers",
                                 readonly=True)
    rubrique_id = fields.Many2one('tresorerie.rubrique', string="Rubrique",
                                  readonly=True, ondelete='restrict')
    libelle = fields.Char(string="Piece", readonly=True)
    montant = fields.Monetary(string="Paye", readonly=True)
    prevu = fields.Monetary(string="Prevu", readonly=True)
    depassement_pct = fields.Float(string="Depassement %", readonly=True,
                                   digits=(16, 1),
                                   compute='_compute_depassement',
                                   store=True)
    source_ref = fields.Reference(
        selection=lambda self: self.env['tresorerie.flux']
        ._selection_source(), string="Mouvement", readonly=True)
    commentaire = fields.Text(string="Explication")

    @api.depends('montant', 'prevu')
    def _compute_depassement(self):
        for ligne in self:
            ligne.depassement_pct = (
                (ligne.montant - ligne.prevu) / ligne.prevu * 100.0
                if ligne.prevu else 0.0)

    def action_ouvrir_piece(self):
        self.ensure_one()
        if not self.source_ref:
            return False
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.source_ref._name,
            'res_id': self.source_ref.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
        }

    def write(self, vals):
        from .tresorerie_ecart import verifier_ecriture_commentaire
        verifier_ecriture_commentaire(self, vals, {'commentaire'})
        return super().write(vals)


class TresorerieConfigImprevus(models.Model):
    _inherit = 'tresorerie.config'

    depassement_pct = fields.Float(
        string="Paiement superieur a la prevision (%)", default=10.0,
        tracking=True,
        help="Alerte quand les paiements a un tiers depassent de plus de ce "
             "pourcentage ce que la version du lundi prevoyait.")
    imprevu_montant = fields.Monetary(
        string="Paiement signale a partir de", default=100000.0,
        tracking=True,
        help="En dessous, un paiement imprevu (petite caisse...) n'est ni "
             "alerte ni liste dans l'analyse des ecarts. Zero : tous.")
