# -*- coding: utf-8 -*-
"""Fonds de caisse permanents et Bons de réapprovisionnement.

Procédure CAI-002 : le fonds de caisse est une avance permanente destinée
au rendu de monnaie (ce n'est PAS une recette). Lorsque sa composition ne
correspond plus à la référence, la caissière établit un « Bon de
réapprovisionnement » : elle remet des espèces et en demande d'autres, pour
un montant STRICTEMENT ÉGAL (simple échange de coupures).

Écritures, toutes via un compte de virement (deux comptes 57 ne se font
jamais face) :
* Sortie de fonds au point de vente : Dr 585xxx / Cr 5711xx caisse recette
* Émission du bon, entrée au fonds  : Dr 57120x / Cr 585xxx  → 585xxx soldé
* Émission du bon (clôture)         : Dr 585001 / Cr 57120x
* Exécution du bon (ouverture)      : Dr 57120x / Cr 585001  → 585001 soldé
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .cash_reserve import DENOMINATIONS, DENOM_SELECTION, remove_amount


class CashFund(models.Model):
    _name = 'cash.fund'
    _description = "Fonds de caisse permanent"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name'

    name = fields.Char(string="Fonds de caisse", required=True)
    reserve_id = fields.Many2one('cash.reserve', string="Réserve centrale",
                                 required=True, ondelete='restrict')
    company_id = fields.Many2one(related='reserve_id.company_id', store=True)
    currency_id = fields.Many2one(related='reserve_id.currency_id')
    account_id = fields.Many2one(
        'account.account', string="Compte du fonds (57120x)",
        help="Compte comptable dédié au fonds de caisse de ce point de "
             "vente. Il est débité à la constitution du fonds et à chaque "
             "réapprovisionnement, crédité à chaque sortie de fonds.")
    cashier_ids = fields.Many2many('res.users', string="Caissières")
    pos_config_id = fields.Many2one(
        'pos.config', string="Point de vente",
        help="Point de vente rattaché à ce fonds de caisse. Les sorties de "
             "caisse de type « Fond de caisse » faites sur ce PDV créent "
             "automatiquement un bon de réapprovisionnement sur ce fonds.")

    _unique_pos_config = models.Constraint(
        'unique(pos_config_id)',
        "Un point de vente ne peut être rattaché qu'à un seul fonds de "
        "caisse.")

    reference_line_ids = fields.One2many(
        'cash.fund.reference.line', 'fund_id',
        string="Composition de référence")
    reference_amount = fields.Monetary(
        string="Montant de référence", compute='_compute_reference_amount',
        store=True)
    is_constituted = fields.Boolean(string="Fonds constitué", readonly=True,
                                    copy=False)
    constitution_move_id = fields.Many2one(
        'account.move', string="Écriture de constitution (fonds)",
        readonly=True, copy=False)
    constitution_out_move_id = fields.Many2one(
        'account.move', string="Écriture de constitution (sortie réserve)",
        readonly=True, copy=False)
    move_count = fields.Integer(compute='_compute_move_count')
    count_ids = fields.One2many('cash.fund.count', 'fund_id',
                                string="Comptages")
    active = fields.Boolean(default=True)

    def _constitution_moves(self):
        self.ensure_one()
        return self.constitution_move_id | self.constitution_out_move_id

    def _compute_move_count(self):
        for fund in self:
            fund.move_count = len(fund._constitution_moves())

    def action_view_moves(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _("Écritures"),
            'res_model': 'account.move', 'view_mode': 'list,form',
            'domain': [('id', 'in', self._constitution_moves().ids)],
        }

    @api.model
    def _get_for_pos_config(self, pos_config_id):
        """Fonds de caisse rattaché à un point de vente (ou vide)."""
        if not pos_config_id:
            return self.browse()
        return self.search([('pos_config_id', '=', pos_config_id)], limit=1)

    def _create_bon_from_pos(self, remises, demandees, cashier_id=None):
        """Crée et ÉMET un bon de réapprovisionnement depuis le POS.

        ``remises``   : {denomination(int): quantité} espèces sorties de la
                        caisse (billetage du cash out) ;
        ``demandees`` : {denomination(int): quantité} petites coupures
                        souhaitées en échange.
        """
        self.ensure_one()
        lines = []
        for denom, qty in (remises or {}).items():
            if qty:
                lines.append((0, 0, {'line_type': 'remise',
                                     'denom': str(int(denom)),
                                     'qty': qty}))
        for denom, qty in (demandees or {}).items():
            if qty:
                lines.append((0, 0, {'line_type': 'demande',
                                     'denom': str(int(denom)),
                                     'qty': qty}))
        if not lines:
            return self.env['cash.fund.replenishment']
        bon = self.env['cash.fund.replenishment'].create({
            'fund_id': self.id,
            'cashier_id': cashier_id or self.env.uid,
            'note': _("Généré automatiquement depuis le point de vente "
                      "%s.", self.pos_config_id.display_name or ''),
            'line_ids': lines,
        })
        bon.action_emit()
        return bon

    @api.depends('reference_line_ids.amount')
    def _compute_reference_amount(self):
        for fund in self:
            fund.reference_amount = sum(fund.reference_line_ids.mapped('amount'))

    def _last_count(self):
        """Dernier comptage physique du fonds (billetage d'ouverture)."""
        self.ensure_one()
        return self.env['cash.fund.count'].search(
            [('fund_id', '=', self.id)], order='date desc, id desc', limit=1)

    def _theoretical_qty_by_denom(self):
        """Composition théorique du fonds.

        Point de départ : le dernier COMPTAGE physique s'il existe — le
        billetage saisi à l'ouverture de caisse fait foi, c'est ce que la
        caissière a réellement en main. À défaut, la composition de référence
        arrêtée à la constitution.

        Ce point de départ est ensuite corrigé par les bons exécutés DEPUIS,
        appliqués dans l'ordre chronologique.

        Les espèces REMISES par la caissière ne sont pas nécessairement
        celles du fonds : en cours de journée elle rend la monnaie et
        accumule des grosses coupures issues de la recette. Elle peut donc
        remettre 7 x 10 000 alors que le fonds de référence n'en contient
        aucun. On impute donc chaque remise d'abord sur la coupure
        concernée, puis le reliquat EN VALEUR sur le reste du billetage
        (voir ``remove_amount``) : la valeur du fonds reste exacte et
        aucune quantité ne peut devenir négative.
        """
        self.ensure_one()
        res = {d: 0.0 for d in DENOMINATIONS}
        domain = [('fund_id', '=', self.id), ('state', '=', 'done')]
        count = self._last_count()
        if count:
            for line in count.line_ids:
                res[int(line.denom)] = line.qty
            # Les bons antérieurs au comptage sont déjà pris en compte : la
            # caissière a compté ce qu'elle avait en main, appro comprise.
            domain.append(('execution_date', '>', count.date))
        elif self.is_constituted:
            for line in self.reference_line_ids:
                res[int(line.denom)] = line.qty
        bons = self.env['cash.fund.replenishment'].search(
            domain, order='execution_date, id')
        for bon in bons:
            # Espèces remises par la caisse (le fonds se vide).
            for line in bon.line_ids:
                if line.line_type != 'remise' or not line.denom or not line.qty:
                    continue
                d = int(line.denom)
                served = min(line.qty, res.get(d, 0.0))
                res[d] = res.get(d, 0.0) - served
                leftover = (line.qty - served) * d
                if leftover > 0:
                    remove_amount(res, leftover)
            # Espèces reçues de la réserve (le fonds se reconstitue).
            for line in bon.line_ids:
                if line.line_type != 'demande' or not line.denom or not line.qty:
                    continue
                d = int(line.denom)
                res[d] = res.get(d, 0.0) + line.qty
        return res

    def action_generate_reference_lines(self):
        """Pré-remplit la composition de référence avec toutes les
        dénominations, face aux quantités disponibles en réserve."""
        self.ensure_one()
        existing = {int(l.denom) for l in self.reference_line_ids if l.denom}
        self.reference_line_ids = [
            (0, 0, {'denom': str(d)})
            for d in DENOMINATIONS if d not in existing]

    def _check_reserve_availability(self):
        """La constitution du fonds prélève les espèces sur la réserve :
        elle ne peut pas dépasser ce qui s'y trouve."""
        self.ensure_one()
        theo = self.reserve_id._theoretical_qty_by_denom()
        short = []
        for line in self.reference_line_ids:
            if not line.denom or line.qty <= 0:
                continue
            available = theo.get(int(line.denom), 0.0)
            if line.qty > available:
                short.append(_(
                    "· %(denom)s : %(need)s demandée(s) pour %(avail)s "
                    "disponible(s)",
                    denom='{:,}'.format(int(line.denom)).replace(',', ' '),
                    need=int(line.qty), avail=int(available)))
        if short:
            raise UserError(_(
                "⛔ Stock de réserve insuffisant\n\n%s\n\n"
                "Réapprovisionnez la réserve auprès d'une banque ou revoyez "
                "la composition de référence du fonds.", "\n".join(short)))

    def _post_move(self, journal, triplets, ref):
        move = self.env['account.move'].create({
            'journal_id': journal.id,
            'date': fields.Date.context_today(self),
            'ref': ref,
            'move_type': 'entry',
            'company_id': self.company_id.id,
            'line_ids': [(0, 0, {
                'account_id': acc.id, 'debit': dr, 'credit': cr, 'name': lbl,
            }) for acc, dr, cr, lbl in triplets],
        })
        move.action_post()
        return move

    def action_constitute(self):
        """Constitution initiale du fonds, via le compte de transit 585001 :

        * sortie de la réserve : Dr 585001 / Cr 571200 ;
        * constitution du fonds : Dr 57120x / Cr 585001.

        Le stock de la réserve diminue des coupures remises (mouvement de
        type « constitution »)."""
        for fund in self:
            if fund.is_constituted:
                raise UserError(_("Ce fonds de caisse est déjà constitué."))
            if not fund.reference_line_ids:
                raise UserError(_("Définissez d'abord la composition de "
                                  "référence."))
            reserve = fund.reserve_id
            if not fund.account_id:
                raise UserError(_(
                    "Renseignez le compte du fonds (57120x) sur ce fonds "
                    "de caisse."))
            if not reserve.account_id or not reserve.journal_id:
                raise UserError(_(
                    "Vérifiez la configuration de la réserve : son journal "
                    "de caisse doit être renseigné et avoir un compte par "
                    "défaut (571200)."))
            if not reserve.transit_account_id:
                raise UserError(_(
                    "Configurez le compte de transfert de liquidités "
                    "(585001) sur la réserve."))
            fund._check_reserve_availability()
            amount = fund.reference_amount
            transit = reserve.transit_account_id
            move_out = fund._post_move(reserve.journal_id, [
                (transit, amount, 0.0, _("Transfert de liquidités")),
                (reserve.account_id, 0.0, amount,
                 _("Sortie de la réserve — constitution %s", fund.name)),
            ], _("Constitution du fonds %s (sortie réserve)", fund.name))
            move_in = fund._post_move(reserve.journal_id, [
                (fund.account_id, amount, 0.0, _("Constitution du fonds")),
                (transit, 0.0, amount, _("Transfert de liquidités")),
            ], _("Constitution du fonds de caisse %s", fund.name))
            # Le stock de la réserve diminue des coupures remises.
            movement = self.env['cash.reserve.movement'].create({
                'reserve_id': reserve.id,
                'movement_type': 'constitution',
                'date': fields.Datetime.now(),
                'line_ids': [(0, 0, {'denom': line.denom,
                                     'qty_out': line.qty})
                             for line in fund.reference_line_ids if line.qty],
                'note': _("Constitution du fonds de caisse %s", fund.name),
            })
            movement.state = 'done'
            fund.write({'is_constituted': True,
                        'constitution_move_id': move_in.id,
                        'constitution_out_move_id': move_out.id})
            fund.message_post(body=_(
                "Fonds de caisse constitué (%(a)s) par %(u)s.",
                a=amount, u=self.env.user.name))

    def action_new_bon(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Bon de réapprovisionnement"),
            'res_model': 'cash.fund.replenishment',
            'view_mode': 'form', 'target': 'current',
            'context': {'default_fund_id': self.id},
        }


class CashFundReferenceLine(models.Model):
    _name = 'cash.fund.reference.line'
    _description = "Composition de référence d'un fonds de caisse"
    _order = 'denom_value desc'

    fund_id = fields.Many2one('cash.fund', required=True, ondelete='cascade')
    denom = fields.Selection(DENOM_SELECTION, string="Dénomination",
                             required=True)
    denom_value = fields.Integer(compute='_compute_denom_value', store=True)
    qty = fields.Float(string="Quantité")
    qty_available = fields.Float(
        string="Disponible en réserve", compute='_compute_qty_available',
        help="Quantité actuellement en réserve pour cette coupure. La "
             "constitution du fonds ne peut pas la dépasser.")
    amount = fields.Monetary(string="Montant", compute='_compute_amount',
                             store=True)
    currency_id = fields.Many2one(related='fund_id.currency_id')

    @api.depends('denom', 'fund_id.reserve_id')
    def _compute_qty_available(self):
        for line in self:
            reserve = line.fund_id.reserve_id
            theo = reserve._theoretical_qty_by_denom() if reserve else {}
            line.qty_available = theo.get(int(line.denom), 0.0) \
                if line.denom else 0.0

    @api.depends('denom')
    def _compute_denom_value(self):
        for line in self:
            line.denom_value = int(line.denom) if line.denom else 0

    @api.depends('denom', 'qty')
    def _compute_amount(self):
        for line in self:
            line.amount = (int(line.denom) if line.denom else 0) * line.qty


class CashFundReplenishment(models.Model):
    _name = 'cash.fund.replenishment'
    _description = "Bon de réapprovisionnement du fonds de caisse"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="N° du bon", default='/', copy=False,
                       readonly=True, index=True)
    fund_id = fields.Many2one('cash.fund', string="Fonds de caisse",
                              required=True, ondelete='restrict')
    reserve_id = fields.Many2one(related='fund_id.reserve_id', store=True)
    company_id = fields.Many2one(related='fund_id.company_id', store=True)
    currency_id = fields.Many2one(related='fund_id.currency_id')
    date = fields.Datetime(string="Date et heure", default=fields.Datetime.now,
                           required=True)
    cashier_id = fields.Many2one('res.users', string="Caissière",
                                 default=lambda self: self.env.user,
                                 required=True)
    state = fields.Selection([
        ('draft', "Brouillon"),
        ('emitted', "En attente d'exécution"),
        ('done', "Exécuté"),
        ('cancel', "Annulé"),
    ], default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('cash.fund.replenishment.line', 'bon_id',
                               string="Détail des espèces", copy=True)
    amount_demande = fields.Monetary(string="Total espèces demandées",
                                     compute='_compute_amounts', store=True)
    amount_remis = fields.Monetary(string="Total espèces remises",
                                   compute='_compute_amounts', store=True)
    is_balanced = fields.Boolean(compute='_compute_amounts', store=True)
    amount_difference = fields.Monetary(
        string="Écart (demandé - remis)", compute='_compute_amounts',
        store=True,
        help="Positif, le fonds de caisse augmente : la réserve rend plus que "
             "ce que la caissière a remis. Négatif, il diminue et la "
             "différence reste en réserve. Nul, c'est un simple échange de "
             "coupures.")
    emitted_by_id = fields.Many2one('res.users', string="Émis par",
                                    readonly=True, copy=False)
    executed_by_id = fields.Many2one(
        'res.users', string="Échange effectué par (réserve)", readonly=True,
        copy=False,
        help="Responsable de la réserve centrale ayant remis les espèces.")
    execution_date = fields.Datetime(string="Date d'exécution", readonly=True,
                                     copy=False)
    emit_move_id = fields.Many2one('account.move', string="Écriture d'émission",
                                   readonly=True, copy=False)
    pos_transfer_move_id = fields.Many2one(
        'account.move', string="Écriture d'entrée au fonds (caisse)",
        readonly=True, copy=False,
        help="Contrepartie de la sortie de fonds faite au point de vente : "
             "elle débite le compte du fonds (57120x) et solde le compte de "
             "virement crédité par la caisse recette.")
    exec_move_id = fields.Many2one('account.move',
                                   string="Écriture d'exécution (fonds)",
                                   readonly=True, copy=False)
    exec_reserve_move_id = fields.Many2one(
        'account.move', string="Écriture d'exécution (sortie réserve)",
        readonly=True, copy=False)
    reserve_in_movement_id = fields.Many2one(
        'cash.reserve.movement', string="Entrée en réserve",
        readonly=True, copy=False,
        help="Mouvement d'entrée des espèces remises par la caisse, à "
             "approuver par la comptabilité avant l'exécution du bon.")
    move_count = fields.Integer(compute='_compute_move_count')
    note = fields.Text(string="Observations")

    def _all_moves(self):
        self.ensure_one()
        return self.pos_transfer_move_id | self.emit_move_id \
            | self.exec_move_id | self.exec_reserve_move_id

    def _compute_move_count(self):
        for bon in self:
            bon.move_count = len(bon._all_moves())

    def action_view_moves(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _("Écritures"),
            'res_model': 'account.move', 'view_mode': 'list,form',
            'domain': [('id', 'in', self._all_moves().ids)],
        }

    @api.depends('line_ids.amount', 'line_ids.line_type')
    def _compute_amounts(self):
        for bon in self:
            dem = sum(l.amount for l in bon.line_ids
                      if l.line_type == 'demande')
            rem = sum(l.amount for l in bon.line_ids
                      if l.line_type == 'remise')
            bon.amount_demande = dem
            bon.amount_remis = rem
            bon.amount_difference = dem - rem
            bon.is_balanced = bon.company_id.currency_id.compare_amounts(
                dem, rem) == 0 if bon.company_id else dem == rem

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'cash.fund.replenishment') or '/'
        return super().create(vals_list)

    def _check_emission(self):
        """À l'émission, seules les espèces REMISES par la caissière sont un
        fait acquis : ce sont elles qui portent les écritures. Les coupures
        demandées ne sont qu'une demande, que le responsable de la réserve
        pourra ajuster avant de servir le bon."""
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_("Saisissez le détail des espèces demandées et "
                              "remises."))
        if not self.amount_remis:
            raise UserError(_(
                "Aucune espèce remise : la caissière doit sortir des espèces "
                "de sa caisse pour qu'un bon ait un objet."))

    def _check_execution(self):
        """À l'exécution, le montant servi peut différer de celui remis : le
        responsable de la réserve rend plus ou moins selon ce dont il dispose
        et ce dont la caisse a besoin. L'écart est constaté, pas interdit."""
        self.ensure_one()
        if self.amount_demande < 0:
            raise UserError(_("Les quantités demandées ne peuvent pas être "
                              "négatives."))

    def action_generate_lines(self):
        """Pré-remplit le détail des espèces avec toutes les dénominations
        (côté demande), face aux quantités disponibles en réserve."""
        self.ensure_one()
        existing = {(l.line_type, int(l.denom))
                    for l in self.line_ids if l.denom}
        self.line_ids = [
            (0, 0, {'line_type': t, 'denom': str(d)})
            for t in ('demande', 'remise')
            for d in DENOMINATIONS if (t, d) not in existing]

    def _check_reserve_availability(self):
        """Les coupures demandées sont prélevées sur la réserve : elles ne
        peuvent pas dépasser ce qui s'y trouve."""
        self.ensure_one()
        theo = self.reserve_id._theoretical_qty_by_denom()
        short = []
        for line in self.line_ids:
            if line.line_type != 'demande' or not line.denom or line.qty <= 0:
                continue
            available = theo.get(int(line.denom), 0.0)
            if line.qty > available:
                short.append(_(
                    "· %(denom)s : %(need)s demandée(s) pour %(avail)s "
                    "disponible(s)",
                    denom='{:,}'.format(int(line.denom)).replace(',', ' '),
                    need=int(line.qty), avail=int(available)))
        if short:
            raise UserError(_(
                "⛔ Stock de réserve insuffisant\n\n%s\n\n"
                "Réapprovisionnez la réserve auprès d'une banque ou revoyez "
                "les coupures demandées.", "\n".join(short)))

    def _transit_config(self):
        self.ensure_one()
        reserve = self.fund_id.reserve_id
        if not self.fund_id.account_id:
            raise UserError(_("Le fonds de caisse n'a pas de compte (57120x)."))
        if not reserve.transit_account_id:
            raise UserError(_("Configurez le compte de transfert de "
                              "liquidités (585001) sur la réserve."))
        if not reserve.pos_transfer_account_id:
            raise UserError(_(
                "Configurez le compte de virement « caisse → fonds » sur la "
                "réserve de monnaie : c'est lui que la sortie de fonds faite "
                "au point de vente débite, et que l'émission du bon vient "
                "solder."))
        if not reserve.journal_id:
            raise UserError(_("Configurez le journal de la réserve."))
        return reserve

    def _post_move(self, journal, triplets, ref):
        move = self.env['account.move'].create({
            'journal_id': journal.id,
            'date': (self.date or fields.Datetime.now()).date(),
            'ref': ref,
            'move_type': 'entry',
            'company_id': self.company_id.id,
            'line_ids': [(0, 0, {
                'account_id': acc.id, 'debit': dr, 'credit': cr, 'name': lbl,
            }) for acc, dr, cr, lbl in triplets],
        })
        move.action_post()
        return move

    def action_emit(self):
        """Émission du bon (sortie fond de caisse au POS) :

        * écriture d'entrée au fonds Dr 57120x / Cr 585xxx : elle solde le
          compte de virement débité par la sortie de fonds faite au point
          de vente (la caisse recette y a été créditée) ;
        * écriture d'émission Dr 585001 / Cr 57120x (le fonds se vide vers
          la réserve) ;
        * création d'un mouvement d'ENTRÉE en réserve (espèces remises par
          la caisse), en brouillon : la comptabilité l'approuve pour
          constater Dr 571200 / Cr 585001 et augmenter le stock.

        Les deux comptes 57 (caisse recette et fonds de caisse) ne se font
        jamais face : chaque étape passe par un compte de virement, soldé
        aussitôt.

        Ces écritures portent sur les espèces REMISES par la caissière, pas
        sur les coupures demandées : la remise est un fait acquis dès la
        sortie de caisse, alors que la demande reste ajustable par le
        responsable de la réserve jusqu'à l'exécution. Ainsi, ajuster un bon
        émis ne rend jamais fausse une écriture déjà comptabilisée."""
        for bon in self:
            if bon.state != 'draft':
                raise UserError(_("Ce bon n'est plus en brouillon."))
            bon._check_emission()
            reserve = bon._transit_config()
            amount = bon.amount_remis
            pos_move = bon._post_move(reserve.journal_id, [
                (bon.fund_id.account_id, amount, 0.0,
                 _("Fonds de caisse %s", bon.fund_id.name)),
                (reserve.pos_transfer_account_id, 0.0, amount,
                 _("Virement caisse → fonds de caisse")),
            ], _("Bon de réapprovisionnement %s (entrée au fonds)", bon.name))
            move = bon._post_move(reserve.journal_id, [
                (reserve.transit_account_id, amount, 0.0,
                 _("Transfert de liquidités")),
                (bon.fund_id.account_id, 0.0, amount,
                 _("Fonds de caisse %s", bon.fund_id.name)),
            ], _("Bon de réapprovisionnement %s (émission)", bon.name))
            movement = self.env['cash.reserve.movement'].create({
                'reserve_id': reserve.id,
                'movement_type': 'fund_in',
                'date': fields.Datetime.now(),
                'bon_id': bon.id,
                'line_ids': [(0, 0, {'denom': line.denom,
                                     'qty_in': line.qty})
                             for line in bon.line_ids
                             if line.line_type == 'remise' and line.qty],
                'note': _("Espèces remises par la caisse — bon %s", bon.name),
            })
            bon.write({'state': 'emitted', 'emitted_by_id': self.env.uid,
                       'pos_transfer_move_id': pos_move.id,
                       'emit_move_id': move.id,
                       'reserve_in_movement_id': movement.id})
            bon.message_post(body=_(
                "Bon émis par %(u)s — entrée en réserve %(m)s à approuver "
                "par la comptabilité, puis bon à exécuter.",
                u=self.env.user.name, m=movement.name))

    def action_execute(self):
        """Exécution du bon (remise des coupures demandées à la caisse) :

        * sortie de la réserve : Dr 585001 / Cr 571200 ;
        * reconstitution du fonds : Dr 57120x / Cr 585001 ;
        * le stock de la réserve diminue des coupures demandées.

        Le montant servi peut différer de celui remis : rendre moins réduit
        durablement le fonds de caisse et laisse la différence en réserve,
        rendre plus l'augmente. L'écart est tracé sur le bon et dans le
        message de validation.

        Préalable : l'entrée en réserve des espèces remises par la caisse
        doit avoir été approuvée par la comptabilité."""
        for bon in self:
            if bon.state != 'emitted':
                raise UserError(_("Seul un bon en attente d'exécution peut "
                                  "être exécuté."))
            if bon.reserve_in_movement_id \
                    and bon.reserve_in_movement_id.state != 'done':
                raise UserError(_(
                    "L'entrée en réserve %s (espèces remises par la caisse) "
                    "n'a pas encore été approuvée par la comptabilité. "
                    "Validez-la d'abord dans Réserve de monnaie → "
                    "Mouvements.", bon.reserve_in_movement_id.name))
            bon._check_execution()
            bon._check_reserve_availability()
            reserve = bon._transit_config()
            if not reserve.account_id:
                raise UserError(_(
                    "La réserve n'a pas de compte (571200) : vérifiez son "
                    "journal de caisse."))
            amount = bon.amount_demande
            move_res = bon._post_move(reserve.journal_id, [
                (reserve.transit_account_id, amount, 0.0,
                 _("Transfert de liquidités")),
                (reserve.account_id, 0.0, amount,
                 _("Sortie de la réserve — bon %s", bon.name)),
            ], _("Bon de réapprovisionnement %s (sortie réserve)", bon.name))
            move = bon._post_move(reserve.journal_id, [
                (bon.fund_id.account_id, amount, 0.0,
                 _("Fonds de caisse %s", bon.fund_id.name)),
                (reserve.transit_account_id, 0.0, amount,
                 _("Transfert de liquidités")),
            ], _("Bon de réapprovisionnement %s (exécution)", bon.name))
            # Stock : les coupures demandées sortent de la réserve (les
            # espèces remises sont entrées via le mouvement approuvé par la
            # comptabilité à l'émission).
            movement = self.env['cash.reserve.movement'].create({
                'reserve_id': reserve.id,
                'movement_type': 'fund_out',
                'date': fields.Datetime.now(),
                'bon_id': bon.id,
                'line_ids': [(0, 0, {'denom': line.denom,
                                     'qty_out': line.qty})
                             for line in bon.line_ids
                             if line.line_type == 'demande' and line.qty],
                'note': _("Coupures remises à la caisse — bon %s", bon.name),
            })
            movement.state = 'done'
            bon.write({'state': 'done', 'executed_by_id': self.env.uid,
                       'execution_date': fields.Datetime.now(),
                       'exec_move_id': move.id,
                       'exec_reserve_move_id': move_res.id})
            body = _("Bon exécuté par %(u)s — fonds de caisse reconstitué.",
                     u=self.env.user.name)
            gap = bon.amount_difference
            if bon.company_id.currency_id.compare_amounts(gap, 0.0) != 0:
                body += "<br/>" + (_(
                    "Servi %(d)s pour %(r)s remis : le fonds de caisse "
                    "AUGMENTE de %(g)s.",
                    d=bon.amount_demande, r=bon.amount_remis, g=gap)
                    if gap > 0 else _(
                    "Servi %(d)s pour %(r)s remis : le fonds de caisse "
                    "DIMINUE de %(g)s, la différence reste en réserve.",
                    d=bon.amount_demande, r=bon.amount_remis, g=-gap))
            bon.message_post(body=body)

    def action_cancel(self):
        for bon in self:
            if bon.state == 'done':
                raise UserError(_("Un bon exécuté ne peut pas être annulé."))
            bon.state = 'cancel'

    def action_reset_draft(self):
        for bon in self:
            if bon.state != 'cancel':
                raise UserError(_("Seul un bon annulé peut revenir en "
                                  "brouillon."))
            bon.state = 'draft'


