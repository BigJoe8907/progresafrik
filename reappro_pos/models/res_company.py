# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    reappro_source = fields.Selection([
        ('pos', "Ventes au point de vente"),
        ('stock', "Mouvements de stock sortants"),
        ('consumption', "Consommation en production"),
    ], string="Source de la demande", default='pos',
        help="Point de vente : lignes de ticket validees. "
             "Mouvements de stock : toutes les sorties vers un client, "
             "ce qui couvre le POS, les ventes et les livraisons. "
             "Consommation : sorties vers la production et transferts vers "
             "les entrepots de transformation, pour les matieres premieres "
             "qui ne sont jamais vendues telles quelles.\n\n"
             "Chaque entrepot peut retenir une source differente : la "
             "superette se pilote sur la caisse, le magasin de matieres "
             "premieres sur la consommation.")
    reappro_purchased_only = fields.Boolean(
        string="N'analyser que les articles achetes", default=True,
        help="Ne retient que les articles ayant au moins un fournisseur "
             "reference. C'est le discriminant le plus fiable pour ecarter "
             "les produits finis fabriques sur place, qui n'ont pas de "
             "fournisseur et dont le reapprovisionnement se joue sur les "
             "matieres premieres.")
    reappro_deduct_incoming = fields.Boolean(
        string="Deduire les commandes en cours", default=True,
        help="Retranche du stock disponible les quantites deja commandees "
             "et non encore recues. Sans cela, une reference commandee mais "
             "pas livree reste sous son point de commande et se fait "
             "recommander a chaque analyse.")
    reappro_ignore_stockout_days = fields.Boolean(
        string="Neutraliser les jours de rupture", default=True,
        help="Un jour sans stock enregistre zero vente : ce zero n'est pas "
             "une absence de demande mais une demande empechee. Le compter "
             "abaisse la moyenne, donc le point de commande, donc provoque "
             "la rupture suivante. Ces jours sont exclus du calcul.")
    reappro_use_dow_profile = fields.Boolean(
        string="Tenir compte du jour de la semaine", default=True,
        help="Applique un coefficient par jour de semaine calcule sur "
             "l'historique. Un samedi de superette n'a rien a voir avec un "
             "mardi : sans ce profil, la moyenne plate sous-dote les "
             "veilles de pic.")
    reappro_dow_min_days = fields.Integer(
        string="Jours de vente minimum pour un profil propre", default=30,
        help="En dessous de ce nombre de jours avec vente, le profil "
             "hebdomadaire de l'article est trop bruite : on retient celui "
             "de l'entrepot.")
    reappro_cap_cover_by_shelf_life = fields.Boolean(
        string="Plafonner la couverture par la duree de vie", default=True,
        help="Sur un produit peremptible, couvrir plus longtemps que sa "
             "duree de conservation fabrique de l'invendu. La couverture "
             "est ramenee a la duree de vie quand celle-ci est renseignee.")
    reappro_respect_supplier_moq = fields.Boolean(
        string="Respecter les contraintes fournisseur", default=True,
        help="Arrondit la quantite proposee a la quantite minimale de "
             "commande et au conditionnement du fournisseur. Sans cela "
             "l'acheteur recorrige chaque ligne a la main et le chiffre "
             "calcule perd sa credibilite.")
    reappro_excluded_categ_ids = fields.Many2many(
        'product.category', 'reappro_company_categ_rel', 'company_id', 'categ_id',
        string="Categories exclues de l'analyse",
        help="Categories de produits a ne pas analyser, sous-categories comprises. "
             "A utiliser pour les produits finis fabriques sur place : leur "
             "reapprovisionnement se pilote sur les matieres premieres, pas sur le "
             "produit fini. Les lignes d'analyse existantes de ces categories sont "
             "supprimees au calcul suivant.")
    reappro_period_days = fields.Integer(
        string="Historique analyse (jours)", default=90,
        help="Profondeur d'historique retenue pour calculer la consommation. "
             "Trop court, les calculs sont instables ; trop long, ils sont en retard "
             "sur la demande actuelle.")
    reappro_lead_days = fields.Integer(
        string="Delai fournisseur (jours)", default=3,
        help="Delai entre la commande et la reception. C'est le parametre le plus "
             "sensible du calcul. Le delai de la fiche fournisseur est utilise "
             "en priorite quand il est renseigne.")
    reappro_use_supplier_delay = fields.Boolean(
        string="Utiliser le delai de la fiche fournisseur", default=True,
        help="Quand le produit a un fournisseur avec un delai renseigne, ce delai "
             "prime sur la valeur par defaut ci-dessus.")
    reappro_service_z = fields.Float(
        string="Coefficient de service (Z)", default=1.65, digits=(3, 2),
        help="1,28 = 90% de service | 1,65 = 95% | 2,05 = 98% | 2,33 = 99%. "
             "Plus il est eleve, plus le stock de securite est important.")
    reappro_cover_days = fields.Integer(
        string="Couverture entre 2 commandes (jours)", default=7,
        help="Frequence de passation des commandes. 7 = commande hebdomadaire.")
    reappro_recent_days = fields.Integer(
        string="Fenetre de tendance (jours)", default=30,
        help="Sur combien de jours recents on mesure l'acceleration ou le "
             "ralentissement de la demande.")

    reappro_rupture_days = fields.Integer(
        string="Seuil de rupture probable (jours)", default=7,
        help="Nombre de jours sans vente a partir duquel une reference habituellement "
             "reguliere est signalee en rupture probable.")
    reappro_presence_min = fields.Float(
        string="Taux de presence minimum", default=0.4,
        help="Part des jours de la periode avec au moins une vente. En dessous, la "
             "reference est trop irreguliere pour conclure a une rupture.")
    reappro_dormant_days = fields.Integer(
        string="Seuil de dormance (jours)", default=30,
        help="Au-dela, la reference est consideree dormante : stock immobilise.")
    reappro_low_rotation_days = fields.Integer(
        string="Seuil de rotation tres faible (jours de vente)", default=10,
        help="En dessous de ce nombre de jours avec vente, la reference sort trop "
             "peu pour justifier un stock permanent.")
    reappro_trend_up = fields.Float(
        string="Seuil de tendance a la hausse", default=1.5,
        help="Ratio consommation recente / consommation moyenne au-dela duquel la "
             "reference est signalee en hausse forte.")
    reappro_trend_down = fields.Float(
        string="Seuil de tendance a la baisse", default=0.5,
        help="Ratio en dessous duquel la reference est signalee en baisse forte.")
    reappro_adi_max = fields.Float(
        string="Seuil d'intervalle de demande (ADI)", default=1.32,
        help="Nombre moyen de jours entre deux ventes. Au-dela, la demande est "
             "intermittente (classification Syntetos-Boylan).")
    reappro_cv2_max = fields.Float(
        string="Seuil de variabilite (CV2)", default=0.49,
        help="Carre du coefficient de variation des ventes des jours non nuls. "
             "Au-dela, les volumes vendus sont irreguliers.")

    reappro_report_active = fields.Boolean(
        string="Envoyer le rapport des articles a commander", default=False,
        help="Envoie periodiquement, aux destinataires ci-dessous, la liste "
             "des references passees sous leur point de commande, avec leur "
             "niveau de stock et la quantite proposee. La frequence se regle "
             "sur l'action planifiee « Reapprovisionnement - Rapport des "
             "articles a commander ».")
    reappro_report_partner_ids = fields.Many2many(
        'res.partner', 'reappro_report_partner_rel', 'company_id', 'partner_id',
        string="Destinataires du rapport",
        help="Qui recoit le rapport. Sans destinataire, rien n'est envoye.")
    reappro_report_include_alerts = fields.Boolean(
        string="Signaler les ruptures dans le resume", default=True,
        help="Ajoute au resume du courriel les references deja a zero et "
             "celles qui ont deja manque sur la periode. Ce sont elles qui "
             "montrent ou le niveau de stock en place ne suffit pas, "
             "au-dela de la commande du jour.")
    reappro_report_skip_if_empty = fields.Boolean(
        string="Ne rien envoyer s'il n'y a rien a commander", default=True,
        help="Evite le courriel hebdomadaire vide, qu'on finit par ne plus "
             "ouvrir. Decocher pour recevoir une confirmation meme quand "
             "aucune reference n'est a commander.")

    reappro_auto_orderpoint = fields.Boolean(
        string="Reporter dans les regles de reapprovisionnement", default=False,
        help="A chaque analyse, met a jour les regles de reapprovisionnement natives "
             "d'Odoo avec le point de commande et la quantite cible calcules. "
             "Ne touche qu'aux regles creees par ce module.")
    reappro_cron_active = fields.Boolean(
        string="Recalcul automatique hebdomadaire", default=False,
        help="Active le recalcul planifie de l'analyse pour cette societe.")
