# -*- coding: utf-8 -*-
"""Constantes partagées du module Fichier EDI (DGI Bénin).

Les libellés ci-dessous doivent correspondre EXACTEMENT aux valeurs
attendues par les modèles Excel officiels (feuille « Referentiel »).
Ne pas modifier sans vérifier le classeur de la DGI.
"""

# ---------------------------------------------------------------------------
# Types d'annexes pris en charge
# ---------------------------------------------------------------------------
# Clé technique -> libellé. La clé sert aussi de catégorie EDI sur les
# taxes (account.tax.edi_tax_category) pour les annexes alimentées par
# les factures.
DECLARATION_TYPES = [
    ('aib', "Annexe AIB"),
    ('tva', "Annexe TVA"),
    ('tvate', "Annexe TVATE - Retenue TVA des tiers étrangers"),
    ('prnr', "Annexe PRNR - Retenue sur prestations de non-résidents"),
    ('rirf', "Annexe RIRF - Retenue sur revenus fonciers"),
    ('dgicnss', "Déclaration commune DGI-CNSS"),
]

# Annexes alimentées à partir des factures (une taxe portant la catégorie
# EDI correspondante doit figurer sur les lignes de facture).
INVOICE_BASED_TYPES = ('aib', 'tva', 'tvate', 'prnr', 'rirf')

# Annexes « retenue à la source » sur factures fournisseurs.
WITHHOLDING_TYPES = ('tvate', 'prnr', 'rirf')

# Catégories EDI de taxes qui se prélèvent AU PAIEMENT de la facture
# fournisseur (champ « Taxe retenue » de la facture), et annexe dans
# laquelle chaque retenue est déclarée.
PAYMENT_WITHHOLDING_CATEGORIES = {
    'aib_payment': 'aib',
    'tvate': 'tvate',
    'prnr': 'prnr',
    'rirf': 'rirf',
}
# Inverse : type d'annexe -> catégorie de taxe retenue au paiement.
WITHHOLDING_CATEGORY_BY_TYPE = {
    v: k for k, v in PAYMENT_WITHHOLDING_CATEGORIES.items()
}

# Catégories EDI de taxes qui « activent » chaque annexe : une annexe
# n'est proposée dans l'assistant de génération que si au moins une
# taxe active de la société porte l'une de ces catégories. La
# déclaration DGI-CNSS, elle, dépend de la présence du module pont paie.
TYPE_TAX_CATEGORIES = {
    'aib': ('aib', 'aib_payment'),
    'tva': ('tva',),
    'tvate': ('tvate',),
    'prnr': ('prnr',),
    'rirf': ('rirf',),
}

# Code utilisé dans le nom des classeurs embarqués (templates/) et des
# fichiers générés : edi-annexe-<CODE>.xlsm
FILE_CODES = {
    'aib': 'AIB',
    'tva': 'TVA',
    'tvate': 'TVATE',
    'prnr': 'PRNR',
    'rirf': 'RIRF',
    'dgicnss': 'DGI-CNSS',
}

# Annexes pour lesquelles l'IFU du tiers (colonne B / D) est obligatoire
# et contrôlé (13 chiffres).
IFU_REQUIRED_TYPES = ('aib', 'tva', 'rirf', 'dgicnss')

# ---------------------------------------------------------------------------
# Périodes
# ---------------------------------------------------------------------------
# Mois pour le sélecteur de période (affichage).
MONTHS = [
    ('1', "Janvier"), ('2', "Février"), ('3', "Mars"), ('4', "Avril"),
    ('5', "Mai"), ('6', "Juin"), ('7', "Juillet"), ('8', "Août"),
    ('9', "Septembre"), ('10', "Octobre"), ('11', "Novembre"),
    ('12', "Décembre"),
]

# Libellés des mois tels qu'attendus dans la cellule C13 de la feuille
# SAISIE (orthographe exacte, sans accents — VLOOKUP sensible).
MONTHS_SAISIE = {
    1: "Janvier", 2: "Fevrier", 3: "Mars", 4: "Avril", 5: "Mai",
    6: "Juin", 7: "Juillet", 8: "Aout", 9: "Septembre", 10: "Octobre",
    11: "Novembre", 12: "Decembre",
}

# ---------------------------------------------------------------------------
# AIB
# ---------------------------------------------------------------------------
# Natures de la retenue AIB (feuille Referentiel, colonne L).
AIB_NATURES = [
    ('AIB collecté sur les ventes en gros',
     "AIB collecté sur les ventes en gros"),
    ('AIB collecté sur les prestations de service reçues',
     "AIB collecté sur les prestations de service reçues"),
    ('AIB acquitté lors des achats de biens corporels',
     "AIB acquitté lors des achats de biens corporels"),
    ('AIB acquitté sur les paiements des prestations de services fournies',
     "AIB acquitté sur les paiements des prestations de services fournies"),
    ('AIB acquitté lors des importations',
     "AIB acquitté lors des importations"),
]

# Taux AIB autorisés (feuille Referentiel, colonne N).
AIB_TAUX = [
    ('0.01', "1 % (0,01)"),
    ('0.03', "3 % (0,03)"),
    ('0.05', "5 % (0,05)"),
]

# ---------------------------------------------------------------------------
# TVA
# ---------------------------------------------------------------------------
# Natures de la déduction TVA (feuille Referentiel, colonne L).
TVA_NATURES = [
    ('Déductions sur bien ne constituant pas des immobilisations et sur services',
     "Déductions sur bien ne constituant pas des immobilisations et sur services"),
    ('Déductions sur biens constituant des immobilisations',
     "Déductions sur biens constituant des immobilisations"),
]

ALL_NATURES = AIB_NATURES + TVA_NATURES

# ---------------------------------------------------------------------------
# RIRF (retenue sur revenus fonciers)
# ---------------------------------------------------------------------------
# Taux autorisés (feuille Referentiel, colonne L : 0,12 -> RIRF0021,
# 0,10 -> RIRF0023).
RIRF_TAUX = (0.10, 0.12)

# ---------------------------------------------------------------------------
# Déclaration commune DGI-CNSS
# ---------------------------------------------------------------------------
# Natures de contrat (feuille Referentiel, colonne O). Les formules de
# la feuille SAISIE (prestations familiales, assurance vieillesse)
# comparent la valeur à ces chaînes : orthographe et accents exacts.
CNSS_CONTRACT_NATURES = [
    ('Régime Général/Employés domestiques',
     "Régime Général / Employés domestiques"),
    ('Gérant majoritaire / APE en détachement',
     "Gérant majoritaire / APE en détachement"),
    ('Agent en détachement / Travailleur à statut particulier',
     "Agent en détachement / Travailleur à statut particulier"),
    ('Stagiaire / Apprentis / Elèves des Ecoles de formation professionnelles et techniques',
     "Stagiaire / Apprentis / Élèves des écoles de formation"),
    ('Assuré Volontaire / Expatrié béninois',
     "Assuré Volontaire / Expatrié béninois"),
]
CNSS_DEFAULT_CONTRACT_NATURE = CNSS_CONTRACT_NATURES[0][0]

# Taux de risques professionnels autorisés (feuille Referentiel, colonne N).
CNSS_RISK_RATES = (0.0, 0.01, 0.02, 0.03, 0.04)
