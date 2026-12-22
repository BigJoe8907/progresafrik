# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero

ADMIN_GROUP = 'avance_achat.group_avance_admin'
CORRECTABLE_STATES = ('to_approve', 'approved', 'received')


class AvanceAchatCorrectionWizard(models.TransientModel):
    _name = 'avance.achat.correction.wizard'
    _description = "Correction d'une demande d'achat direct"

    avance_id = fields.Many2one('avance.achat', string="Demande",
                                required=True)
    reason = fields.Text(
        string="Motif de la correction", required=True,
        help="Conserve dans le fil de discussion de la demande, avec le "
             "detail de ce qui a ete modifie.")
    line_ids = fields.One2many(
        'avance.achat.correction.line', 'wizard_id', string="Lignes")

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        avance = self.env['avance.achat'].browse(
            values.get('avance_id')
            or self.env.context.get('default_avance_id'))
        if avance:
            values['line_ids'] = [(0, 0, {
                'avance_line_id': line.id,
                'product_id': line.product_id.id,
                'name': line.name,
                'product_uom_id': line.product_uom_id.id,
                'quantity': line.quantity,
                'price_unit': line.price_unit,
                'partner_id': line.partner_id.id,
            }) for line in avance.line_ids]
        return values

    def action_apply(self):
        self.ensure_one()
        if not self.env.user.has_group(ADMIN_GROUP):
            raise UserError(_(
                "La correction d'une demande est reservee a l'Administrateur "
                "du module."))
        avance = self.avance_id
        if avance.state not in CORRECTABLE_STATES:
            raise UserError(_(
                "Une demande %(s)s ne peut plus etre corrigee.",
                s=dict(avance._fields['state'].selection).get(avance.state)))

        changes = []
        to_sync = self.env['avance.achat.line']
        for wline in self.line_ids:
            if wline.avance_line_id:
                # Lu AVANT l'ecriture : le drapeau se recalcule des que la
                # ligne de la demande est modifiee.
                if wline.quantity_changed:
                    to_sync |= wline.avance_line_id
                changes += wline._apply_existing()
            else:
                line, texts = wline._apply_new()
                changes += texts
                to_sync |= line

        if not changes:
            raise UserError(_("Aucune modification saisie."))

        # La reception suit : mouvement ouvert ajuste ou annule, article
        # ajoute a la reception en attente ou nouvelle reception. Ce qui est
        # deja recu n'est jamais retouche.
        open_before = avance.picking_ids.filtered(
            lambda p: p.state not in ('done', 'cancel'))
        created = to_sync._sync_receipt()
        for picking in created:
            changes.append(_(
                "- Reception %(r)s creee pour les articles ajoutes, en "
                "attente de validation.", r=picking.name))
        for picking in open_before.filtered(lambda p: p.state == 'cancel'):
            changes.append(_(
                "- Reception %(r)s annulee : plus rien a recevoir.",
                r=picking.name))

        avance.message_post(body=_(
            "Demande corrigee par %(u)s.\nMotif : %(r)s\n\n%(c)s",
            u=self.env.user.name, r=self.reason, c="\n".join(changes)))
        return {'type': 'ir.actions.act_window_close'}


