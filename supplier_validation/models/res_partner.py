# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

VALIDATION_ACTIVITY_SUMMARY = "Validation fournisseur a effectuer"
SUBMITTER_GROUP = 'supplier_validation.group_supplier_submitter'
VALIDATOR_GROUP = 'supplier_validation.group_supplier_validator_director'
ADMIN_GROUP = 'supplier_validation.group_supplier_admin'


class ResPartner(models.Model):
    _inherit = 'res.partner'

    supplier_validation_state = fields.Selection(
        selection=[
            ('draft', "Brouillon"),
            ('to_validate', "A valider"),
            ('validated', "Valide"),
            ('refused', "Refuse"),
        ],
        string="Etat de validation fournisseur",
        default='draft', copy=False, tracking=True, index=True,
    )
    supplier_validated_by_id = fields.Many2one(
        'res.users', string="Valide par", readonly=True, copy=False)
    supplier_validation_date = fields.Datetime(
        string="Date de validation", readonly=True, copy=False)
    supplier_validation_refuse_reason = fields.Text(
        string="Motif du refus", readonly=True, copy=False)
    supplier_requested_by_id = fields.Many2one(
        'res.users', string="Demandeur de la creation", readonly=True,
        copy=False)
    is_supplier = fields.Boolean(
        string="Est un fournisseur",
        compute='_compute_is_supplier', store=True)
    supplier_validation_active = fields.Boolean(
        string="Validation fournisseur active",
        compute='_compute_supplier_validation_active',
        help="Vrai si la validation des fournisseurs est activee sur la "
             "societe de la fiche, ou a defaut sur la societe courante.")
    supplier_pricelist_ids = fields.One2many(
        'product.supplierinfo', 'partner_id',
        string="Liste de prix fournisseur")

    # --- Identification -------------------------------------------------
    rccm = fields.Char(
        string="RCCM", tracking=True,
        help="Numero au registre du commerce et du credit mobilier.")
    supplier_category = fields.Selection(
        selection=[
            ('denrees', "Denrees et matieres premieres"),
            ('emballages', "Emballages et consommables"),
            ('marchandises', "Marchandises destinees a la revente"),
            ('prestations', "Prestations de services"),
            ('immobilisations', "Immobilisations et equipements"),
            ('transport', "Transport et logistique"),
            ('autre', "Autre"),
        ], string="Categorie fournisseur", tracking=True)
    supplier_product_nature = fields.Char(
        string="Nature des produits ou services", tracking=True)
    is_informal_supplier = fields.Boolean(
        string="Fournisseur informel / marche", tracking=True,
        help="Petit fournisseur ou vendeur de marche sans IFU ni RCCM. "
             "L'identification fiscale n'est alors pas exigee."
             "reglement par virement n'est possible.")

    # --- Fournisseur unique ---------------------------------------------
    single_source_justification = fields.Selection(
        selection=[
            ('exclusivite', "Exclusivite"),
            ('qualite', "Qualite specifique"),
            ('technique', "Contrainte technique"),
            ('prix', "Niveau de prix"),
            ('disponibilite', "Disponibilite"),
            ('urgence', "Urgence"),
            ('absence_alternative', "Absence d'alternative raisonnable"),
        ], string="Justification du recours exclusif", tracking=True)
    single_source_note = fields.Text(string="Precisions", tracking=True)
    single_source_review_date = fields.Date(
        string="Derniere revue du recours exclusif", tracking=True)

    @api.depends('supplier_rank')
    def _compute_is_supplier(self):
        for partner in self:
            partner.is_supplier = partner.supplier_rank > 0

    @api.depends('company_id')
    @api.depends_context('company')
    def _compute_supplier_validation_active(self):
        for partner in self:
            company = partner.company_id or self.env.company
            partner.supplier_validation_active = (
                company.supplier_validation_enabled)

    def _check_validator_rights(self):
        if not self.env.user.has_group(VALIDATOR_GROUP):
            raise UserError(_(
                "Action reservee aux Directeurs et a l'Administrateur du "
                "module."))

    def _check_submitter_rights(self):
        if not self.env.user.has_group(SUBMITTER_GROUP):
            raise UserError(_(
                "Action reservee aux Soumissionnaires. Le role est defini "
                "sur la fiche utilisateur, rubrique « Validation "
                "Fournisseur »."))

    def _notify_supplier_validators(self):
        self.ensure_one()
        group = self.env.ref(VALIDATOR_GROUP, raise_if_not_found=False)
        if not group:
            return
        for user in group.user_ids:
            if user.id == self.env.uid:
                # Celui qui soumet ne peut pas valider : inutile de lui
                # planifier l'activite.
                continue
            self.activity_schedule(
                'mail.mail_activity_data_todo',
                user_id=user.id,
                summary=VALIDATION_ACTIVITY_SUMMARY,
                note=_("Le fournisseur « %(name)s » a ete soumis pour validation.",
                       name=self.display_name))

    def _close_supplier_validation_activities(self):
        todo_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        for partner in self:
            activities = partner.activity_ids.filtered(
                lambda a: a.summary == VALIDATION_ACTIVITY_SUMMARY
                and (not todo_type or a.activity_type_id == todo_type))
            if activities:
                activities.sudo().unlink()

    def _check_supplier_documents(self):
        """Exige au moins un document joint avant la soumission pour validation
        (pieces jointes de la fiche ou documents de l'app Documents)."""
        self.ensure_one()
        Attachment = self.env['ir.attachment'].sudo()
        count = Attachment.search_count([
            ('res_model', '=', 'res.partner'),
            ('res_id', '=', self.id),
            ('res_field', '=', False),
        ])
        if not count and 'documents.document' in self.env:
            Document = self.env['documents.document'].sudo()
            if 'partner_id' in Document._fields:
                count = Document.search_count([('partner_id', '=', self.id)])
        if not count:
            raise UserError(_(
                "Veuillez joindre au moins un document du fournisseur "
                "(pieces jointes de la fiche ou app Documents) avant de "
                "soumettre pour validation."))

    def _check_supplier_identification(self):
        """Verifie que la fiche porte les elements d'identification exiges
        avant de la soumettre a validation."""
        self.ensure_one()
        company = self.company_id or self.env.company
        if not company.supplier_require_identification:
            return
        missing = []
        if not self.is_informal_supplier:
            vat = (self.vat or '').strip()
            if not vat:
                missing.append(_("IFU"))
            elif not (len(vat) == 13 and vat.isdigit()):
                raise UserError(_(
                    "IFU invalide : %(v)s\n\n"
                    "L'IFU doit comporter exactement 13 chiffres. Pour un "
                    "vendeur de marche sans identification fiscale, cochez "
                    "« Fournisseur informel / marche ».", v=vat))
            if not self.rccm:
                missing.append(_("RCCM"))
        if not (self.street or self.city):
            missing.append(_("Adresse"))
        # `mobile` n'existe plus sur res.partner dans toutes les versions.
        mobile = self.mobile if 'mobile' in self._fields else False
        if not (self.phone or mobile):
            missing.append(_("Telephone"))
        if not self.supplier_category:
            missing.append(_("Categorie fournisseur"))
        if not self.supplier_product_nature:
            missing.append(_("Nature des produits ou services"))
        if not self.property_supplier_payment_term_id:
            missing.append(_("Conditions de paiement"))
        if missing:
            raise UserError(_(
                "Fiche fournisseur incomplete : %(m)s\n\n"
                "Completez ces informations avant de soumettre le "
                "fournisseur pour validation.", m=", ".join(missing)))

    def action_request_supplier_validation(self):
        self._check_submitter_rights()
        for partner in self:
            if partner.supplier_validation_state not in ('draft', 'refused'):
                raise UserError(_("Seul un fournisseur Brouillon ou Refuse peut etre soumis."))
            partner._check_supplier_identification()
            partner._check_supplier_documents()
            partner.write({
                'supplier_validation_state': 'to_validate',
                'supplier_requested_by_id': self.env.uid,
            })
            partner._notify_supplier_validators()
            partner.message_post(body=_("Fournisseur soumis pour validation par %(u)s.", u=self.env.user.name))

    def _check_supplier_segregation(self):
        """Le referencement d'un fournisseur ne doit pas pouvoir etre decide
        de bout en bout par une seule personne."""
        self.ensure_one()
        company = self.company_id or self.env.company
        if not company.supplier_strict_segregation:
            return
        # L'Administrateur du module cumule les roles par construction :
        # la separation des fonctions ne lui est pas opposable.
        if self.env.user.has_group(ADMIN_GROUP):
            return
        uid = self.env.uid
        if self.supplier_requested_by_id and self.supplier_requested_by_id.id == uid:
            raise UserError(_(
                "⛔ Separation des fonctions\n\n"
                "Fournisseur : %(p)s\n"
                "Regle : Demandeur ≠ Valideur\n\n"
                "Vous avez soumis ce fournisseur pour validation : il doit "
                "etre valide par une autre personne habilitee.",
                p=self.display_name))
        if self.create_uid and self.create_uid.id == uid:
            raise UserError(_(
                "⛔ Separation des fonctions\n\n"
                "Fournisseur : %(p)s\n"
                "Regle : Createur ≠ Valideur\n\n"
                "Vous avez cree cette fiche fournisseur : elle doit etre "
                "validee par une autre personne habilitee.",
                p=self.display_name))

    def action_validate_supplier(self):
        self._check_validator_rights()
        for partner in self:
            if partner.supplier_validation_state != 'to_validate':
                raise UserError(_("Seul un fournisseur A valider peut etre valide."))
            partner._check_supplier_segregation()
            partner.write({
                'supplier_validation_state': 'validated',
                'supplier_validated_by_id': self.env.user.id,
                'supplier_validation_date': fields.Datetime.now(),
                'supplier_validation_refuse_reason': False,
            })
            partner._close_supplier_validation_activities()
            partner.message_post(body=_("Fournisseur valide par %(u)s.", u=self.env.user.name))

    def action_refuse_supplier(self):
        self.ensure_one()
        self._check_validator_rights()
        if self.supplier_validation_state != 'to_validate':
            raise UserError(_("Seul un fournisseur A valider peut etre refuse."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Refuser le fournisseur"),
            'res_model': 'supplier.validation.refuse.wizard',
            'view_mode': 'form', 'target': 'new',
            'context': {'default_partner_id': self.id},
        }

    def _apply_supplier_refusal(self, reason):
        self.ensure_one()
        self._check_validator_rights()
        if self.supplier_validation_state != 'to_validate':
            raise UserError(_("Seul un fournisseur A valider peut etre refuse."))
        self.write({
            'supplier_validation_state': 'refused',
            'supplier_validation_refuse_reason': reason,
            'supplier_validated_by_id': False,
            'supplier_validation_date': False,
        })
        self._close_supplier_validation_activities()
        self.message_post(body=_("Fournisseur refuse par %(u)s.\nMotif : %(r)s",
                                 u=self.env.user.name, r=reason))

    def action_reset_supplier_validation(self):
        self._check_validator_rights()
        for partner in self:
            partner.write({
                'supplier_validation_state': 'draft',
                'supplier_validated_by_id': False,
                'supplier_validation_date': False,
                'supplier_validation_refuse_reason': False,
                'supplier_requested_by_id': False,
            })
            partner._close_supplier_validation_activities()
