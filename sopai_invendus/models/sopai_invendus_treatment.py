# -*- coding: utf-8 -*-
"""Traiter les invendus.

Agrège les comptages CONFIRMÉS du jour (boutique) et affecte à chaque produit
son action par défaut (fiche produit, modifiable). La quantité d'un produit
peut être FRACTIONNÉE entre plusieurs actions (assistant « Fractionner » :
une ligne par action, le total affecté restant égal à l'invendu compté).

Validation en une seule étape : « Valider les invendus » (réservé aux
validateurs désignés sur la société) génère un RETOUR par atelier
(transfo/don/destruction). La remise en vente ne génère RIEN (le produit reste
en boutique et suit le processus de vente normal). AUCUNE écriture ici : les
écritures sont générées uniquement à la validation des rubriques
Transformation / Don / Destruction.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_is_zero

from .sopai_invendus_account import CAUSES
from .product_template import INVENDUS_ACTIONS

MOVE_ACTIONS = {'transform', 'donation', 'destroy'}


class SopaiInvendusTreatment(models.Model):
    _name = 'sopai.invendus.treatment'
    _description = "Traiter les invendus"
    _inherit = ['mail.thread', 'mail.activity.mixin',
                'sopai.invendus.account.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default="/", copy=False, readonly=True, index=True)
    date = fields.Date(string="Date", default=fields.Date.context_today,
                       required=True, tracking=True)
    location_id = fields.Many2one(
        'stock.location', string="Emplacement boutique", required=True,
        default=lambda self: self._default_location(),
        domain="[('usage', '=', 'internal')]", tracking=True)
    state = fields.Selection([
        ('draft', "Brouillon"),
        ('confirmed', "Confirmé"), ('cancel', "Annulé")],
        default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('sopai.invendus.treatment.line', 'treatment_id',
                               string="Invendus à traiter", copy=False)
    distribution_warning = fields.Text(
        compute='_compute_distribution_warning',
        help="Produits dont les quantités affectées ne correspondent plus à "
             "l'invendu compté.")
    return_ids = fields.One2many('sopai.invendus.return', 'treatment_id',
                                 string="Retours générés", copy=False)
    return_count = fields.Integer(compute='_compute_return_count')
    account_move_id = fields.Many2one(
        'account.move', string="Pièce comptable", readonly=True, copy=False,
        help="Pièce OD de reclassement des remises en vente (361100 / 361000).")
    company_id = fields.Many2one('res.company', string="Société",
                                 default=lambda self: self.env.company, required=True)

    def _default_location(self):
        wh = self.env.company.boutique_warehouse_id
        return wh.lot_stock_id.id if wh and wh.lot_stock_id else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'sopai.invendus.treatment') or '/'
        return super().create(vals_list)

    @api.depends('return_ids')
    def _compute_return_count(self):
        for rec in self:
            rec.return_count = len(rec.return_ids)

    # --------------------------------------------------------- Génération
    def _counted_qty_by_product(self):
        """Invendus physiques comptés (comptages CONFIRMÉS de la date et de
        l'emplacement) : {product: qty}. Référence de la répartition."""
        self.ensure_one()
        if not self.date or not self.location_id:
            return {}
        comptages = self.env['sopai.invendus'].search([
            ('date', '=', self.date), ('location_id', '=', self.location_id.id),
            ('state', '=', 'validated')])
        qty_by_product = {}
        for line in comptages.mapped('line_ids'):
            if line.qty_physique > 0:
                qty_by_product[line.product_id] = \
                    qty_by_product.get(line.product_id, 0.0) + line.qty_physique
        return qty_by_product

    def action_generate(self):
        """Agrège les invendus physiques des comptages CONFIRMÉS du jour et
        affecte à chaque produit son action par défaut (fiche produit). Une
        seule ligne par produit : le fractionnement se fait ensuite ligne par
        ligne (bouton « Fractionner »)."""
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(_("Ce traitement n'est plus en brouillon."))
        if not self.location_id:
            raise UserError(_("Emplacement boutique manquant."))
        if not self.env['sopai.invendus'].search_count([
                ('date', '=', self.date),
                ('location_id', '=', self.location_id.id),
                ('state', '=', 'validated')]):
            raise UserError(_(
                "Aucun comptage confirmé pour le %s. Confirmez d'abord le(s) "
                "comptage(s) du jour.", self.date.strftime('%d/%m/%Y')))
        qty_by_product = self._counted_qty_by_product()
        if not qty_by_product:
            raise UserError(_("Aucun invendu physique à traiter pour cette "
                              "date."))
        self.line_ids.unlink()
        self.line_ids = [(0, 0, {
            'sequence': (index + 1) * 10,
            'product_id': product.id,
            'quantity': qty,
            'action': product.product_tmpl_id.sopai_invendus_action or 'resell',
        }) for index, (product, qty) in enumerate(
            sorted(qty_by_product.items(), key=lambda i: i[0].display_name))]

    # ------------------------------------------------------- Répartition
    def _distribution_anomalies(self):
        """Produits dont le total affecté sur les lignes diffère de l'invendu
        compté : liste de (product, compté, affecté)."""
        self.ensure_one()
        counted = self._counted_qty_by_product()
        affected = {}
        for line in self.line_ids:
            affected[line.product_id] = \
                affected.get(line.product_id, 0.0) + line.quantity
        anomalies = []
        for product in set(counted) | set(affected):
            counted_qty = counted.get(product, 0.0)
            affected_qty = affected.get(product, 0.0)
            if not float_is_zero(affected_qty - counted_qty,
                                 precision_rounding=product.uom_id.rounding):
                anomalies.append((product, counted_qty, affected_qty))
        return anomalies

    def _distribution_details(self):
        self.ensure_one()
        return "\n".join(_(
            "%(p)s : %(a)s affecté(s) pour %(c)s compté(s).",
            p=product.display_name, a=round(affected, 2), c=round(counted, 2))
            for product, counted, affected in self._distribution_anomalies())

    @api.depends('state', 'date', 'location_id', 'line_ids.product_id',
                 'line_ids.quantity')
    def _compute_distribution_warning(self):
        for rec in self:
            details = rec._distribution_details() \
                if rec.state == 'draft' and rec.line_ids else ""
            rec.distribution_warning = _(
                "La répartition ne correspond pas aux invendus comptés :\n%s",
                details) if details else ""

    def _check_distribution(self):
        self.ensure_one()
        details = self._distribution_details()
        if details:
            raise UserError(_(
                "La répartition des quantités ne correspond pas aux invendus "
                "comptés :\n%(d)s\n\nCorrigez les lignes (bouton "
                "« Fractionner ») ou relancez « Générer les invendus ».",
                d=details))

    # --------------------------------------------------------- Validation
    def _atelier_for_product(self, product):
        return product.product_tmpl_id.sopai_atelier_id

    def action_validate_direction(self):
        """Validation en une seule étape (pas de soumission préalable) : un
        RETOUR par atelier est créé pour les transfo / don / destruction. La
        remise en vente ne génère RIEN : le produit reste en boutique et suit
        le processus de vente normal."""
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Seul un traitement en brouillon peut être "
                                  "validé."))
            if not rec.line_ids:
                raise UserError(_("Générez d'abord les invendus à traiter."))
            validators = rec.company_id.invendus_validator_ids
            if validators and self.env.user not in validators \
                    and not self.env.user.has_group('base.group_system'):
                raise UserError(_("Seul un validateur désigné (direction) peut "
                                  "valider ce traitement."))
            rec._check_distribution()
            rec._create_returns()
            rec.write({'state': 'confirmed'})
            rec.message_post(body=_(
                "Traitement validé par la direction (%(u)s) : retours créés "
                "vers les ateliers.", u=self.env.user.name))

    def _create_returns(self):
        """Un retour par atelier (transfo / don / destruction), créé
        directement en état « À réceptionner » (la direction a déjà validé)."""
        self.ensure_one()
        returns_by_wh = {}
        for line in self.line_ids:
            if line.quantity <= 0 or line.action not in MOVE_ACTIONS:
                continue
            wh = self._atelier_for_product(line.product_id)
            if not wh:
                raise UserError(_(
                    "Aucun atelier n'est défini sur la fiche du produit "
                    "« %(p)s ». Renseignez le champ « Atelier » sur le produit.",
                    p=line.product_id.display_name))
            returns_by_wh.setdefault(wh, []).append(line)
        for wh, lines in returns_by_wh.items():
            self.env['sopai.invendus.return'].create({
                'treatment_id': self.id,
                'warehouse_id': wh.id,
                'boutique_location_id': self.location_id.id,
                'state': 'sent',
                'line_ids': [(0, 0, {
                    'product_id': l.product_id.id,
                    'quantity': l.quantity,
                    'action': l.action,
                    'cause': l.cause,
                }) for l in lines],
            })

    def action_cancel(self):
        for rec in self:
            if rec.state == 'confirmed':
                raise UserError(_("Un traitement confirmé ne peut pas être "
                                  "annulé (retours déjà créés)."))
            rec.state = 'cancel'

    def action_reset_draft(self):
        for rec in self:
            if rec.state == 'confirmed':
                raise UserError(_("Un traitement confirmé ne peut pas revenir "
                                  "en brouillon."))
            rec.state = 'draft'

    def action_view_returns(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _("Retours d'invendus"),
            'res_model': 'sopai.invendus.return',
            'view_mode': 'list,form',
            'domain': [('treatment_id', '=', self.id)],
        }

    def action_view_account_move(self):
        self.ensure_one()
        if not self.account_move_id:
            return False
        return {
            'type': 'ir.actions.act_window', 'name': _("Écriture comptable"),
            'res_model': 'account.move', 'res_id': self.account_move_id.id,
            'view_mode': 'form', 'target': 'current',
        }


