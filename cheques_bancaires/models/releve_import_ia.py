# -*- coding: utf-8 -*-
"""Report du numero de cheque de l'import vers la ligne de releve.

Le module d'import lit la colonne « cheque » du releve ; c'est ici qu'elle
atterrit sur `account.bank.statement.line`, ou elle devient exploitable par
le rapprochement.
"""
from odoo import _, models


class ReleveImportIA(models.Model):
    _inherit = 'releve.import.ia'

    def _valeurs_ligne_releve(self, ligne):
        valeurs = super()._valeurs_ligne_releve(ligne)
        numero = (ligne.numero_cheque or '').strip()
        if not numero:
            return valeurs

        valeurs['numero_cheque'] = numero
        # Le moteur de suggestions standard ne lit que le libelle : sans le
        # numero dedans, la ligne n'est proposee contre aucun paiement tant
        # que notre rapprochement dedie n'est pas passe.
        libelle = valeurs.get('payment_ref') or ''
        if numero not in libelle:
            valeurs['payment_ref'] = _(
                "%(libelle)s - CHQ %(numero)s",
                libelle=libelle.strip() or '/', numero=numero)
        return valeurs
