# -*- coding: utf-8 -*-
"""Migration vers le nouveau pilotage de la retenue AIB par
interrupteur ON/OFF.

À partir de la version 19.0.2.0.0, la retenue AIB sur les notes de
frais se pilote via un champ booléen ``apply_aib_withholding`` sur
``hr.expense``. Le pré-remplissage depuis le fournisseur est retiré
(le champ correspondant a aussi disparu de res.partner côté
edi_fichier).

Cette migration pré-active l'interrupteur pour les dépenses
existantes qui ont déjà une taxe AIB renseignée ou une retenue déjà
comptabilisée, de façon à préserver le comportement antérieur après
mise à jour.
"""


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        UPDATE hr_expense
           SET apply_aib_withholding = TRUE
         WHERE COALESCE(apply_aib_withholding, FALSE) = FALSE
           AND (aib_payment_tax_id IS NOT NULL
                OR COALESCE(aib_payment_processed, FALSE) = TRUE)
    """)
