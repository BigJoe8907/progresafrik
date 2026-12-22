# -*- coding: utf-8 -*-
"""Remet le champ ITS stocké en concordance avec la ligne des bulletins validés.

La version précédente a posé la règle : sur un bulletin validé, le champ vaut
la ligne fiscale. Mais poser la règle ne suffisait pas. Le calcul d'un champ
stocké n'est rejoué que si Odoo a une raison de le croire périmé, et modifier
le corps d'une méthode n'en est pas une. Vérifié en production : après la mise
à jour, les deux bulletins d'août portaient toujours 6 000 et 43 000 F face à
des lignes de 5 568 et 40 606 F.

Le correctif était donc exact et sans effet. Cette migration l'applique une
fois pour toutes aux bulletins déjà établis ; la règle se charge ensuite de
tous les suivants.

Ce qui est touché : le seul champ stocké. Ni les lignes, ni les nets, ni les
écritures comptables, qui portent déjà les bons montants — ceux remis aux
salariés et rapprochés des virements.
"""
import logging

_logger = logging.getLogger(__name__)

ETATS_FIGES = ('done', 'paid', 'validated')


def migrate(cr, version):
    if not version:
        return

    # Les bulletins validés qui portent une ligne d'ITS : le champ prend la
    # valeur de la ligne.
    cr.execute("""
        WITH lignes AS (
            SELECT slip_id, COALESCE(SUM(ABS(total)), 0) AS montant
              FROM hr_payslip_line
             WHERE code = 'ITS'
             GROUP BY slip_id
        )
        UPDATE hr_payslip p
           SET its_tax_amount = lignes.montant
          FROM lignes
         WHERE lignes.slip_id = p.id
           AND p.state IN %s
           AND p.its_tax_amount IS DISTINCT FROM lignes.montant
    """, (ETATS_FIGES,))
    alignes = cr.rowcount

    # Et ceux qui n'en portent aucune : l'impôt y est nul, le champ aussi.
    cr.execute("""
        UPDATE hr_payslip p
           SET its_tax_amount = 0
         WHERE p.state IN %s
           AND p.its_tax_amount <> 0
           AND NOT EXISTS (SELECT 1 FROM hr_payslip_line l
                            WHERE l.slip_id = p.id AND l.code = 'ITS')
    """, (ETATS_FIGES,))
    remis_a_zero = cr.rowcount

    if alignes or remis_a_zero:
        _logger.info(
            "ITS des bulletins validés remis en concordance avec leurs "
            "lignes : %s bulletin(s) réalignés, %s remis à zéro. Les lignes, "
            "les nets et les écritures comptables n'ont pas été touchés.",
            alignes, remis_a_zero)
    else:
        _logger.info("ITS des bulletins validés : aucune discordance trouvée.")
