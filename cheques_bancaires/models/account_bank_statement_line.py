# -*- coding: utf-8 -*-
"""Rapprochement des lignes de releve par numero de cheque.

En 19.0, un modele de rapprochement (`account.reconcile.model`) ne sait plus
retrouver une piece : il ne pose qu'une contrepartie a partir du libelle, du
montant, du journal ou du partenaire. Le rapprochement par numero de cheque
est donc fait ici, en trois temps :

1. retrouver le cheque du registre qui porte ce numero ;
2. retrouver l'ecriture ouverte du paiement correspondant ;
3. ne lettrer automatiquement que si le montant correspond au centime pres.

Un ecart de montant n'est jamais absorbe en silence : le cheque est
rattache, la ligne reste ouverte, et le comptable tranche dans l'ecran de
rapprochement.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# La reconnaissance du numero dans un libelle bancaire appartient au module
# de lecture des releves : on la reutilise plutot que d'en tenir une copie.
from odoo.addons.releve_bancaire_ia.models.releve_import import (
    numero_cheque_du_texte,
)

_logger = logging.getLogger(__name__)

# Longueur maximale envisagee pour un numero de cheque complete de zeros.
LARGEUR_MAX_NUMERO = 12


class AccountBankStatementLine(models.Model):
    _inherit = 'account.bank.statement.line'

    numero_cheque = fields.Char(
        string="N° de cheque", index='btree_not_null', copy=False,
        help="Colonne « cheque » du releve bancaire. Sert de cle de "
             "rapprochement avec le registre des cheques.")
    cheque_id = fields.Many2one(
        'cheque.bancaire', string="Cheque", copy=False,
        index='btree_not_null', ondelete='set null')

    # ------------------------------------------------------------------ saisie
    @api.onchange('numero_cheque')
    def _onchange_numero_cheque(self):
        """Propose le cheque et son tiers des la saisie du numero."""
        for ligne in self.filtered('numero_cheque'):
            cheque = ligne._chercher_cheque()
            if cheque:
                ligne.cheque_id = cheque
                if not ligne.partner_id and cheque.partner_id:
                    ligne.partner_id = cheque.partner_id

    # ------------------------------------------------------------------ recherche
    def _numero_cheque_effectif(self):
        """Numero de la colonne dediee, a defaut celui lu dans le libelle."""
        self.ensure_one()
        if self.numero_cheque:
            return self.numero_cheque.strip()
        return numero_cheque_du_texte(self.payment_ref, self.ref)

    @api.model
    def _variantes_numero(self, numero):
        """Numeros equivalents au zero de tete pres.

        Les releves impriment rarement le numero avec le meme remplissage que
        le carnet : 0000123 d'un cote, 123 de l'autre.
        """
        nu = (numero or '').strip().lstrip('0') or '0'
        return [numero.strip()] + [
            nu.zfill(largeur)
            for largeur in range(len(nu), LARGEUR_MAX_NUMERO + 1)
        ]

    def _chercher_cheque(self):
        """Cheque du registre correspondant a cette ligne de releve."""
        self.ensure_one()
        numero = self._numero_cheque_effectif()
        if not numero:
            return self.env['cheque.bancaire']

        # Un debit solde un cheque que nous avons emis, un credit encaisse un
        # cheque recu d'un client.
        sens = 'emis' if self.amount < 0 else 'recu'
        domaine = [
            ('numero', 'in', self._variantes_numero(numero)),
            ('sens', '=', sens),
            ('company_id', '=', self.company_id.id),
            ('state', 'not in', ('annule',)),
            '|', ('journal_id', '=', self.journal_id.id),
            ('journal_id', '=', False),
        ]
        candidats = self.env['cheque.bancaire'].search(domaine)
        if not candidats:
            return self.env['cheque.bancaire']
        # Le cheque parti mais pas encore encaisse est le candidat naturel.
        return (candidats.filtered(lambda c: c.state == 'emis')
                or candidats)[0]

    # ------------------------------------------------------------------ lettrage
    def _ecriture_ouverte_du_cheque(self, cheque):
        """Ecriture en attente de lettrage portee par le paiement du cheque."""
        paiement = cheque.payment_id
        # Une piece en brouillon ou annulee n'est pas lettrable : on rend la
        # main ici pour que l'utilisateur recoive le message du module plutot
        # qu'une erreur de lettrage venue du coeur.
        if not paiement or paiement.move_id.state != 'posted':
            return self.env['account.move.line']
        lignes = paiement.move_id.line_ids.filtered(
            lambda l: not l.reconciled
            and l.account_id.reconcile
            and l.account_id != self.journal_id.default_account_id)
        if paiement.outstanding_account_id:
            attendues = lignes.filtered(
                lambda l: l.account_id == paiement.outstanding_account_id)
            if attendues:
                return attendues[0]
        return lignes[0] if lignes else self.env['account.move.line']

    def _montants_concordent(self, aml):
        """Vrai si l'ecriture solde exactement la ligne de releve."""
        self.ensure_one()
        devise = self.currency_id or self.company_id.currency_id
        if aml.currency_id == devise:
            reste = aml.amount_residual_currency
        elif aml.company_currency_id == devise:
            reste = aml.amount_residual
        else:
            # Rapprochement multi-devises : laisse la main au comptable.
            return False
        return devise.compare_amounts(abs(reste), abs(self.amount)) == 0

    def _lettrer_avec(self, aml):
        """Bascule la ligne d'attente sur le compte de l'ecriture et lettre.

        C'est la sequence que joue l'ecran de rapprochement : la contrepartie
        du releve quitte le compte d'attente pour le compte du paiement, puis
        les deux ecritures sont lettrees.
        """
        self.ensure_one()
        _liquidite, attente, _autres = self._seek_for_lines()
        if not attente:
            raise UserError(_(
                "La ligne de releve du %s est deja rapprochee.",
                fields.Date.to_string(self.date)))

        self.move_id.with_context(
            skip_readonly_check=True,
            skip_account_move_synchronization=True,
        ).write({
            'line_ids': [fields.Command.update(attente.id, {
                'account_id': aml.account_id.id,
                'partner_id': aml.partner_id.id or self.partner_id.id,
            })],
        })
        (attente + aml).reconcile()

    # ------------------------------------------------------------------ actions
    def action_rapprocher_cheque(self):
        """Bouton : rapproche la ligne courante par son numero de cheque."""
        for ligne in self:
            resultat = ligne._rapprocher_par_cheque()
            if resultat != 'lettre':
                raise UserError(ligne._message_echec(resultat))
        return True

    def action_rapprocher_cheques_lot(self):
        """Bouton de liste : traite la selection sans s'arreter au premier echec."""
        compteur = {}
        for ligne in self:
            # Une ligne bancale ne doit pas emporter le reste de la selection.
            try:
                with self.env.cr.savepoint():
                    resultat = ligne._rapprocher_par_cheque()
            except Exception:  # noqa: BLE001
                _logger.exception(
                    "Rapprochement impossible pour la ligne de releve %s",
                    ligne.id)
                resultat = 'erreur'
            compteur[resultat] = compteur.get(resultat, 0) + 1

        lettrees = compteur.pop('lettre', 0)
        restes = sum(compteur.values())
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success' if lettrees else 'warning',
                'title': _("Rapprochement par cheque"),
                'message': _(
                    "%(lettrees)s ligne(s) rapprochee(s), %(restes)s laissee(s) "
                    "en revue manuelle.", lettrees=lettrees, restes=restes),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def _message_echec(self, resultat):
        self.ensure_one()
        messages = {
            'sans_numero': _(
                "Aucun numero de cheque sur cette ligne : renseignez la "
                "colonne « N° de cheque »."),
            'sans_cheque': _(
                "Aucun cheque du registre ne porte le numero %s pour ce "
                "compte bancaire.", self._numero_cheque_effectif()),
            'sans_paiement': _(
                "Le cheque %s est au registre mais n'a pas de paiement "
                "comptabilise a lettrer.", self._numero_cheque_effectif()),
            'ecart': _(
                "Le cheque %s est rattache, mais son montant ne correspond "
                "pas a celui de la ligne de releve : terminez dans l'ecran "
                "de rapprochement.", self._numero_cheque_effectif()),
            'deja_rapproche': _("Cette ligne est deja rapprochee."),
        }
        return messages.get(resultat, _("Rapprochement impossible."))

    def _rapprocher_par_cheque(self):
        """Coeur du rapprochement. Renvoie un code de resultat."""
        self.ensure_one()
        if self.is_reconciled:
            return 'deja_rapproche'
        if not self._numero_cheque_effectif():
            return 'sans_numero'

        cheque = self.cheque_id or self._chercher_cheque()
        if not cheque:
            return 'sans_cheque'

        valeurs = {'cheque_id': cheque.id}
        if not self.partner_id and cheque.partner_id:
            valeurs['partner_id'] = cheque.partner_id.id
        self.write(valeurs)

        aml = self._ecriture_ouverte_du_cheque(cheque)
        if not aml:
            return 'sans_paiement'
        if not self._montants_concordent(aml):
            return 'ecart'

        self._lettrer_avec(aml)
        cheque._encaisser(self)
        return 'lettre'

    # ------------------------------------------------------------------ automate
    @api.model
    def _cron_rapprocher_cheques(self, limite=500):
        """Rapproche les lignes de releve portant un numero de cheque.

        Chaque ligne est traitee dans son propre point de reprise : une
        ligne bancale n'empeche pas les suivantes d'aboutir.
        """
        lignes = self.search([
            ('is_reconciled', '=', False),
            ('numero_cheque', '!=', False),
        ], limit=limite)

        lettrees = 0
        for ligne in lignes:
            try:
                with self.env.cr.savepoint():
                    if ligne._rapprocher_par_cheque() == 'lettre':
                        lettrees += 1
            except Exception:  # noqa: BLE001 - une ligne ne bloque pas le lot
                _logger.exception(
                    "Rapprochement automatique impossible pour la ligne de "
                    "releve %s", ligne.id)
        _logger.info(
            "Rapprochement par cheque : %s ligne(s) lettree(s) sur %s "
            "examinee(s).", lettrees, len(lignes))
        return lettrees
