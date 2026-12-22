# -*- coding: utf-8 -*-
"""Le journal technique d'imputation des acomptes sort du tableau de bord.

Il est de type banque (contrainte des modes de paiement POS) mais aucun argent
réel n'y transite. Affiché comme un compte bancaire avec une source de relevés
indéfinie, l'ouverture de sa carte casse l'écran de rapprochement d'Odoo
(« Invalid ids list » : aucun relevé à lire).
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    methods = env['pos.payment.method'].search([('is_acompte', '=', True)])
    # « Identifier le client » : sans lui, la clôture agrège les imputations en
    # une ligne sans client, impossible à lettrer avec les acomptes versés.
    try:
        with cr.savepoint():
            methods.filtered(lambda m: not m.split_transactions).write(
                {'split_transactions': True})
    except Exception:
        _logger.exception(
            "Acomptes : « Identifier le client » n'a pas pu être activé sur le "
            "mode de paiement ; le lettrage automatique du 419100 ne "
            "fonctionnera pas tant qu'il ne l'est pas.")
    journals = methods.mapped('journal_id')
    journals |= env['account.journal'].search([('code', '=', 'ACPT')])
    if journals:
        try:
            with cr.savepoint():
                journals.write(env['res.company']._acompte_journal_hardening())
                _logger.info("Acomptes : journal(x) %s retiré(s) du tableau de "
                             "bord bancaire.", journals.mapped('name'))
        except Exception:
            _logger.exception(
                "Acomptes : réglage du journal d'imputation impossible. "
                "Décochez « Afficher le journal sur le tableau de bord » à la "
                "main sur le journal ACPT ; la mise à jour continue.")
    _fix_suspense_accounts(env)
    _reconcile_pending_acomptes(env)


def _fix_suspense_accounts(env):
    """Rend lettrables les comptes transitoires des journaux de caisse.

    Créés non lettrables, ils bloquent TOUT rapprochement : les mouvements de
    caisse (acomptes, sorties de recette) restent indéfiniment « à lettrer » et
    la contrepartie n'atteint jamais son compte définitif."""
    try:
        with env.cr.savepoint():
            journals = env['account.journal'].search(
                [('type', 'in', ('cash', 'bank'))])
            accounts = journals.mapped('suspense_account_id').filtered(
                lambda a: not a.reconcile)
            if accounts:
                accounts.write({'reconcile': True})
                _logger.info("Acomptes : comptes transitoires rendus "
                             "lettrables : %s.", accounts.mapped('code'))
    except Exception:
        _logger.exception(
            "Acomptes : comptes transitoires non modifiés. Cochez "
            "« Autoriser le lettrage » sur le compte de suspens des journaux "
            "de caisse ; la mise à jour continue.")


def _reconcile_pending_acomptes(env):
    """Lettre les acomptes déjà comptabilisés dont la contrepartie d'attente
    était restée ouverte faute de compte lettrable."""
    acomptes = env['pos.acompte'].search([('statement_line_id', '!=', False),
                                          ('move_id', '!=', False)])
    for acompte in acomptes:
        try:
            with env.cr.savepoint():
                account = acompte._treasury_account()
                acompte._reconcile_suspense(acompte.statement_line_id,
                                            acompte.move_id, account)
        except Exception:
            _logger.exception(
                "Acomptes : lettrage de rattrapage impossible pour %s ; "
                "à lettrer manuellement.", acompte.name)
