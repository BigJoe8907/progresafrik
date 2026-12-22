# -*- coding: utf-8 -*-
"""Configuration ECF — DGI (données d'identification fixes par société).

Ces informations (greffe, RCCM, dirigeants, banques, activités, textes de
conformité…) ne changent pas d'un exercice à l'autre.  On les saisit UNE
fois ici, et le wizard de génération les reprend automatiquement.
"""
from odoo import api, fields, models


class EcfDgiConfig(models.Model):
    _name = 'ecf.dgi.config'
    _description = "Configuration ECF — Identification DGI"
    _rec_name = 'company_id'

    company_id = fields.Many2one(
        'res.company', string='Société', required=True,
        default=lambda self: self.env.company,
        ondelete='cascade',
    )

    _sql_constraints = [
        ('company_uniq', 'unique(company_id)',
         'Une seule configuration ECF par société.'),
    ]

    # ── FICHE R1 — Identification ─────────────────────────────────────────
    fr_greffe = fields.Char(string='Greffe (RCCM)')
    fr_rccm = fields.Char(
        string='Numéro RCCM',
        default=lambda self: self.env.company.company_registry or '',
    )
    fr_num_cnss = fields.Char(string='N° de caisse sociale (CNSS)')
    fr_code_activite = fields.Char(string='Code activité principale (DGI)')
    fr_duree_mois = fields.Integer(string="Durée de l'exercice (mois)", default=12)
    fr_contact_nom = fields.Char(string='Personne à contacter — Nom')
    fr_contact_adresse = fields.Char(string='Contact — Adresse')
    fr_contact_tel = fields.Char(string='Contact — Téléphone')
    fr_contact_email = fields.Char(string='Contact — Email')
    fr_contact_qualite = fields.Char(string='Contact — Qualité')
    fr_comptable_nom = fields.Char(string='Comptable ayant établi — Nom')
    fr_comptable_adresse = fields.Char(string='Comptable — Adresse')
    fr_comptable_tel = fields.Char(string='Comptable — Téléphone')
    fr_comptable_email = fields.Char(string='Comptable — Email')
    fr_signataire_nom = fields.Char(string='Signataire — Nom')
    fr_signataire_qualite = fields.Char(string='Signataire — Qualité')
    fr_approuve_ag = fields.Selection(
        [('Oui', 'Oui'), ('Non', 'Non')], string="États approuvés par l'AG")

    # ── FICHE R2 — Activité ───────────────────────────────────────────────
    fr2_forme_juridique = fields.Char(string='Forme juridique (code DGI)')
    fr2_pays_code = fields.Char(string='Pays du siège (code)', default='01')
    fr2_type_controle = fields.Char(string="Type de contrôle de l'entité")
    fr2_nb_etab_pays = fields.Integer(string='Nb établissements dans le pays')
    fr2_nb_etab_hors = fields.Integer(string='Nb établissements hors pays')
    fr2_premiere_annee = fields.Integer(string="Première année d'exercice")

    # ── FICHE R3 — Dirigeant ──────────────────────────────────────────────
    dir_nom = fields.Char(string='Dirigeant — Nom et prénoms')
    dir_nationalite = fields.Char(string='Dirigeant — Nationalité')
    dir_qualite = fields.Char(string='Dirigeant — Qualité')
    dir_ifu = fields.Char(string='Dirigeant — IFU')
    dir_adresse = fields.Char(string='Dirigeant — Adresse')

    # ── FICHE R1 — Domiciliations bancaires ───────────────────────────────
    bank1_nom = fields.Char(string='Banque 1')
    bank1_compte = fields.Char(string='Banque 1 — N° compte')
    bank2_nom = fields.Char(string='Banque 2')
    bank2_compte = fields.Char(string='Banque 2 — N° compte')

    # ── FICHE R2 — Activités (ventilation du CA) ──────────────────────────
    act1_designation = fields.Char(string='Activité 1 — Désignation')
    act1_code = fields.Char(string='Activité 1 — Code nomenclature')
    act1_ca = fields.Float(string='Activité 1 — CA HT')
    act1_pct = fields.Float(string='Activité 1 — % du CA')
    act2_designation = fields.Char(string='Activité 2 — Désignation')
    act2_code = fields.Char(string='Activité 2 — Code nomenclature')
    act2_ca = fields.Float(string='Activité 2 — CA HT')
    act2_pct = fields.Float(string='Activité 2 — % du CA')

    # ── NOTE 2 — Textes de conformité (fixes) ─────────────────────────────
    note2_conformite = fields.Text(
        string='NOTE 2 — Déclaration de conformité',
        default="Les états financiers annuels de l'exercice ont été établis "
                "conformément au Système Comptable OHADA et à l'Acte uniforme "
                "relatif au Droit comptable et à l'information financière.",
    )
    note2_regles_methodes = fields.Text(
        string='NOTE 2 — Règles et méthodes comptables',
        default="Ils ont été établis conformément aux règles et méthodes "
                "d'évaluation et de présentation admises en la matière et dans "
                "le respect de l'hypothèse de continuité d'exploitation.",
    )
    note2_derogations = fields.Text(
        string='NOTE 2 — Dérogations',
        default="Tous les postulats et conventions comptables de base ont été "
                "pris en compte. Aucune dérogation n'a été appliquée et aucun "
                "changement de méthode n'est intervenu au cours de l'exercice.",
    )

    # ── NOTE 13 — Capital (valeur nominale + 2 actionnaires) ──────────────
    cap_nominale = fields.Float(string='Valeur nominale des actions/parts',
                                default=5000.0)
    act1_nom = fields.Char(string='Actionnaire 1 — Nom/Raison sociale')
    act1_ifu = fields.Char(string='Actionnaire 1 — IFU')
    act1_nationalite = fields.Char(string='Actionnaire 1 — Nationalité')
    act1_pays = fields.Char(string='Actionnaire 1 — Pays de résidence')
    act1_nombre = fields.Integer(string="Actionnaire 1 — Nombre d'actions")
    act2_nom = fields.Char(string='Actionnaire 2 — Nom/Raison sociale')
    act2_ifu = fields.Char(string='Actionnaire 2 — IFU')
    act2_nationalite = fields.Char(string='Actionnaire 2 — Nationalité')
    act2_pays = fields.Char(string='Actionnaire 2 — Pays de résidence')
    act2_nombre = fields.Integer(string="Actionnaire 2 — Nombre d'actions")

    # ── NOTE 27B — Effectifs et masse salariale (nationaux M/F) ───────────
    # 4 catégories : 1=cadres sup, 2=techn.sup/cadres moyens, 3=techn/maîtrise,
    # 4=employés/manœuvres. Effectifs M/F + masse salariale M/F.
    e27_c1_em = fields.Integer(string='Cat.1 Cadres sup — Effectif M')
    e27_c1_ef = fields.Integer(string='Cat.1 — Effectif F')
    e27_c1_mm = fields.Float(string='Cat.1 — Masse M')
    e27_c1_mf = fields.Float(string='Cat.1 — Masse F')
    e27_c2_em = fields.Integer(string='Cat.2 Techniciens sup — Effectif M')
    e27_c2_ef = fields.Integer(string='Cat.2 — Effectif F')
    e27_c2_mm = fields.Float(string='Cat.2 — Masse M')
    e27_c2_mf = fields.Float(string='Cat.2 — Masse F')
    e27_c3_em = fields.Integer(string='Cat.3 Agents de maîtrise — Effectif M')
    e27_c3_ef = fields.Integer(string='Cat.3 — Effectif F')
    e27_c3_mm = fields.Float(string='Cat.3 — Masse M')
    e27_c3_mf = fields.Float(string='Cat.3 — Masse F')
    e27_c4_em = fields.Integer(string='Cat.4 Employés/manœuvres — Effectif M')
    e27_c4_ef = fields.Integer(string='Cat.4 — Effectif F')
    e27_c4_mm = fields.Float(string='Cat.4 — Masse M')
    e27_c4_mf = fields.Float(string='Cat.4 — Masse F')
    e27_ext_em = fields.Integer(string='Personnel extérieur — Effectif M')
    e27_ext_masse = fields.Float(string='Personnel extérieur — Facturation')

    # ── NOTE 31 — Exercices antérieurs N-2 / N-3 / N-4 (saisie) ───────────
    # N et N-1 sont calculés automatiquement par le module.
    n31_capital_n2 = fields.Float(string='N-2 Capital social')
    n31_capital_n3 = fields.Float(string='N-3 Capital social')
    n31_capital_n4 = fields.Float(string='N-4 Capital social')
    n31_ca_n2 = fields.Float(string="N-2 Chiffre d'affaires HT")
    n31_ca_n3 = fields.Float(string="N-3 Chiffre d'affaires HT")
    n31_ca_n4 = fields.Float(string="N-4 Chiffre d'affaires HT")
    n31_rao_n2 = fields.Float(string='N-2 RAO')
    n31_rao_n3 = fields.Float(string='N-3 RAO')
    n31_rao_n4 = fields.Float(string='N-4 RAO')
    n31_impot_n2 = fields.Float(string='N-2 Impôt sur le résultat')
    n31_impot_n3 = fields.Float(string='N-3 Impôt sur le résultat')
    n31_impot_n4 = fields.Float(string='N-4 Impôt sur le résultat')
    n31_resnet_n2 = fields.Float(string='N-2 Résultat net')
    n31_resnet_n3 = fields.Float(string='N-3 Résultat net')
    n31_resnet_n4 = fields.Float(string='N-4 Résultat net')
    n31_eff_n2 = fields.Integer(string='N-2 Effectif moyen')
    n31_eff_n3 = fields.Integer(string='N-3 Effectif moyen')
    n31_eff_n4 = fields.Integer(string='N-4 Effectif moyen')
    n31_masse_n2 = fields.Float(string='N-2 Masse salariale')
    n31_masse_n3 = fields.Float(string='N-3 Masse salariale')
    n31_masse_n4 = fields.Float(string='N-4 Masse salariale')

    @api.model
    def _get_for_company(self, company):
        """Retourne (en la créant si besoin) la config de la société."""
        cfg = self.search([('company_id', '=', company.id)], limit=1)
        if not cfg:
            cfg = self.create({'company_id': company.id})
        return cfg

    def action_open_company_config(self):
        """Ouvre (ou crée) la config de la société courante."""
        cfg = self._get_for_company(self.env.company)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'ecf.dgi.config',
            'res_id': cfg.id,
            'view_mode': 'form',
            'target': 'current',
        }
