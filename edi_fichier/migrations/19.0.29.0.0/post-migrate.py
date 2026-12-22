# -*- coding: utf-8 -*-
"""Passage à plusieurs taxes retenues par facture.

Jusqu'à la 19.0.28.0.0, la facture portait une seule « Taxe retenue »
(colonne ``account_move.aib_payment_tax_id``). Elle est remplacée par le
champ multiple ``withholding_tax_ids`` (table
``account_move_edi_withholding_tax_rel``) ; ``aib_payment_tax_id``
devient un champ calculé (première taxe) et sa colonne n'est plus
alimentée.

Ce script recopie l'ancienne taxe de chaque facture dans la nouvelle
table, puis recalcule les champs stockés qui en dépendent.
"""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        SELECT 1 FROM information_schema.columns
         WHERE table_name = 'account_move'
           AND column_name = 'aib_payment_tax_id'
    """)
    if not cr.fetchone():
        return

    cr.execute("""
        INSERT INTO account_move_edi_withholding_tax_rel (move_id, tax_id)
        SELECT m.id, m.aib_payment_tax_id
          FROM account_move m
          JOIN account_tax t ON t.id = m.aib_payment_tax_id
         WHERE m.aib_payment_tax_id IS NOT NULL
        ON CONFLICT DO NOTHING
    """)
    cr.execute("""
        SELECT DISTINCT move_id FROM account_move_edi_withholding_tax_rel
    """)
    move_ids = [r[0] for r in cr.fetchall()]
    if not move_ids:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    Move = env['account.move']
    moves = Move.browse(move_ids)
    for fname in ('apply_aib_withholding', 'aib_payment_processed',
                  'aib_payment_date', 'aib_payment_entry_id'):
        env.add_to_compute(Move._fields[fname], moves)
    env.flush_all()
