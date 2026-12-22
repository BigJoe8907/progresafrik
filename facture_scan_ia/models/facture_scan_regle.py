# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Command

from . import moteur_ia


class FactureScanRegle(models.Model):
    """Imputation imposee par le comptable, prioritaire sur la proposition de l'IA.

    Une regle s'applique a une ligne quand chacun de ses criteres renseignes
    correspond : fournisseur, mot-cle (cherche dans le libelle de la ligne ou
    le nom du fournisseur), type de depense lu par l'IA. Entre plusieurs
    regles applicables, la plus precise l'emporte (fournisseur, puis mot-cle,
    puis type), puis la premiere dans l'ordre de la liste.

    Les regles « proposees » sont deduites des corrections du comptable sur
    les factures scannees : elles ne s'appliquent qu'une fois validees.
    """
    _name = 'facture.scan.regle'
    _description = "Regle d'imputation du scan IA"
    _order = 'sequence, id'
    _check_company_auto = True

    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    etat = fields.Selection(
        selection=[
            ('proposee', "A valider"),
            ('validee', "En service"),
            ('rejetee', "Rejetee"),
        ],
        string="Etat", required=True, default='validee',
        help="Une regle proposee (deduite d'une correction) ne s'applique "
             "qu'une fois validee. Une regle rejetee n'est plus proposee.")
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company)
    partner_id = fields.Many2one(
        'res.partner', string="Fournisseur", check_company=True,
        domain="[('is_company', '=', True)]",
        help="La regle ne vaut que pour les factures de ce fournisseur.")
    type_facture = fields.Selection(
        selection=moteur_ia.TYPES_FACTURE, string="Type de depense",
        help="Type de depense detecte par l'IA.")
    mot_cle = fields.Char(
        string="Mot-cle",
        help="Texte recherche (sans tenir compte des majuscules) dans le "
             "libelle de la ligne ou le nom du fournisseur. Ex. : CANAL, "
             "carburant, SBEE.")
    account_id = fields.Many2one(
        'account.account', string="Compte", check_company=True,
        domain="[('account_type', 'not in', ('asset_receivable', 'liability_payable', 'asset_cash', 'liability_credit_card', 'off_balance'))]")
    tax_ids = fields.Many2many(
        'account.tax', string="Taxes", check_company=True,
        domain="[('type_tax_use', '=', 'purchase')]",
        help="Si renseigne, remplace les taxes deduites de la facture.")
    sans_taxes = fields.Boolean(
        string="Sans taxes",
        help="Les lignes concernees sont saisies sans aucune taxe (par exemple "
             "facture non normalisee : TVA non deductible).")
    product_id = fields.Many2one(
        'product.product', string="Categorie de depense", check_company=True,
        domain="[('can_be_expensed', '=', True)]",
        help="Categorie posee sur les notes de frais concernees.")
    note = fields.Char(string="Commentaire")
    nb_corrections = fields.Integer(
        string="Corrections", readonly=True,
        help="Nombre de factures validees ou le comptable a fait cette correction.")
    facture_id = fields.Many2one(
        'account.move', string="Derniere facture corrigee", readonly=True,
        index='btree_not_null', ondelete='set null')

    @api.constrains('type_facture', 'mot_cle', 'partner_id', 'account_id', 'product_id', 'tax_ids', 'sans_taxes')
    def _check_regle(self):
        for regle in self:
            if not (regle.type_facture or regle.mot_cle or regle.partner_id):
                raise ValidationError(self.env._(
                    "Une regle doit porter sur un fournisseur, un type de depense "
                    "ou un mot-cle."))
            if not (regle.account_id or regle.product_id or regle.tax_ids or regle.sans_taxes):
                raise ValidationError(self.env._(
                    "Une regle doit imposer au moins un compte, des taxes (ou leur "
                    "absence) ou une categorie de depense."))
            if regle.sans_taxes and regle.tax_ids:
                raise ValidationError(self.env._(
                    "Une regle « Sans taxes » ne peut pas imposer de taxes."))

    @api.depends('partner_id', 'type_facture', 'mot_cle')
    def _compute_display_name(self):
        types = dict(moteur_ia.TYPES_FACTURE)
        for regle in self:
            morceaux = [regle.partner_id.name or '', types.get(regle.type_facture, ''), regle.mot_cle or '']
            regle.display_name = " / ".join(m for m in morceaux if m)

    # ------------------------------------------------------------------
    # Application
    # ------------------------------------------------------------------
    def _criteres(self):
        """Criteres d'application, pour reconnaitre deux regles equivalentes."""
        self.ensure_one()
        return (
            self.company_id.id,
            self.partner_id.commercial_partner_id.id,
            (self.mot_cle or '').strip().lower(),
            self.type_facture or False,
        )

    def _s_applique(self, type_facture, texte, partenaire):
        self.ensure_one()
        if self.partner_id and self.partner_id.commercial_partner_id != partenaire.commercial_partner_id:
            return False
        if self.mot_cle and self.mot_cle.strip().lower() not in texte:
            return False
        if self.type_facture and self.type_facture != type_facture:
            return False
        return bool(self.partner_id or self.mot_cle or self.type_facture)

    def _precision(self):
        self.ensure_one()
        return (4 if self.partner_id else 0) + (2 if self.mot_cle else 0) + (1 if self.type_facture else 0)

    # ------------------------------------------------------------------
    # Regles proposees
    # ------------------------------------------------------------------
    def action_valider(self):
        """Met en service les regles proposees. Une regle en service portant
        exactement sur les memes criteres est archivee : la nouvelle la remplace."""
        a_valider = self.filtered(lambda r: r.etat != 'validee')
        criteres = {regle._criteres() for regle in a_valider}
        # Les regles de categorie de depense (notes de frais) ne sont pas
        # concernees : une regle proposee n'en porte jamais.
        remplacees = self.search([
            ('id', 'not in', a_valider.ids),
            ('company_id', 'in', a_valider.company_id.ids),
            ('etat', '=', 'validee'),
            ('product_id', '=', False),
        ]).filtered(lambda r: r._criteres() in criteres)
        remplacees.active = False
        a_valider.etat = 'validee'
        return True

    @api.model
    def _proposer(self, facture, fournisseur, mot_cle, compte, taxes, sans_taxes=False):
        """Propose (ou compte une fois de plus) la regle deduite d'une
        correction. Renvoie la regle si elle est nouvelle ou vient d'etre
        comptee, sinon une regle vide.

        :param compte: compte corrige, ou vide s'il n'a pas ete corrige
        :param taxes: taxes corrigees, ou vides si elles n'ont pas ete corrigees
        :param sans_taxes: le comptable a retire toutes les taxes
        """
        mot_cle = (mot_cle or '').strip()
        criteres = (facture.company_id.id, fournisseur.id, mot_cle.lower(), False)
        meme_criteres = self.with_context(active_test=False).search([
            ('company_id', '=', facture.company_id.id),
            ('partner_id', '=', fournisseur.id),
            ('product_id', '=', False),
        ]).filtered(lambda r: r._criteres() == criteres)

        # Une regle en service sur les memes criteres sera remplacee a la
        # validation : la proposition reprend ce qui n'a pas ete corrige.
        en_service = meme_criteres.filtered(lambda r: r.active and r.etat == 'validee')[:1]
        if en_service:
            compte = compte or en_service.account_id
            if not (taxes or sans_taxes):
                taxes, sans_taxes = en_service.tax_ids, en_service.sans_taxes

        def meme_imputation(regle):
            return (regle.account_id == compte and regle.tax_ids == taxes
                    and regle.sans_taxes == bool(sans_taxes))

        semblables = meme_criteres.filtered(meme_imputation)
        if semblables.filtered(lambda r: r.etat == 'rejetee' or (r.etat == 'validee' and r.active)):
            # Deja en service, ou refusee par le comptable : rien a proposer.
            return self.browse()
        proposee = semblables[:1]
        if proposee:
            if proposee.facture_id == facture:
                # Meme facture remise en brouillon puis revalidee.
                return self.browse()
            # Une regle archivee revient comme proposition, jamais directement
            # en service.
            proposee.write({
                'etat': 'proposee',
                'active': True,
                'nb_corrections': proposee.nb_corrections + 1,
                'facture_id': facture.id,
            })
            return proposee
        return self.create({
            'etat': 'proposee',
            'company_id': facture.company_id.id,
            'partner_id': fournisseur.id,
            'mot_cle': mot_cle or False,
            'account_id': compte.id or False,
            'tax_ids': [Command.set(taxes.ids)],
            'sans_taxes': bool(sans_taxes),
            'nb_corrections': 1,
            'facture_id': facture.id,
            'note': self.env._("Deduite de la correction de %s", facture.display_name),
        })

    def action_rejeter(self):
        self.etat = 'rejetee'
        return True
