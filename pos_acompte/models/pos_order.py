# -*- coding: utf-8 -*-
"""Suppression d'une commande POS : rendre son solde à l'acompte imputé.

`pos.acompte.usage` référence la commande et le paiement avec un
``ondelete='cascade'``, c'est-à-dire une contrainte PostgreSQL. Supprimer la
commande efface donc l'imputation **en SQL**, sans passer par l'ORM : Odoo ne
recalcule jamais `amount_used`, qui reste figé sur un montant imputé fantôme.
L'acompte apparaît alors soldé alors que le client dispose encore de son argent,
et la caisse refuse de l'imputer.

Cas observé en production sur ACPT/2026/0060 : 2 025 F « imputés » sans aucune
ligne d'imputation.

Supprimer les imputations par l'ORM AVANT la cascade suffit à déclencher le
recalcul. Les commandes POS d'une session cloturée n'etant pas supprimables,
cela couvre les suppressions reelles.
"""
from odoo import models


class PosOrder(models.Model):
    _inherit = 'pos.order'

    def unlink(self):
        self.env['pos.acompte.usage'].sudo().search([
            '|',
            ('order_id', 'in', self.ids),
            ('payment_id', 'in', self.mapped('payment_ids').ids),
        ]).unlink()
        return super().unlink()
