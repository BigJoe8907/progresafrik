# -*- coding: utf-8 -*-
"""Renseigne la date de remboursement des acomptes deja rembourses.

``refund_date`` est ajoute pour que l'etat des encaissements sache A QUEL JOUR
imputer la sortie de caisse. Les remboursements passes n'ont pas ce champ : on
le reconstitue depuis la sortie de caisse quand elle existe (c'est la date
reelle du decaissement), sinon depuis la derniere modification de l'acompte,
qui est au pire du meme jour.

La date de l'ecriture comptable ne conviendrait pas : elle est passee a la
cloture de session, parfois le lendemain du remboursement.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE pos_acompte pa
           SET refund_date = absl.create_date
          FROM account_bank_statement_line absl
         WHERE absl.id = pa.refund_statement_line_id
           AND pa.refund_date IS NULL
           AND COALESCE(pa.amount_refunded, 0) <> 0
     RETURNING pa.id
    """)
    depuis_caisse = len(cr.fetchall())
    cr.execute("""
        UPDATE pos_acompte
           SET refund_date = write_date
         WHERE refund_date IS NULL
           AND COALESCE(amount_refunded, 0) <> 0
     RETURNING id
    """)
    depuis_write = len(cr.fetchall())
    if depuis_caisse or depuis_write:
        _logger.info(
            "pos_acompte : date de remboursement reconstituee sur %s "
            "acompte(s) — %s depuis la sortie de caisse, %s depuis la date de "
            "modification.", depuis_caisse + depuis_write, depuis_caisse,
            depuis_write)