class AvanceAchatCorrectionLine(models.TransientModel):
    _name = 'avance.achat.correction.line'
    _description = "Ligne a corriger"

    wizard_id = fields.Many2one('avance.achat.correction.wizard',
                                required=True, ondelete='cascade')
    avance_line_id = fields.Many2one(
        'avance.achat.line', string="Ligne",
        help="Vide pour un article ajoute par la correction.")
    product_id = fields.Many2one('product.product', string="Article")
    name = fields.Char(string="Designation")
    product_uom_id = fields.Many2one('uom.uom', string="Unite")
    qty_received = fields.Float(related='avance_line_id.qty_received',
                                string="Recu", readonly=True)
    qty_invoiced = fields.Float(related='avance_line_id.qty_invoiced',
                                string="Facture", readonly=True)
    quantity = fields.Float(string="Quantite confirmee",
                            digits='Product Unit of Measure')
    price_unit = fields.Float(string="Prix unitaire", digits='Product Price')
    partner_id = fields.Many2one('res.partner', string="Fournisseur")
    quantity_changed = fields.Boolean(
        compute='_compute_quantity_changed')

    @api.depends('quantity', 'avance_line_id.quantity')
    def _compute_quantity_changed(self):
        for wline in self:
            line = wline.avance_line_id
            rounding = line.currency_id.rounding or 0.01
            wline.quantity_changed = bool(line) and float_compare(
                wline.quantity, line.quantity,
                precision_rounding=rounding) != 0

    @api.onchange('product_id')
    def _onchange_product_id(self):
        for wline in self:
            if wline.avance_line_id or not wline.product_id:
                continue
            wline.name = wline.product_id.display_name
            wline.product_uom_id = wline.product_id.uom_id
            if not wline.price_unit:
                wline.price_unit = wline.product_id.standard_price

    # ------------------------------------------------------------------
    # Ligne existante
    # ------------------------------------------------------------------
    def _apply_existing(self):
        """Reporte quantite, prix et fournisseur sur la ligne de la demande.
        Renvoie le detail des modifications pour le fil de discussion."""
        self.ensure_one()
        line = self.avance_line_id
        rounding = line.currency_id.rounding or 0.01
        changes = []
        if self.quantity_changed:
            self._check_quantity_floor()
            if float_is_zero(self.quantity, precision_rounding=rounding):
                changes.append(_(
                    "- %(l)s : article retire (quantite confirmee %(old)s "
                    "-> 0)", l=line.name, old=line.quantity))
            else:
                changes.append(_(
                    "- %(l)s : quantite confirmee %(old)s -> %(new)s",
                    l=line.name, old=line.quantity, new=self.quantity))
            line.quantity = self.quantity
        if float_compare(self.price_unit, line.price_unit,
                         precision_rounding=rounding) != 0:
            self._check_price()
            changes.append(_(
                "- %(l)s : prix unitaire %(old)s -> %(new)s",
                l=line.name, old=line.price_unit, new=self.price_unit))
            line.price_unit = self.price_unit
            if float_is_zero(self.price_unit, precision_rounding=rounding) \
                    and not float_is_zero(line.quantity,
                                          precision_rounding=rounding):
                changes.append(_(
                    "  (attention : prix nul, la facture sera chargee a "
                    "zero pour cet article)"))
            if not float_is_zero(line.qty_invoiced,
                                 precision_rounding=rounding):
                changes.append(_(
                    "  (attention : %(q)s deja facture au prix "
                    "precedent, les factures emises restent "
                    "inchangees)", q=line.qty_invoiced))
        if self.partner_id != line.partner_id:
            changes.append(_(
                "- %(l)s : fournisseur %(old)s -> %(new)s",
                l=line.name,
                old=line.partner_id.display_name or _("(aucun)"),
                new=self.partner_id.display_name or _("(aucun)")))
            line.partner_id = self.partner_id
        return changes

    def _check_quantity_floor(self):
        """On ne descend pas sous ce qui a deja ete recu ou facture : la
        demande deviendrait incoherente avec le stock et la comptabilite.
        Tant que rien n'est recu ni facture, zero est permis : l'article
        est retire et sa reception en attente annulee."""
        self.ensure_one()
        line = self.avance_line_id
        rounding = line.currency_id.rounding or 0.01
        if self.quantity < 0:
            raise UserError(_(
                "Ligne « %(l)s » : la quantite ne peut pas etre negative.",
                l=line.name))
        floor = max(line.qty_received, line.qty_invoiced)
        if float_compare(self.quantity, floor,
                         precision_rounding=rounding) < 0:
            raise UserError(_(
                "Ligne « %(l)s » : la quantite ne peut pas descendre sous "
                "%(f)s, deja recu ou facture.", l=line.name, f=floor))

    def _check_price(self):
        """Le prix peut etre ramene a zero (article offert, prix a preciser
        avant facturation) mais jamais negatif."""
        self.ensure_one()
        if self.price_unit < 0:
            raise UserError(_(
                "Ligne « %(l)s » : le prix unitaire ne peut pas etre "
                "negatif.", l=self.avance_line_id.name))

    # ------------------------------------------------------------------
    # Article ajoute
    # ------------------------------------------------------------------
    def _apply_new(self):
        """Cree la ligne de demande correspondant a un article ajoute.
        Renvoie la ligne creee et le detail pour le fil de discussion."""
        self.ensure_one()
        avance = self.wizard_id.avance_id
        rounding = avance._rounding()
        name = self.name or self.product_id.display_name
        if not name:
            raise UserError(_(
                "Article ajoute : renseignez l'article ou la designation."))
        if float_compare(self.quantity, 0.0,
                         precision_rounding=rounding) <= 0:
            raise UserError(_(
                "Article ajoute « %(l)s » : la quantite doit etre positive.",
                l=name))
        if self.price_unit < 0:
            raise UserError(_(
                "Article ajoute « %(l)s » : le prix unitaire ne peut pas "
                "etre negatif.", l=name))
        uom = self.product_uom_id or self.product_id.uom_id
        if not uom:
            raise UserError(_(
                "Article ajoute « %(l)s » : renseignez l'unite.", l=name))
        line = self.env['avance.achat.line'].create({
            'avance_id': avance.id,
            'product_id': self.product_id.id,
            'name': name,
            'quantity': self.quantity,
            'product_uom_id': uom.id,
            'price_unit': self.price_unit,
            'partner_id': self.partner_id.id,
            'sequence': (max(avance.line_ids.mapped('sequence') or [0])
                         + 10),
        })
        if avance.state in ('approved', 'received') and line._is_storable():
            avance._check_receipt_configuration()
        changes = [_(
            "- Article ajoute : %(l)s, %(q)s %(u)s a %(p)s (%(s)s)",
            l=name, q=self.quantity, u=uom.name, p=self.price_unit,
            s=self.partner_id.display_name or _("fournisseur non precise"))]
        if float_is_zero(self.price_unit, precision_rounding=rounding):
            changes.append(_(
                "  (attention : prix nul, la facture sera chargee a zero "
                "pour cet article)"))
        return line, changes