class CashFundReplenishmentLine(models.Model):
    _name = 'cash.fund.replenishment.line'
    _description = "Détail des espèces d'un bon de réapprovisionnement"
    _order = 'line_type, denom_value desc'

    bon_id = fields.Many2one('cash.fund.replenishment', required=True,
                             ondelete='cascade')
    line_type = fields.Selection([
        ('demande', "Espèces demandées"),
        ('remise', "Espèces remises"),
    ], string="Type", required=True, default='demande')
    denom = fields.Selection(DENOM_SELECTION, string="Dénomination",
                             required=True)
    denom_value = fields.Integer(compute='_compute_denom_value', store=True)
    qty = fields.Float(string="Quantité")
    qty_available = fields.Float(
        string="Disponible en réserve", compute='_compute_qty_available',
        help="Quantité en réserve pour cette coupure. Les espèces "
             "demandées ne peuvent pas la dépasser.")
    amount = fields.Monetary(string="Montant", compute='_compute_amount',
                             store=True)

    # ------------------------------------------------------------------
    # Ce qui reste modifiable, et jusqu'à quand
    # ------------------------------------------------------------------
    # Les espèces REMISES sont un fait acquis dès la sortie de caisse, et les
    # écritures d'émission reposent dessus : elles se figent à l'émission.
    # Les coupures DEMANDÉES restent ajustables tant que le bon n'est pas
    # exécuté — le responsable de la réserve sert selon ce dont il dispose.

    @staticmethod
    def _assert_editable(bon, line_type):
        if not bon or bon.state == 'draft':
            return
        if bon.state != 'emitted':
            raise UserError(_(
                "Le bon %(n)s n'est plus en attente d'exécution : son détail "
                "n'est plus modifiable.", n=bon.name))
        if line_type == 'remise':
            raise UserError(_(
                "Les espèces remises par la caissière sur le bon %s ne sont "
                "plus modifiables : le bon est émis et les écritures "
                "correspondantes sont comptabilisées. Seules les coupures "
                "demandées peuvent encore être ajustées.", bon.name))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            bon = self.env['cash.fund.replenishment'].browse(
                vals.get('bon_id')).exists()
            self._assert_editable(bon, vals.get('line_type', 'demande'))
        return super().create(vals_list)

    def write(self, vals):
        for line in self:
            self._assert_editable(line.bon_id,
                                  vals.get('line_type', line.line_type))
        return super().write(vals)

    def unlink(self):
        for line in self:
            self._assert_editable(line.bon_id, line.line_type)
        return super().unlink()
    currency_id = fields.Many2one(related='bon_id.currency_id')

    @api.depends('denom', 'bon_id.reserve_id')
    def _compute_qty_available(self):
        for line in self:
            reserve = line.bon_id.reserve_id
            theo = reserve._theoretical_qty_by_denom() if reserve else {}
            line.qty_available = theo.get(int(line.denom), 0.0) \
                if line.denom else 0.0

    @api.depends('denom')
    def _compute_denom_value(self):
        for line in self:
            line.denom_value = int(line.denom) if line.denom else 0

    @api.depends('denom', 'qty')
    def _compute_amount(self):
        for line in self:
            line.amount = (int(line.denom) if line.denom else 0) * line.qty