class SopaiInvendusTreatmentLine(models.Model):
    _name = 'sopai.invendus.treatment.line'
    _description = "Ligne de traitement d'invendus"
    _order = 'treatment_id, sequence, id'

    treatment_id = fields.Many2one('sopai.invendus.treatment', required=True,
                                   ondelete='cascade')
    sequence = fields.Integer(default=10,
                              help="Les lignes issues d'un fractionnement "
                                   "partagent la séquence de leur ligne "
                                   "d'origine (affichage groupé par produit).")
    product_id = fields.Many2one('product.product', string="Produit", required=True)
    category_id = fields.Many2one('product.category', related='product_id.categ_id',
                                  string="Catégorie", store=True)
    qty_counted = fields.Float(
        string="Invendu compté", compute='_compute_qty_counted',
        help="Quantité totale comptée pour ce produit. Elle peut être répartie "
             "sur plusieurs lignes (une par action).")
    quantity = fields.Float(string="Quantité affectée", required=True)
    action = fields.Selection(INVENDUS_ACTIONS, string="Action", required=True,
                              default='resell')
    cause = fields.Selection(
        CAUSES, string="Cause",
        help="Pour une destruction : casse → 658220, péremption → 658210, "
             "sinon 658200.")
    product_uom_id = fields.Many2one('uom.uom', related='product_id.uom_id', readonly=True)
    company_id = fields.Many2one(related='treatment_id.company_id', store=True)

    @api.depends('treatment_id.date', 'treatment_id.location_id', 'product_id')
    def _compute_qty_counted(self):
        counted_by_treatment = {}
        for line in self:
            treatment = line.treatment_id
            if treatment.id not in counted_by_treatment:
                counted_by_treatment[treatment.id] = \
                    treatment._counted_qty_by_product() if treatment else {}
            line.qty_counted = counted_by_treatment[treatment.id].get(
                line.product_id, 0.0)

    def action_open_split(self):
        """Assistant de fractionnement : détache une partie de la quantité pour
        l'affecter à une autre action."""
        self.ensure_one()
        if self.treatment_id.state != 'draft':
            raise UserError(_("Seul un traitement en brouillon peut être "
                              "fractionné."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Fractionner l'invendu"),
            'res_model': 'sopai.invendus.treatment.line.split',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_line_id': self.id},
        }

    def unlink(self):
        """Supprimer une ligne fractionnée reverse sa quantité sur une autre
        ligne du même produit : le total affecté reste égal à l'invendu compté.
        """
        for line in self:
            if line.treatment_id.state != 'draft' or line.quantity <= 0:
                continue
            sibling = line.treatment_id.line_ids.filtered(
                lambda l: l not in self and l.product_id == line.product_id)
            if sibling:
                sibling[0].quantity += line.quantity
        return super().unlink()
