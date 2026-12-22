# -*- coding: utf-8 -*-

import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    """Initialise le statut de normalisation des commandes P.O.S existantes.

    La colonne normalization_status est créée avec la valeur par défaut
    'to_normalize' : on repositionne les ventes déjà normalisées sur
    'normalized' pour que le filtre « À normaliser » ne remonte que les
    ventes réellement en attente d'envoi à la DGI.
    """
    cr.execute("""
        UPDATE pos_order
           SET normalization_status = 'normalized'
         WHERE is_normalized = TRUE
    """)
    _logger.info("Statut de normalisation initialisé sur %s commande(s) P.O.S déjà normalisée(s).", cr.rowcount)