class CashFundCount(models.Model):
    """Comptage physique d'un fonds de caisse.

    Le billetage saisi par la caissière à l'OUVERTURE de sa session est ce
    qu'elle a réellement en main : il fait foi. Chaque ouverture crée donc un
    comptage, qui devient le nouveau point de départ de la composition du
    fonds (voir ``CashFund._theoretical_qty_by_denom``). Sans lui, la
    caissière corrigerait chaque matin le même écart entre la théorie et la
    réalité, sans que sa correction ne soit jamais retenue.
    """
    _name = 'cash.fund.count'
    _description = "Comptage d'un fonds de caisse"
    _order = 'date desc, id desc'

    fund_id = fields.Many2one('cash.fund', string="Fonds de caisse",
                              required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='fund_id.company_id', store=True)
    currency_id = fields.Many2one(related='fund_id.currency_id')
    date = fields.Datetime(string="Date du comptage", required=True,
                           default=fields.Datetime.now, index=True)
    origin = fields.Selection([
        ('opening', "Ouverture de caisse"),
        ('manual', "Comptage manuel"),
    ], string="Origine", default='manual', required=True)
    session_id = fields.Many2one('pos.session', string="Session de caisse",
                                 readonly=True)
    user_id = fields.Many2one('res.users', string="Compté par", readonly=True,
                              default=lambda self: self.env.user)
    line_ids = fields.One2many('cash.fund.count.line', 'count_id',
                               string="Billetage")
    amount = fields.Monetary(string="Montant compté",
                             compute='_compute_amount', store=True)
    theoretical_amount = fields.Monetary(
        string="Montant théorique avant comptage", readonly=True,
        help="Composition attendue au moment du comptage. L'écart avec le "
             "montant compté mesure la dérive du fonds.")
    difference = fields.Monetary(string="Écart", compute='_compute_amount',
                                 store=True)
    note = fields.Char(string="Remarques")

    @api.depends('line_ids.amount', 'theoretical_amount')
    def _compute_amount(self):
        for count in self:
            count.amount = sum(count.line_ids.mapped('amount'))
            count.difference = count.amount - (count.theoretical_amount or 0.0)

    @api.model
    def record_from_pos(self, fund, billetage, session=None):
        """Enregistre le billetage d'ouverture comme comptage du fonds.

        ``billetage`` : {coupure: quantité}. Renvoie le comptage créé, ou un
        recordset vide si le billetage est vide."""
        lines = [(0, 0, {'denom': str(int(denom)), 'qty': qty})
                 for denom, qty in (billetage or {}).items() if qty]
        if not fund or not lines:
            return self.browse()
        theo = fund._theoretical_qty_by_denom()
        count = self.create({
            'fund_id': fund.id,
            'origin': 'opening',
            'session_id': session.id if session else False,
            'theoretical_amount': sum(d * q for d, q in theo.items()),
            'line_ids': lines,
        })
        if fund.company_id.currency_id.compare_amounts(
                count.difference, 0.0) != 0:
            fund.message_post(body=_(
                "Comptage à l'ouverture par %(u)s : %(a)s compté(s) pour "
                "%(t)s attendu(s), soit un écart de %(d)s. La composition du "
                "fonds repart de ce comptage.",
                u=self.env.user.name, a=count.amount,
                t=count.theoretical_amount, d=count.difference))
        return count


class CashFundCountLine(models.Model):
    _name = 'cash.fund.count.line'
    _description = "Billetage d'un comptage de fonds de caisse"
    _order = 'denom_value desc'

    count_id = fields.Many2one('cash.fund.count', required=True,
                               ondelete='cascade')
    denom = fields.Selection(DENOM_SELECTION, string="Dénomination",
                             required=True)
    denom_value = fields.Integer(compute='_compute_denom_value', store=True)
    qty = fields.Float(string="Quantité")
    amount = fields.Monetary(string="Montant", compute='_compute_amount',
                             store=True)
    currency_id = fields.Many2one(related='count_id.currency_id')

    @api.depends('denom')
    def _compute_denom_value(self):
        for line in self:
            line.denom_value = int(line.denom) if line.denom else 0

    @api.depends('denom', 'qty')
    def _compute_amount(self):
        for line in self:
            line.amount = (int(line.denom) if line.denom else 0) * line.qty
