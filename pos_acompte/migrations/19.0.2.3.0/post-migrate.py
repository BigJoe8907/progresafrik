# -*- coding: utf-8 -*-
"""Repare les acomptes dont le solde ne correspond plus a leurs imputations.

`pos.acompte.usage` reference la commande et le paiement avec un
``ondelete='cascade'`` : supprimer l'un des deux efface l'imputation au niveau
PostgreSQL, sans que l'ORM recalcule `amount_used`, `amount_residual` ni
`state`. L'acompte reste alors marque solde alors que le client dispose encore
de son argent, et la caisse refuse de l'imputer.

Cas observe en production : ACPT/2026/0060 portait 2 025 F « imputes » sans
aucune ligne d'imputation, bloquant la vente de la cliente.

Les surcharges de `unlink` ajoutees dans cette version empechent la recidive ;
ce script remet d'aplomb les acomptes deja touches.
"""
import logging

from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    # Comparaison en SQL : lire `amount_used` par l'ORM renverrait la valeur
    # stockee, precisement celle dont on se mefie.
    cr.execute("""
        SELECT a.id
          FROM pos_acompte a
          LEFT JOIN pos_acompte_usage u ON u.acompte_id = a.id
         GROUP BY a.id, a.amount_used
        HAVING COALESCE(SUM(u.amount), 0) <> COALESCE(a.amount_used, 0)
    """)
    ids = [row[0] for row in cr.fetchall()]
    if not ids:
        _logger.info("pos_acompte : aucun solde d'acompte a recalculer.")
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    acomptes = env['pos.acompte'].browse(ids)
    avant = {a.id: (a.amount_used, a.amount_residual, a.state) for a in acomptes}
    acomptes.action_recompute_amounts()

    for acompte in acomptes:
        ancien = avant[acompte.id]
        _logger.warning(
            "pos_acompte : %s recalcule — impute %s -> %s, solde %s -> %s, "
            "etat %s -> %s.", acompte.name, ancien[0], acompte.amount_used,
            ancien[1], acompte.amount_residual, ancien[2], acompte.state)
    _logger.warning(
        "pos_acompte : %s acompte(s) remis d'aplomb. Verifier avec la "
        "comptabilite que les avances clients (419100) correspondantes sont "
        "coherentes.", len(ids))
