# -*- coding: utf-8 -*-
"""Remet « Identifier le client » sur les modes d'imputation d'acompte.

``create`` et ``write`` de ``pos.payment.method`` forcent
``split_transactions`` des qu'un mode est marque ``is_acompte``, mais un mode
configure autrement (import de donnees, ecriture directe) a pu y echapper.

Consequence observee en production : les imputations d'acompte arrivent
agregees par session, sans client (« Combiner les paiements PdV Acompte en
CAISSE 1/00430 »), alors que les acomptes verses portent chacun le leur.
``pos.session._reconcile_acompte_advances`` cherchant les lignes par client,
il ne trouve jamais la contrepartie et le compte d'avances (419100)
s'accumule sans jamais etre lettre.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE pos_payment_method
           SET split_transactions = TRUE
         WHERE is_acompte = TRUE
           AND split_transactions IS DISTINCT FROM TRUE
     RETURNING id
    """)
    fixed = cr.fetchall()
    if fixed:
        _logger.info(
            "pos_acompte : « Identifier le client » retabli sur %s mode(s) "
            "d'imputation d'acompte. Les lignes deja comptabilisees sans "
            "client restent a lettrer manuellement.", len(fixed))
