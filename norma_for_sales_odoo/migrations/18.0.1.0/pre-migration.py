# -*- coding: utf-8 -*-

import logging

_logger = logging.getLogger(__name__)

def migrate(cr, version):
    """
    Ce script est exécuté avant le chargement du module lors de la migration.
    Il effectue les modifications nécessaires pour préparer la base de données
    à la nouvelle version du module.
    """
    _logger.info("Migration pré-mise à jour du module norma_for_sales_odoo vers la version 18.0.1.0")
    
    # Vérifier si des tables ou colonnes spécifiques existent avant de les modifier
    cr.execute("SELECT 1 FROM information_schema.tables WHERE table_name = 'invoice_response_data_dto'")
    if cr.fetchone():
        _logger.info("Table invoice_response_data_dto trouvée, prête pour la migration")
    
    # Autres opérations de pré-migration si nécessaires
    
    _logger.info("Pré-migration terminée avec succès")
