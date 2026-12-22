# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero

APPROVER_GROUP = 'avance_achat.group_avance_approver'
ADMIN_GROUP = 'avance_achat.group_avance_admin'


class AvanceAchat(models.Model):
    _name = 'avance.achat'
    _description = "Demande d'achat direct"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'request_date desc, id desc'

    name = fields.Char(string="Reference", required=True, copy=False,
                       readonly=True, default='/', index=True)
    state = fields.Selection([
        ('draft', "Brouillon"),
        ('to_approve', "A autoriser"),
        ('approved', "A receptionner"),
        ('received', "Receptionnee"),
        ('closed', "Cloturee"),
        ('refused', "Refusee"),
        ('cancelled', "Annulee"),
    ], string="Etat", default='draft', required=True, tracking=True,
        index=True, copy=False)

    # --- Demande --------------------------------------------------------
    requester_id = fields.Many2one(
        'res.users', string="Demandeur", required=True, tracking=True,
        default=lambda self: self.env.user)
    request_date = fields.Date(
        string="Date de la demande", default=fields.Date.context_today,
        required=True, tracking=True)
    nature_id = fields.Many2one(
        'avance.achat.nature', string="Nature de l'achat", tracking=True)
    reason = fields.Selection([
        ('denree_fraiche', "Denree fraiche ou perissable"),
        ('petit_fournisseur', "Petit fournisseur ou vendeur de marche"),
        ('urgence', "Urgence"),
        ('indisponibilite', "Indisponibilite chez les fournisseurs references"),
        ('autre', "Autre"),
    ], string="Motif du recours a l'achat direct", required=True,
        tracking=True)
    reason_note = fields.Text(string="Precisions sur le motif")
    origin = fields.Char(
        string="Origine", readonly=True, copy=False,
        help="D'ou vient cette demande lorsqu'elle n'a pas ete saisie a la "
             "main : reapprovisionnement pilote, par exemple.")
    destination_partner_id = fields.Many2one(
        'res.partner', string="Destination",
        domain="[('is_delivery_destination', '=', True)]",
        help="Service ou point de vente destinataire des articles.")
    warehouse_id = fields.Many2one(
        'stock.warehouse', string="Entrepot",
        help="Entrepot de reception. A defaut, le type de reception "
             "configure sur la societe est utilise.")
    amount_estimated = fields.Monetary(
        string="Montant estime", tracking=True, currency_field='currency_id',
        compute='_compute_amount_estimated', store=True, readonly=False,
        help="Calcule a partir des lignes. Modifiable si l'estimation "
             "retenue differe du total des prix indicatifs.")
    note = fields.Text(string="Remarques")

    # --- Autorisation ---------------------------------------------------
    amount_authorized = fields.Monetary(
        string="Montant maximum autorise", tracking=True, readonly=True,
        copy=False, currency_field='currency_id')
    approver_id = fields.Many2one('res.users', string="Autorisee par",
                                  readonly=True, copy=False)
    approve_date = fields.Datetime(string="Date d'autorisation",
                                   readonly=True, copy=False)
    refuse_reason = fields.Text(string="Motif du refus", readonly=True,
                                copy=False)

    # --- Lignes et montants ---------------------------------------------
    line_ids = fields.One2many('avance.achat.line', 'avance_id',
                               string="Articles demandes", copy=False)
    amount_total = fields.Monetary(
        string="Montant total", compute='_compute_amounts', store=True,
        currency_field='currency_id')
    amount_invoiced = fields.Monetary(
        string="Montant facture", compute='_compute_amounts', store=True,
        currency_field='currency_id')

    # --- Reception ------------------------------------------------------
    picking_ids = fields.One2many('stock.picking', 'avance_id',
                                  string="Receptions", readonly=True)
    picking_count = fields.Integer(compute='_compute_counts')
    receipt_user_id = fields.Many2one('res.users', string="Receptionne par",
                                      readonly=True, copy=False)
    receipt_date = fields.Datetime(string="Date de reception", readonly=True,
                                   copy=False)
    receipt_conform = fields.Boolean(
        string="Reception conforme", default=True, copy=False)
    receipt_note = fields.Text(string="Observations de reception", copy=False)
    receipt_status = fields.Selection([
        ('none', "Rien a receptionner"),
        ('pending', "En attente"),
        ('partial', "Partielle"),
        ('full', "Complete"),
    ], string="Etat de reception", compute='_compute_statuses', store=True)

    # --- Facturation ----------------------------------------------------
    bill_ids = fields.One2many('account.move', 'avance_id',
                               string="Factures fournisseurs", readonly=True)
    bill_count = fields.Integer(compute='_compute_counts')
    payment_ids = fields.Many2many(
        'account.payment', string="Paiements", compute='_compute_payments')
    payment_count = fields.Integer(compute='_compute_payments')
    amount_residual = fields.Monetary(
        string="Reste a payer", compute='_compute_payments',
        currency_field='currency_id',
        help="Solde des factures comptabilisees rattachees a cette demande.")
    invoice_status = fields.Selection([
        ('no', "Rien a facturer"),
        ('to_invoice', "A facturer"),
        ('partial', "Partiellement facturee"),
        ('invoiced', "Entierement facturee"),
    ], string="Etat de facturation", compute='_compute_statuses', store=True)

    company_id = fields.Many2one(
        'res.company', string="Societe", required=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id', readonly=True)

    # ------------------------------------------------------------------
    # Calculs
    # ------------------------------------------------------------------
    @api.depends('line_ids.price_subtotal', 'line_ids.amount_invoiced')
    def _compute_amounts(self):
        for avance in self:
            avance.amount_total = sum(avance.line_ids.mapped('price_subtotal'))
            avance.amount_invoiced = sum(
                avance.line_ids.mapped('amount_invoiced'))

    @api.depends('line_ids.price_subtotal')
    def _compute_amount_estimated(self):
        """L'estimation suit les lignes tant que personne ne l'a forcee :
        une demande generee depuis le reapprovisionnement arrive ainsi
        chiffree, sans ressaisie."""
        for avance in self:
            avance.amount_estimated = sum(
                avance.line_ids.mapped('price_subtotal'))

    @api.depends('picking_ids', 'bill_ids')
    def _compute_counts(self):
        for avance in self:
            avance.picking_count = len(avance.picking_ids)
            avance.bill_count = len(avance.bill_ids)

    @api.depends('bill_ids.state', 'bill_ids.amount_residual',
                 'bill_ids.line_ids.matched_debit_ids',
                 'bill_ids.line_ids.matched_credit_ids')
    def _compute_payments(self):
        """Paiements rattaches aux factures de la demande, remontes par le
        lettrage. On passe par les rapprochements plutot que par un champ
        de raccourci : c'est la seule voie stable d'une version a l'autre.
        """
        for avance in self:
            payments = self.env['account.payment']
            residual = 0.0
            for bill in avance.bill_ids:
                if bill.state == 'cancel':
                    continue
                partials = (bill.line_ids.matched_debit_ids
                            | bill.line_ids.matched_credit_ids)
                lines = partials.debit_move_id | partials.credit_move_id
                payments |= lines.payment_id
                if bill.state == 'posted':
                    residual += bill.amount_residual
            avance.payment_ids = payments
            avance.payment_count = len(payments)
            avance.amount_residual = residual

    def action_view_payments(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Paiements"),
            'res_model': 'account.payment',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.payment_ids.ids)],
        }

    @api.depends('line_ids.quantity', 'line_ids.qty_received',
                 'line_ids.qty_invoiced')
    def _compute_statuses(self):
        for avance in self:
            lines = avance.line_ids
            rounding = avance._rounding()
            if not lines:
                avance.receipt_status = 'none'
                avance.invoice_status = 'no'
                continue
            ordered = sum(lines.mapped('quantity'))
            received = sum(lines.mapped('qty_received'))
            invoiced = sum(lines.mapped('qty_invoiced'))
            if float_is_zero(received, precision_rounding=rounding):
                avance.receipt_status = 'pending'
            elif float_compare(received, ordered,
                               precision_rounding=rounding) >= 0:
                avance.receipt_status = 'full'
            else:
                avance.receipt_status = 'partial'
            if float_is_zero(invoiced, precision_rounding=rounding):
                avance.invoice_status = 'to_invoice'
            elif float_compare(invoiced, received,
                               precision_rounding=rounding) >= 0:
                avance.invoice_status = 'invoiced'
            else:
                avance.invoice_status = 'partial'

    @api.constrains('amount_estimated')
    def _check_amount_estimated(self):
        for avance in self:
            if avance.amount_estimated < 0:
                raise ValidationError(_("Le montant estime ne peut pas etre "
                                        "negatif."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'avance.achat') or '/'
        return super().create(vals_list)

    # ------------------------------------------------------------------
    # Utilitaires
    # ------------------------------------------------------------------
    def _check_group(self, group, message):
        if not self.env.user.has_group(group):
            raise UserError(message)

    def _is_avance_admin(self):
        """L'Administrateur du module cumule les roles par construction : la
        separation des fonctions ne lui est pas opposable."""
        return self.env.user.has_group(ADMIN_GROUP)

    def _rounding(self):
        return self.currency_id.rounding or 0.01

    def _close_activities(self):
        for avance in self:
            if avance.activity_ids:
                avance.activity_ids.sudo().unlink()

    # ------------------------------------------------------------------
    # Circuit
    # ------------------------------------------------------------------
    def action_confirm(self):
        for avance in self:
            if avance.state != 'draft':
                raise UserError(_("Seule une demande en brouillon peut etre "
                                  "soumise."))
            if not avance.line_ids.filtered(lambda l: l.quantity > 0):
                raise UserError(_("Ajoutez au moins un article a la demande."))
            avance._check_receipt_configuration()
            avance.state = 'to_approve'
            avance._notify_approvers()
            avance._check_price_abnormal()
            avance.message_post(body=_(
                "Demande soumise par %(u)s.", u=self.env.user.name))

    def _notify_approvers(self):
        self.ensure_one()
        group = self.env.ref(APPROVER_GROUP, raise_if_not_found=False)
        if not group:
            return
        for user in group.user_ids:
            if user.id == self.requester_id.id:
                continue
            self.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=_("Autoriser une demande d'achat direct"),
                note=_("Demande %(n)s : %(amt).0f.",
                       n=self.name, amt=self.amount_total))

    def _check_approver_rights(self):
        """Qui a le droit d'autoriser. Point d'extension : un circuit
        d'approbation dynamique peut designer d'autres approbateurs que le
        role statique."""
        self._check_group(APPROVER_GROUP,
                          _("Action reservee aux valideurs."))

    def action_approve(self):
        self._check_approver_rights()
        for avance in self:
            if avance.state != 'to_approve':
                raise UserError(_("Seule une demande a autoriser peut etre "
                                  "approuvee."))
            if not avance._is_avance_admin() \
                    and avance.requester_id.id == self.env.uid:
                raise UserError(_(
                    "Separation des fonctions : Demandeur different du "
                    "Valideur.\n\n"
                    "Vous avez etabli cette demande : elle doit etre "
                    "autorisee par une autre personne habilitee."))
            # Verifier AVANT d'ecrire : une erreur levee apres annulerait la
            # transaction entiere, et l'autorisation serait perdue sans que
            # l'utilisateur comprenne pourquoi l'etat n'a pas bouge.
            avance._check_receipt_configuration()
            amount = avance.amount_authorized or avance.amount_total
            avance.write({
                'state': 'approved',
                'amount_authorized': amount,
                'approver_id': self.env.uid,
                'approve_date': fields.Datetime.now(),
            })
            avance._close_activities()
            picking = avance._create_receipt_picking()
            body = _("Demande autorisee par %(u)s : montant maximum "
                     "%(amt).0f.", u=self.env.user.name, amt=amount)
            if picking:
                body += _("\nReception %(r)s creee, en attente de "
                          "validation.", r=picking.name)
            avance.message_post(body=body)

    def action_refuse(self):
        self.ensure_one()
        self._check_group(APPROVER_GROUP,
                          _("Action reservee aux valideurs."))
        if self.state not in ('to_approve', 'approved'):
            raise UserError(_("Cette demande ne peut plus etre refusee."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Refuser la demande"),
            'res_model': 'avance.achat.refuse.wizard',
            'view_mode': 'form', 'target': 'new',
            'context': {'default_avance_id': self.id, 'default_mode': 'refuse'},
        }

    def _apply_refusal(self, reason):
        self.ensure_one()
        self.write({'state': 'refused', 'refuse_reason': reason})
        self._close_activities()
        self.message_post(body=_("Demande refusee par %(u)s.\nMotif : %(r)s",
                                 u=self.env.user.name, r=reason))

    # --- Reception ------------------------------------------------------
    def _check_receipt_configuration(self):
        """Sans destination de reception, l'autorisation echouerait plus
        tard : autant le dire des la confirmation."""
        self.ensure_one()
        storable = self.line_ids.filtered(
            lambda l: l.quantity > 0 and l._is_storable())
        if not storable:
            return
        if self.warehouse_id.in_type_id                 or self.company_id.avance_picking_type_id:
            return
        raise UserError(_(
            "Cette demande porte des articles suivis en stock : renseignez "
            "l'entrepot de reception, ou configurez le type de reception par "
            "defaut sur la societe %(c)s (onglet « Achats directs »).",
            c=self.company_id.name))

    def _receipt_picking_type(self):
        """Type de reception et emplacements retenus pour la demande."""
        self.ensure_one()
        picking_type = (self.warehouse_id.in_type_id
                        or self.company_id.avance_picking_type_id)
        if not picking_type:
            raise UserError(_(
                "Impossible de generer la reception : aucun type d'operation "
                "de reception n'est determine.\n\n"
                "Renseignez l'entrepot sur la demande, ou le type de "
                "reception par defaut sur la societe %(c)s (onglet "
                "« Achats directs »).", c=self.company_id.name))
        location_src = (picking_type.default_location_src_id
                        or self.env.ref('stock.stock_location_suppliers',
                                        raise_if_not_found=False))
        location_dest = picking_type.default_location_dest_id
        if not location_src or not location_dest:
            raise UserError(_(
                "Emplacements source ou destination introuvables sur le type "
                "de reception %(t)s.", t=picking_type.display_name))
        return picking_type, location_src, location_dest

    def _prepare_receipt_move_vals(self, line, quantity, location_src,
                                   location_dest):
        self.ensure_one()
        return {
            'description_picking': line.name or '',
            'product_id': line.product_id.id,
            'product_uom_qty': quantity,
            'product_uom': line.product_uom_id.id,
            'location_id': location_src.id,
            'location_dest_id': location_dest.id,
            'company_id': self.company_id.id,
            'avance_line_id': line.id,
        }

    def _create_receipt_picking(self, qty_by_line=None):
        """Genere la reception EN ATTENTE des articles stockables.

        Elle n'est pas validee : c'est le receptionnaire qui la validera,
        avec les quantites reellement recues.

        `qty_by_line` ({ligne: quantite}) permet de ne generer qu'une partie
        des articles, par exemple ceux ajoutes par une correction. A defaut,
        toutes les lignes stockables a quantite positive sont reprises.
        """
        self.ensure_one()
        if qty_by_line is None:
            qty_by_line = {
                line: line.quantity for line in self.line_ids
                if line.quantity > 0 and line._is_storable()}
            if not qty_by_line:
                # Cas legitime : prestations ou articles non suivis en
                # stock. On le dit, sinon l'absence de bordereau reste
                # inexpliquee.
                self.message_post(body=_(
                    "Aucune reception generee : aucun article de la demande "
                    "n'est suivi en stock. Verifiez le type des articles si "
                    "vous attendiez un bordereau."))
                return self.env['stock.picking']
        if not qty_by_line:
            return self.env['stock.picking']
        picking_type, location_src, location_dest = (
            self._receipt_picking_type())
        picking = self.env['stock.picking'].sudo().create({
            'picking_type_id': picking_type.id,
            'location_id': location_src.id,
            'location_dest_id': location_dest.id,
            'origin': self.name,
            'partner_id': self.destination_partner_id.id or False,
            'company_id': self.company_id.id,
            'avance_id': self.id,
            'move_ids': [
                (0, 0, self._prepare_receipt_move_vals(
                    line, qty, location_src, location_dest))
                for line, qty in qty_by_line.items()],
        })
        picking.action_confirm()
        return picking

    def _add_receipt_moves(self, qty_by_line):
        """Ajoute des articles a recevoir : sur la reception encore ouverte
        s'il y en a une, sinon sur une nouvelle reception en attente.

        Renvoie le transfert utilise, avec `True` en second si celui-ci
        vient d'etre cree."""
        self.ensure_one()
        if not qty_by_line:
            return self.env['stock.picking'], False
        picking = self.picking_ids.filtered(
            lambda p: p.state not in ('done', 'cancel'))[:1]
        if not picking:
            return self._create_receipt_picking(qty_by_line), True
        moves = self.env['stock.move'].sudo().create([
            dict(self._prepare_receipt_move_vals(
                line, qty, picking.location_id, picking.location_dest_id),
                picking_id=picking.id)
            for line, qty in qty_by_line.items()])
        moves._action_confirm()
        moves._action_assign()
        return picking, False

    def _register_receipt(self, picking):
        """Appele quand une reception rattachee a la demande est validee :
        la demande passe d'elle-meme en « Receptionnee »."""
        self.ensure_one()
        if self.state != 'approved':
            return
        self.write({
            'state': 'received',
            'receipt_user_id': self.env.uid,
            'receipt_date': fields.Datetime.now(),
        })
        self.message_post(body=_(
            "Reception %(r)s validee par %(u)s : la demande passe en "
            "« Receptionnee ».", r=picking.name, u=self.env.user.name))

    def _check_receipt_segregation(self):
        """Le demandeur ne valide pas lui-meme la reception de ce qu'il a
        demande."""
        self.ensure_one()
        if not self.company_id.avance_receipt_segregation:
            return
        if self._is_avance_admin():
            return
        if self.requester_id.id == self.env.uid:
            raise UserError(_(
                "Separation des fonctions : Receptionnaire different du "
                "Demandeur.\n\n"
                "Vous avez etabli la demande %(n)s : la reception doit etre "
                "validee par une autre personne.", n=self.name))

    def action_correct(self):
        """Correction exceptionnelle d'une demande deja engagee, reservee a
        l'Administrateur du module."""
        self.ensure_one()
        if not self._is_avance_admin():
            raise UserError(_(
                "La correction d'une demande est reservee a l'Administrateur "
                "du module."))
        if self.state not in ('to_approve', 'approved', 'received'):
            raise UserError(_(
                "Une demande dans cet etat ne peut plus etre corrigee."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Corriger la demande"),
            'res_model': 'avance.achat.correction.wizard',
            'view_mode': 'form', 'target': 'new',
            'context': {'default_avance_id': self.id},
        }

    def action_view_pickings(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Receptions"),
            'res_model': 'stock.picking',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.picking_ids.ids)],
        }

    # --- Facturation ----------------------------------------------------
    def _remaining_by_partner(self):
        """Reste a facturer, regroupe par fournisseur.

        Renvoie {fournisseur: [(ligne, quantite restante), ...]}.
        """
        self.ensure_one()
        rounding = self._rounding()
        by_partner = {}
        for line in self.line_ids:
            remaining = line.qty_received - line.qty_invoiced
            if float_compare(remaining, 0.0,
                             precision_rounding=rounding) <= 0:
                continue
            if not line.partner_id:
                continue
            by_partner.setdefault(line.partner_id, []).append(
                (line, remaining))
        return by_partner

    def action_create_bill(self):
        """Ouvre l'assistant de chargement d'une facture : on choisit le
        fournisseur, et seules ses lignes sont chargees. On recommence pour
        le fournisseur suivant."""
        self.ensure_one()
        if self.state not in ('approved', 'received', 'closed'):
            raise UserError(_("La demande doit etre autorisee avant d'etre "
                              "facturee."))
        by_partner = self._remaining_by_partner()
        if not by_partner:
            unpriced = self.line_ids.filtered(
                lambda l: not l.partner_id
                and l.qty_received > l.qty_invoiced)
            if unpriced:
                raise UserError(_(
                    "Aucun fournisseur n'est renseigne sur les lignes "
                    "suivantes :\n%(l)s",
                    l="\n".join("- %s" % l.name for l in unpriced)))
            raise UserError(_(
                "Rien a facturer : aucune quantite recue ne reste en attente "
                "de facture. Validez d'abord la reception."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Charger une facture fournisseur"),
            'res_model': 'avance.achat.bill.wizard',
            'view_mode': 'form', 'target': 'new',
            'context': {'default_avance_id': self.id},
        }

    def _create_bill_for_partner(self, partner):
        """Charge une facture fournisseur en brouillon pour ce seul
        fournisseur, avec ses quantites recues restant a facturer."""
        self.ensure_one()
        entries = self._remaining_by_partner().get(partner)
        if not entries:
            raise UserError(_(
                "Rien a facturer pour %(p)s sur cette demande.",
                p=partner.display_name))
        bill = self.env['account.move'].create({
            'move_type': 'in_invoice',
            'partner_id': partner.id,
            'invoice_date': fields.Date.context_today(self),
            'ref': self.name,
            'company_id': self.company_id.id,
            'avance_id': self.id,
            'invoice_line_ids': [
                (0, 0, line._prepare_bill_line_vals(qty))
                for line, qty in entries],
        })
        self.message_post(body=_(
            "Facture %(b)s chargee en brouillon pour %(p)s (%(n)s ligne(s)).",
            b=bill.display_name, p=partner.display_name, n=len(entries)))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Facture fournisseur"),
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': bill.id,
        }

    def action_view_bills(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Factures fournisseurs"),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.bill_ids.ids)],
        }

    # --- Cloture et annulation ------------------------------------------
    def action_close(self):
        for avance in self:
            if avance.state != 'received':
                raise UserError(_("Seule une demande receptionnee peut etre "
                                  "cloturee."))
            avance.state = 'closed'
            avance.message_post(body=_("Demande cloturee par %(u)s.",
                                       u=self.env.user.name))

    def _try_auto_close(self):
        """Cloture la demande des que tout est facture et integralement paye.

        Appele depuis le lettrage : c'est le moment ou une facture bascule
        reellement en payee.
        """
        for avance in self.sudo():
            if avance.state != 'received':
                continue
            if avance.invoice_status != 'invoiced':
                continue
            bills = avance.bill_ids.filtered(lambda b: b.state == 'posted')
            if not bills:
                continue
            if any(b.payment_state not in ('paid', 'reversed')
                   for b in bills):
                continue
            avance.state = 'closed'
            avance.message_post(body=_(
                "Demande cloturee automatiquement : les %(n)s facture(s) "
                "rattachee(s) sont integralement payees.", n=len(bills)))

    def action_cancel(self):
        for avance in self:
            if avance.state in ('received', 'closed'):
                raise UserError(_("Une demande receptionnee ne peut plus etre "
                                  "annulee."))
            if avance.bill_ids:
                raise UserError(_(
                    "Des factures sont rattachees a cette demande : "
                    "annulez-les d'abord."))
            to_cancel = avance.picking_ids.filtered(
                lambda p: p.state not in ('done', 'cancel'))
            if to_cancel:
                to_cancel.action_cancel()
            avance.state = 'cancelled'
            avance._close_activities()

    def action_reset_draft(self):
        for avance in self:
            if avance.state not in ('refused', 'cancelled', 'to_approve'):
                raise UserError(_("Cette demande ne peut pas revenir en "
                                  "brouillon."))
            avance.write({'state': 'draft', 'refuse_reason': False})

    # ------------------------------------------------------------------
    # Alertes
    # ------------------------------------------------------------------
    def _create_alert(self, alert_type, severity, description):
        self.ensure_one()
        if 'purchase.alert' not in self.env:
            return
        self.env['purchase.alert'].sudo().create({
            'alert_type': alert_type,
            'severity': severity,
            'description': description,
            'avance_id': self.id,
            'company_id': self.company_id.id,
        })

    def _check_price_abnormal(self):
        """Prix unitaire s'ecartant nettement du tarif fournisseur connu."""
        self.ensure_one()
        if 'purchase.alert' not in self.env:
            return
        Alert = self.env['purchase.alert'].sudo()
        threshold_pct = Alert._get_float('avance_price_deviation_pct', 30.0)
        SupplierInfo = self.env['product.supplierinfo'].sudo()
        for line in self.line_ids:
            if not line.product_id or line.price_unit <= 0:
                continue
            info = SupplierInfo.search([
                ('product_tmpl_id', '=', line.product_id.product_tmpl_id.id),
            ], limit=1, order='create_date desc')
            if not info or info.price <= 0:
                continue
            deviation = abs(line.price_unit - info.price) / info.price * 100
            if deviation <= threshold_pct:
                continue
            self._create_alert('avance_price_abnormal', 'warning', _(
                "Prix unitaire anormal sur la demande %(n)s.\n"
                "Produit : %(p)s\nPrix demande : %(price).2f\n"
                "Prix de reference : %(ref).2f\nEcart : %(dev).0f%% "
                "(seuil : %(th).0f%%)",
                n=self.name, p=line.product_id.display_name,
                price=line.price_unit, ref=info.price, dev=deviation,
                th=threshold_pct))
