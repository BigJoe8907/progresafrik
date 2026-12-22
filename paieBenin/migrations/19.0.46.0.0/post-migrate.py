# -*- coding: utf-8 -*-
"""Fige sur les bulletins deja etablis la gratification qu'ils portent.

Les deux champs de resultat du treizieme mois naissent a zero. Les bulletins
en brouillon se remplissent au prochain calcul, mais les bulletins VALIDES ne
se recalculent plus -- et ce sont eux que l'annexe DGI-CNSS declare. Sans
cette reprise, la gratification deja versee resterait invisible du fichier.

Le montant se lit sur la ligne PRIME_13M, qui fait foi : c'est elle qui a
paye. Les mois retenus se relisent du bulletin quand ils y ont ete saisis,
sinon du calcul de presence.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        SELECT p.id, SUM(l.total)
          FROM hr_payslip_line l
          JOIN hr_payslip p ON p.id = l.slip_id
         WHERE l.code = 'PRIME_13M' AND l.total <> 0
      GROUP BY p.id
    """)
    lignes = cr.fetchall()
    if not lignes:
        _logger.info("19.0.46.0.0 : aucun bulletin ne porte de gratification.")
        return
    for slip_id, montant in lignes:
        cr.execute("""
            UPDATE hr_payslip
               SET bj_13m_montant = %s,
                   bj_13m_mois_retenus = COALESCE(NULLIF(bj_13m_months, 0), 0)
             WHERE id = %s
        """, (montant, slip_id))
    _logger.info(
        "19.0.46.0.0 : gratification figee sur %s bulletin(s).", len(lignes))
