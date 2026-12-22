# -*- coding: utf-8 -*-
"""Passage au suivi des retenues AIB par paiement (edi.aib.withholding).

Avant la 19.0.23.0.0, la facture portait un interrupteur « Appliquer la
retenue AIB » et trois champs écrits par le code (retenue
comptabilisée / date / écriture) : une seule retenue, toujours pour
la totalité de l'AIB. Désormais :

* le champ « Taxe retenue » (aib_payment_tax_id) suffit : vide =
  aucune retenue ; l'interrupteur devient un champ calculé ;
* chaque retenue prélevée est une ligne ``edi.aib.withholding``
  (paiement partiel = retenue au prorata) ; les champs « retenue
  soldée / date / écriture » sont calculés à partir de ces lignes.

Ce script crée une ligne de retenue « Reprise » pour chaque facture
déjà marquée comme retenue avant la mise à jour, puis force le recalcul
des champs stockés.
"""
from odoo import api, SUPERUSER_ID


def migrate(cr, version):
    if not version:
        return

    env = api.Environment(cr, SUPERUSER_ID, {})
    Move = env['account.move']
    Tax = env['account.tax']
    Withholding = env['edi.aib.withholding']

    # Valeurs telles qu'écrites par l'ancien code, lues en SQL avant
    # tout recalcul.
    cr.execute("""
        SELECT id, aib_payment_tax_id, aib_payment_date,
               aib_payment_entry_id
          FROM account_move
         WHERE COALESCE(aib_payment_processed, FALSE) = TRUE
           AND aib_payment_tax_id IS NOT NULL
    """)
    rows = cr.fetchall()

    created = 0
    for move_id, tax_id, aib_date, entry_id in rows:
        if Withholding.search_count([('move_id', '=', move_id)]):
            continue
        move = Move.browse(move_id)
        tax = Tax.browse(tax_id)
        if not move.exists() or not tax.exists():
            continue
        currency = move.currency_id or move.company_id.currency_id
        amount = currency.round(
            abs(move.amount_untaxed) * abs(tax.amount) / 100.0)
        entry = Move.browse(entry_id) if entry_id else Move
        payment = Withholding._entry_payment(entry) if entry.exists() \
            else env['account.payment']
        Withholding.create({
            'move_id': move.id,
            'tax_id': tax.id,
            'date': aib_date or move.invoice_date or move.date,
            'paid_amount': abs(move.amount_total),
            'base_amount': abs(move.amount_untaxed),
            'amount': amount,
            'entry_move_id': entry.id if entry.exists() else False,
            'payment_id': payment.id if payment else False,
            'origin': 'legacy',
        })
        created += 1

    # Recalcul des champs devenus calculés/stockés.
    cr.execute("""
        SELECT id FROM account_move
         WHERE aib_payment_tax_id IS NOT NULL
            OR COALESCE(apply_aib_withholding, FALSE) = TRUE
            OR COALESCE(aib_payment_processed, FALSE) = TRUE
    """)
    moves = Move.browse([r[0] for r in cr.fetchall()])
    for fname in ('apply_aib_withholding', 'aib_payment_processed',
                  'aib_payment_date', 'aib_payment_entry_id'):
        env.add_to_compute(Move._fields[fname], moves)
    env.flush_all()
