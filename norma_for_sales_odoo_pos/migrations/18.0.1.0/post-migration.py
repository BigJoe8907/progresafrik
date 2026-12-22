# -*- coding: utf-8 -*-

import logging
from odoo import api, SUPERUSER_ID

_logger = logging.getLogger(__name__)

def migrate(cr, version):
    """
    Ce script est exécuté après le chargement du module lors de la migration.
    Il effectue les ajustements nécessaires après la mise à jour du module.
    """
    _logger.info("Migration post-mise à jour du module norma_for_sales_odoo vers la version 18.0.1.0")
    
    env = api.Environment(cr, SUPERUSER_ID, {})
    
    # Mettre à jour les enregistrements existants si nécessaire
    try:
        # Exemple: mettre à jour des configurations ou des données
        companies = env['res.company'].search([])
        for company in companies:
            if hasattr(company, 'company_mode') and not company.company_mode:
                company.company_mode = 'test'
                _logger.info(f"Mode de test défini par défaut pour la société {company.name}")
    except Exception as e:
        _logger.error(f"Erreur lors de la post-migration: {str(e)}")
    
    _logger.info("Post-migration terminée avec succès")
