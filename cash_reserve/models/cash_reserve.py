# -*- coding: utf-8 -*-
from odoo import _, api, fields, models, tools
from odoo.exceptions import UserError

# Coupures FCFA (XOF), du plus grand au plus petit.
DENOMINATIONS = [10000, 5000, 2000, 1000, 500, 250, 200, 100, 50, 25, 10, 5]
DENOM_SELECTION = [(str(d), '{:,}'.format(d).replace(',', ' ')) for d in DENOMINATIONS]

# Classement par défaut des coupures. Les « grosses coupures » sont celles
# que la caisse accumule et qu'elle ne peut pas rendre en monnaie ; les
# « petites coupures » sont celles dont le point de vente a besoin pour le
# rendu de monnaie. Le classement est modifiable coupure par coupure sur la
# composition cible de la réserve.
LARGE_DENOMINATIONS = (10000, 5000, 2000)
DENOM_CLASS_SELECTION = [('grosse', "Grosse coupure"),
                         ('petite', "Petite coupure")]


def default_denom_class(denom):
    return 'grosse' if int(denom) in LARGE_DENOMINATIONS else 'petite'


def decompose_amount(amount):
    """Décompose un montant en coupures, de la plus grosse à la plus petite.

    Renvoie ``({coupure: quantité}, reliquat)`` — le reliquat est nul dès
    que le montant est un multiple de la plus petite coupure.
    """
    res = {}
    rest = int(round(amount))
    for d in DENOMINATIONS:
        if rest < d:
            continue
        qty, rest = divmod(rest, d)
        res[d] = res.get(d, 0) + qty
    return res, rest


def remove_amount(billetage, amount):
    """Retire ``amount`` d'un billetage ``{coupure: quantité}``, sans jamais
    faire descendre une quantité en dessous de zéro.

    On sert d'abord en coupures entières (de la plus grosse à la plus
    petite) ; s'il reste moins qu'une coupure disponible, on casse la plus
    petite coupure suffisante et on rend la monnaie. Renvoie la part du
    montant qui n'a pas pu être retirée (billetage épuisé).
    """
    rest = int(round(amount))
    for d in DENOMINATIONS:
        if rest < d:
            continue
        available = int(billetage.get(d, 0))
        if available <= 0:
            continue
        qty = min(available, rest // d)
        if qty:
            billetage[d] = available - qty
            rest -= qty * d
    while rest > 0:
        bigger = [d for d in DENOMINATIONS
                  if d > rest and int(billetage.get(d, 0)) > 0]
        if not bigger:
            break
        d = min(bigger)
        billetage[d] = int(billetage[d]) - 1
        change, rest = decompose_amount(d - rest)
        for cd, cqty in change.items():
            billetage[cd] = int(billetage.get(cd, 0)) + cqty
    return rest


class CashReserve(models.Model):
    _name = 'cash.reserve'
    _description = "Réserve de monnaie"
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char(string="Nom", default="Réserve de monnaie",
                       required=True)
    company_id = fields.Many2one('res.company', string="Société",
                                 required=True,
                                 default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
   
    journal_id = fields.Many2one(
        'account.journal', string="Journal de caisse (réserve)",
        domain="[('type', '=', 'cash')]",
        help="Journal de caisse associé à la réserve : toutes les écritures "
             "de la réserve (dotation, bons de réapprovisionnement) sont "
             "portées par ce journal.")
    account_id = fields.Many2one(
        'account.account', string="Compte de réserve (571200)",
        compute='_compute_account_id', store=True, readonly=True,
        help="Déduit automatiquement du journal de caisse de la réserve "
             "(compte par défaut du journal).")
    transit_account_id = fields.Many2one(
        'account.account', string="Transfert de liquidités (585001)",
        help="Compte de transit des bons de réapprovisionnement "
             "(procédure CAI-002). Il doit être intégralement soldé après "
             "chaque exécution de bon ; tout solde résiduel signale un bon "
             "émis mais non exécuté.")
    pos_transfer_account_id = fields.Many2one(
        'account.account', string="Virement caisse → fonds (585xxx)",
        help="Compte de virement interne entre la caisse recette du point "
             "de vente et le compte du fonds de caisse (57120x). Il est "
             "débité par la sortie de fonds faite au point de vente, puis "
             "crédité par l'émission du bon de réapprovisionnement : deux "
             "comptes 57 ne se font ainsi jamais face directement. Il doit "
             "être soldé en permanence.")
    pos_transfer_auto_settle = fields.Boolean(
        string="Solder la sortie de fonds d'office", default=True,
        help="Coché : la sortie de fond de caisse faite au point de vente "
             "est comptabilisée directement face au compte de virement "
             "ci-dessus (Cr caisse recette / Dr virement). L'écriture naît "
             "soldée et ne remonte pas dans le rapprochement du journal de "
             "caisse.\n\n"
             "Décoché : la contrepartie reste le compte d'attente du "
             "journal et la ligne s'affiche dans les lignes de relevé, à "
             "solder vers le compte de virement par un modèle de "
             "rapprochement automatique.\n\n"
             "Dans les deux cas, l'écriture d'entrée au fonds "
             "(Dr 57120x / Cr virement) est générée à l'émission du bon, et "
             "la sortie de RECETTE reste toujours à rapprocher.")
    bank_journal_ids = fields.Many2many(
        'account.journal', string="Sources de réapprovisionnement",
        domain="[('type', 'in', ('bank', 'cash')), "
               "('company_id', '=', company_id)]",
        help="Banques auprès desquelles la réserve se réapprovisionne "
             "(retrait d'espèces ou échange de coupures). Le journal de la "
             "source retenue est demandé à chaque réapprovisionnement. "
             "Laissé vide, toutes les banques de la société sont "
             "proposées.")
    bceao_source = fields.Boolean(
        string="Échange à la BCEAO", default=True,
        help="La réserve peut aussi se réapprovisionner au guichet de la "
             "BCEAO : grosses coupures remises contre petites coupures et "
             "pièces, à montant égal. La société n'y détenant pas de "
             "compte, aucun journal de banque n'est mouvementé : l'échange "
             "reste un virement interne via le compte de transfert de "
             "liquidités (585001).")
    fund_ids = fields.One2many('cash.fund', 'reserve_id',
                               string="Fonds de caisse")
    movement_ids = fields.One2many('cash.reserve.movement', 'reserve_id',
                                   string="Mouvements")
    alert_message = fields.Text(string="Alertes de réapprovisionnement",
                                compute='_compute_alert_message')
    stock_line_ids = fields.One2many(
        'cash.reserve.stock', 'reserve_id', string="Composition actuelle",
        readonly=True,
        help="Billetage courant de la réserve : quantité restante par "
             "coupure, avec le détail des entrées et des sorties.")
    target_amount = fields.Monetary(string="Montant cible")
    target_line_ids = fields.One2many(
        'cash.reserve.target.line', 'reserve_id', string="Composition cible")
    theoretical_amount = fields.Monetary(
        string="Montant théorique", compute='_compute_amounts')
    physical_amount = fields.Monetary(
        string="Montant physique (dernier inventaire)",
        compute='_compute_amounts')
    difference_amount = fields.Monetary(
        string="Écart (physique - théorique)", compute='_compute_amounts')
    movement_count = fields.Integer(compute='_compute_counts')
    inventory_count = fields.Integer(compute='_compute_counts')

    _unique_company = models.Constraint(
        'unique(company_id)',
        "Une seule réserve de monnaie peut être définie par société.")

    # ------------------------------------------------------------------
    # Billetage théorique / physique
    # ------------------------------------------------------------------
    def _theoretical_qty_by_denom(self):
        """Quantité théorique par dénomination = somme des mouvements validés
        (entrées - sorties)."""
        self.ensure_one()
        res = {d: 0.0 for d in DENOMINATIONS}
        groups = self.env['cash.reserve.movement.line']._read_group(
            [('movement_id.reserve_id', '=', self.id),
             ('movement_id.state', '=', 'done')],
            ['denom'], ['qty_in:sum', 'qty_out:sum'])
        for denom, qty_in, qty_out in groups:
            res[int(denom)] = (qty_in or 0.0) - (qty_out or 0.0)
        return res

    def _last_inventory(self):
        self.ensure_one()
        return self.env['cash.reserve.inventory'].search(
            [('reserve_id', '=', self.id), ('state', '=', 'done')],
            order='date desc, id desc', limit=1)

    def _physical_qty_by_denom(self):
        self.ensure_one()
        res = {d: 0.0 for d in DENOMINATIONS}
        inv = self._last_inventory()
        for line in inv.line_ids:
            res[int(line.denom)] = line.qty_physique
        return res

    def _denom_classes(self):
        """Classement petite / grosse coupure, tel que défini sur la
        composition cible (avec le classement par défaut en repli pour les
        coupures qui n'y figurent pas)."""
        self.ensure_one()
        res = {d: default_denom_class(d) for d in DENOMINATIONS}
        for line in self.target_line_ids:
            if line.denom and line.denom_class:
                res[int(line.denom)] = line.denom_class
        return res

    @api.depends('movement_ids.state', 'movement_ids.line_ids.qty_in',
                 'movement_ids.line_ids.qty_out', 'target_line_ids')
    def _compute_amounts(self):
        for rec in self:
            theo = rec._theoretical_qty_by_denom()
            rec.theoretical_amount = sum(d * q for d, q in theo.items())
            inv = rec._last_inventory()
            rec.physical_amount = sum(
                int(l.denom) * l.qty_physique for l in inv.line_ids) if inv \
                else 0.0
            rec.difference_amount = (rec.physical_amount
                                     - rec.theoretical_amount) if inv else 0.0

    @api.depends('target_line_ids.alert_qty', 'movement_ids.state',
                 'movement_ids.line_ids.qty_in',
                 'movement_ids.line_ids.qty_out')
    def _compute_alert_message(self):
        """Coupures dont le stock est passé sous le seuil d'alerte."""
        for rec in self:
            theo = rec._theoretical_qty_by_denom()
            alerts = []
            for line in rec.target_line_ids:
                if not line.denom or line.alert_qty <= 0:
                    continue
                available = theo.get(int(line.denom), 0.0)
                if available < line.alert_qty:
                    alerts.append(_(
                        "%(denom)s : %(avail)s en réserve (seuil %(alert)s)",
                        denom='{:,}'.format(int(line.denom)).replace(',', ' '),
                        avail=int(available), alert=int(line.alert_qty)))
            rec.alert_message = "\n".join(alerts)

    def _compute_counts(self):
        for rec in self:
            rec.movement_count = self.env['cash.reserve.movement'].search_count(
                [('reserve_id', '=', rec.id)])
            rec.inventory_count = self.env[
                'cash.reserve.inventory'].search_count(
                [('reserve_id', '=', rec.id)])

    def _reconciliation_rows(self):
        """Lignes du rapprochement : par dénomination, quantités et montants
        théoriques, physiques (dernier inventaire), cibles et écarts."""
        self.ensure_one()
        theo = self._theoretical_qty_by_denom()
        phys = self._physical_qty_by_denom()
        target = {int(l.denom): l.target_qty for l in self.target_line_ids}
        rows = []
        for d in DENOMINATIONS:
            tq, pq, gq = theo.get(d, 0.0), phys.get(d, 0.0), target.get(d, 0.0)
            rows.append({
                'denom': d,
                'theo_qty': tq, 'theo_amount': d * tq,
                'phys_qty': pq, 'phys_amount': d * pq,
                'target_qty': gq, 'target_amount': d * gq,
                'ecart_qty': pq - tq, 'ecart_amount': d * (pq - tq),
            })
        return rows

    # ------------------------------------------------------------------
    # Actions / navigation
    # ------------------------------------------------------------------
    @api.depends('journal_id')
    def _compute_account_id(self):
        """Le compte de la réserve (571200) découle du journal de caisse
        qui lui est associé (compte par défaut du journal)."""
        for reserve in self:
            reserve.account_id = reserve.journal_id.default_account_id or False

    def _ensure_config(self):
        self.ensure_one()
        missing = []
        if not self.journal_id:
            missing.append(_("Journal de caisse (réserve)"))
        elif not self.account_id:
            missing.append(_("compte par défaut du journal de caisse "
                             "(571200)"))
        if missing:
            raise UserError(_(
                "Configurez d'abord la réserve : %s.", ", ".join(missing)))

    # ------------------------------------------------------------------
    # Réapprovisionnement de la réserve (échange de coupures en banque)
    # ------------------------------------------------------------------
    def _replenishment_proposal(self):
        """Propose un échange de coupures ramenant la réserve vers sa
        composition cible : les PETITES coupures manquantes entrent, les
        GROSSES coupures disponibles sortent, pour un montant strictement
        égal (l'échange ne change pas la valeur de la réserve).

        Renvoie ``(entrées, sorties, besoin, couvert)`` où les deux
        premiers sont des dictionnaires ``{coupure: quantité}``.
        """
        self.ensure_one()
        theo = self._theoretical_qty_by_denom()
        classes = self._denom_classes()
        targets = {int(line.denom): line.target_qty
                   for line in self.target_line_ids if line.denom}

        # Ce qu'il manque en petites coupures pour atteindre la cible.
        needs = []
        for d in DENOMINATIONS:
            if classes.get(d) != 'petite':
                continue
            missing = int(targets.get(d, 0.0) - theo.get(d, 0.0))
            if missing > 0:
                needs.append((d, missing))
        besoin = sum(d * qty for d, qty in needs)

        # Grosses coupures à sortir en contrepartie, de la plus grosse à la
        # plus petite, dans la limite de ce qui est réellement en réserve.
        sorties, rest = {}, besoin
        for d in DENOMINATIONS:
            if classes.get(d) != 'grosse' or rest < d:
                continue
            qty = min(int(theo.get(d, 0.0)), rest // d)
            if qty > 0:
                sorties[d] = qty
                rest -= qty * d
        couvert = besoin - rest

        # L'entrée est ramenée au montant exactement couvert par les
        # grosses coupures disponibles. On sert les plus petites coupures
        # en premier : si la couverture est partielle, ce sont les grosses
        # des petites coupures (1 000, 500) qui manqueront, jamais la
        # pièce de 25 dont dépend le rendu de monnaie.
        entrees, left = {}, couvert
        for d, qty in reversed(needs):
            take = min(qty, left // d)
            if take > 0:
                entrees[d] = take
                left -= take * d
        if left > 0:
            # Reliquat : complété en petites coupures, au-delà de la cible.
            for d in DENOMINATIONS:
                if classes.get(d) != 'petite' or left < d:
                    continue
                take = left // d
                entrees[d] = entrees.get(d, 0) + take
                left -= take * d
        return entrees, sorties, besoin, couvert

    def action_replenish(self):
        """Prépare l'échange de coupures à présenter à la banque ou au
        guichet de la BCEAO.

        La banque est pré-sélectionnée quand une seule est déclarée sur la
        réserve ; sinon elle est choisie sur le mouvement, où la source
        (banque ou BCEAO) est exigée à la validation.
        """
        self.ensure_one()
        self._ensure_config()
        if not self.transit_account_id:
            raise UserError(_(
                "Configurez le compte de transfert de liquidités (585001) "
                "sur la réserve."))
        if not self.target_line_ids:
            raise UserError(_(
                "Définissez d'abord la composition cible de la réserve "
                "(onglet « Composition cible et alertes ») : c'est elle qui "
                "détermine les coupures à demander."))
        entrees, sorties, besoin, couvert = self._replenishment_proposal()
        if not besoin:
            raise UserError(_(
                "La composition cible est atteinte : aucune petite coupure "
                "ne manque en réserve."))
        if not couvert:
            raise UserError(_(
                "Aucune grosse coupure disponible en réserve pour financer "
                "l'échange (%(besoin)s manquant en petites coupures). "
                "Réapprovisionnez d'abord la réserve depuis la banque.",
                besoin=besoin))
        note = _("Réapprovisionnement proposé automatiquement à partir de la "
                 "composition cible.")
        if couvert < besoin:
            note += "\n" + _(
                "Besoin en petites coupures : %(besoin)s — couvert à hauteur "
                "de %(couvert)s seulement, faute de grosses coupures en "
                "réserve.", besoin=besoin, couvert=couvert)
        lines = []
        for d in DENOMINATIONS:
            qty_in = entrees.get(d, 0)
            qty_out = sorties.get(d, 0)
            if qty_in or qty_out:
                lines.append((0, 0, {'denom': str(d), 'qty_in': qty_in,
                                     'qty_out': qty_out}))
        movement = self.env['cash.reserve.movement'].create({
            'reserve_id': self.id,
            'movement_type': 'change',
            'cash_journal_id': self.bank_journal_ids.id
            if len(self.bank_journal_ids) == 1 else False,
            'line_ids': lines,
            'note': note,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _("Réapprovisionnement de la réserve"),
            'res_model': 'cash.reserve.movement',
            'view_mode': 'form',
            'res_id': movement.id,
            'target': 'current',
        }

    def action_generate_target_lines(self):
        """Pré-remplit la composition cible avec toutes les dénominations,
        pour n'avoir plus qu'à saisir les quantités et ajuster le classement
        petite / grosse coupure."""
        self.ensure_one()
        existing = {int(l.denom) for l in self.target_line_ids if l.denom}
        self.target_line_ids = [(0, 0, {'denom': str(d)})
                                for d in DENOMINATIONS if d not in existing]

    def action_new_movement(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _("Mouvement de réserve"),
            'res_model': 'cash.reserve.movement', 'view_mode': 'form',
            'target': 'current',
            'context': {'default_reserve_id': self.id},
        }

    def action_view_movements(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _("Mouvements"),
            'res_model': 'cash.reserve.movement', 'view_mode': 'list,form',
            'domain': [('reserve_id', '=', self.id)],
            'context': {'default_reserve_id': self.id},
        }

    def action_view_inventories(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _("Inventaires"),
            'res_model': 'cash.reserve.inventory', 'view_mode': 'list,form',
            'domain': [('reserve_id', '=', self.id)],
            'context': {'default_reserve_id': self.id},
        }

    def action_print_reconciliation(self):
        self.ensure_one()
        return self.env.ref(
            'cash_reserve.action_report_reserve_reconciliation'
        ).report_action(self)


class CashReserveTargetLine(models.Model):
    _name = 'cash.reserve.target.line'
    _description = "Composition cible de la réserve"
    _order = 'denom_value desc'

    reserve_id = fields.Many2one('cash.reserve', required=True,
                                 ondelete='cascade')
    denom = fields.Selection(DENOM_SELECTION, string="Dénomination",
                             required=True)
    denom_value = fields.Integer(compute='_compute_denom_value', store=True)
    denom_class = fields.Selection(
        DENOM_CLASS_SELECTION, string="Type de coupure",
        compute='_compute_denom_class', store=True, readonly=False,
        help="Les grosses coupures sont celles que la caisse accumule et "
             "que le réapprovisionnement fait SORTIR de la réserve ; les "
             "petites coupures sont celles qu'il fait ENTRER pour revenir "
             "à la composition cible. Proposé automatiquement, modifiable.")
    target_qty = fields.Float(string="Quantité cible")
    alert_qty = fields.Float(
        string="Seuil d'alerte",
        help="En dessous de cette quantité, la coupure est signalée comme "
             "à réapprovisionner (sur la réserve et dans l'analyse).")
    qty_available = fields.Float(string="En réserve",
                                 compute='_compute_qty_available')
    target_amount = fields.Monetary(string="Montant cible",
                                    compute='_compute_target_amount')
    currency_id = fields.Many2one(related='reserve_id.currency_id')

    @api.depends('denom')
    def _compute_denom_value(self):
        for line in self:
            line.denom_value = int(line.denom) if line.denom else 0

    @api.depends('denom')
    def _compute_denom_class(self):
        for line in self:
            line.denom_class = default_denom_class(line.denom) \
                if line.denom else False

    @api.depends('denom', 'reserve_id.movement_ids.state',
                 'reserve_id.movement_ids.line_ids.qty_in',
                 'reserve_id.movement_ids.line_ids.qty_out')
    def _compute_qty_available(self):
        for line in self:
            theo = line.reserve_id._theoretical_qty_by_denom() \
                if line.reserve_id else {}
            line.qty_available = theo.get(int(line.denom), 0.0) \
                if line.denom else 0.0

    @api.depends('denom', 'target_qty')
    def _compute_target_amount(self):
        for line in self:
            line.target_amount = (int(line.denom) if line.denom else 0) \
                * line.target_qty


class CashReserveMovement(models.Model):
    _name = 'cash.reserve.movement'
    _description = "Mouvement de réserve de monnaie"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default='/', copy=False,
                       readonly=True, index=True)
    reserve_id = fields.Many2one('cash.reserve', string="Réserve",
                                 required=True, ondelete='restrict')
    company_id = fields.Many2one(related='reserve_id.company_id', store=True)
    currency_id = fields.Many2one(related='reserve_id.currency_id')
    date = fields.Datetime(string="Date", default=fields.Datetime.now,
                           required=True)
    movement_type = fields.Selection([
        ('bank', "Réapprovisionnement depuis la banque"),
        ('change', "Réapprovisionnement de la réserve (coupures)"),
        ('bon', "Bon de réapprovisionnement (fonds de caisse)"),
        ('constitution', "Constitution d'un fonds de caisse"),
        ('fund_in', "Entrée depuis un fonds de caisse"),
        ('fund_out', "Sortie vers un fonds de caisse"),
        ('inventory', "Ajustement d'inventaire"),
    ], string="Type", required=True, default='bank')
    bon_id = fields.Many2one(
        'cash.fund.replenishment', string="Bon de réapprovisionnement",
        readonly=True, copy=False,
        help="Bon à l'origine de ce mouvement (entrée d'espèces remises "
             "par la caisse, ou sortie des coupures demandées).")
    source_type = fields.Selection([
        ('bank', "Banque"), ('bceao', "BCEAO"), ('other', "Autre")],
        string="Source", default='bank', required=True,
        help="Banque : retrait d'espèces ou échange de coupures auprès d'une "
             "des banques déclarées sur la réserve.\n"
             "BCEAO : échange de coupures au guichet de la BCEAO, à montant "
             "égal ; aucun journal de banque n'est mouvementé.\n"
             "Autre : échange de coupures auprès d'une autre source, à "
             "préciser ; même traitement comptable que la BCEAO.")
    source_other = fields.Char(
        string="Préciser la source",
        help="Auprès de qui l'échange de coupures est fait. Reporté dans le "
             "libellé de l'écriture.")
    bceao_allowed = fields.Boolean(related='reserve_id.bceao_source')
    cash_journal_id = fields.Many2one(
        'account.journal', string="Banque",
        domain="[('id', 'in', allowed_journal_ids)]",
        help="Banque auprès de laquelle le réapprovisionnement est fait : "
             "retrait d'espèces (l'écriture est portée sur ce journal) ou "
             "échange de coupures (la source est alors tracée, l'écriture "
             "restant un virement interne à valeur constante). Le choix est "
             "limité aux sources déclarées sur la réserve.")
    allowed_journal_ids = fields.Many2many(
        'account.journal', string="Sources autorisées",
        compute='_compute_allowed_journal_ids')
    state = fields.Selection([
        ('draft', "Brouillon"), ('done', "Validé"), ('cancel', "Annulé")],
        default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('cash.reserve.movement.line', 'movement_id',
                               string="Billetage", copy=True)
    amount_in = fields.Monetary(compute='_compute_amounts', store=True,
                                string="Montant entrant")
    amount_out = fields.Monetary(compute='_compute_amounts', store=True,
                                 string="Montant sortant")
    net_amount = fields.Monetary(compute='_compute_amounts', store=True,
                                 string="Montant net")
    account_move_ids = fields.Many2many('account.move', string="Écritures",
                                        copy=False)
    move_count = fields.Integer(compute='_compute_move_count')
    note = fields.Text(string="Remarques")

    @api.depends('reserve_id.bank_journal_ids')
    def _compute_allowed_journal_ids(self):
        """Sources déclarées sur la réserve ; à défaut, toutes les banques
        et caisses de la société."""
        for rec in self:
            journals = rec.reserve_id.bank_journal_ids
            if not journals:
                journals = self.env['account.journal'].search([
                    ('type', 'in', ('bank', 'cash')),
                    ('company_id', '=', rec.company_id.id or
                     self.env.company.id)])
            rec.allowed_journal_ids = journals

    @api.depends('line_ids.qty_in', 'line_ids.qty_out', 'line_ids.denom')
    def _compute_amounts(self):
        for rec in self:
            ain = sum(int(l.denom) * l.qty_in for l in rec.line_ids if l.denom)
            aout = sum(int(l.denom) * l.qty_out for l in rec.line_ids
                       if l.denom)
            rec.amount_in = ain
            rec.amount_out = aout
            rec.net_amount = ain - aout

    def _compute_move_count(self):
        for rec in self:
            rec.move_count = len(rec.account_move_ids)

    @api.onchange('reserve_id', 'movement_type', 'source_type')
    def _onchange_source_type(self):
        """Seul l'échange de coupures peut se faire hors banque (BCEAO ou
        autre source) : on ne retire des espèces que d'un compte bancaire
        de la société."""
        warning = False
        if self.movement_type != 'change':
            self.source_type = 'bank'
        elif self.source_type == 'bceao' and not self.bceao_allowed:
            self.source_type = 'bank'
            warning = {
                'title': _("BCEAO non autorisée"),
                'message': _("L'échange à la BCEAO n'est pas autorisé sur "
                             "cette réserve (case « Échange à la BCEAO »)."),
            }
        if self.source_type != 'bank':
            self.cash_journal_id = False
        if self.source_type != 'other':
            self.source_other = False
        if warning:
            return {'warning': warning}

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'cash.reserve.movement') or '/'
        return super().create(vals_list)

    def _create_move(self, journal, triplets, ref):
        """triplets : liste de (account, debit, credit, label)."""
        move = self.env['account.move'].create({
            'journal_id': journal.id,
            'date': (self.date or fields.Datetime.now()).date(),
            'ref': ref,
            'move_type': 'entry',
            'company_id': self.reserve_id.company_id.id,
            'line_ids': [(0, 0, {
                'account_id': acc.id, 'debit': dr, 'credit': cr, 'name': lbl,
            }) for acc, dr, cr, lbl in triplets],
        })
        move.action_post()
        return move

    def action_validate(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Ce mouvement n'est plus en brouillon."))
            if not rec.line_ids:
                raise UserError(_("Saisissez le billetage du mouvement."))
            # L'ajustement d'inventaire aligne le théorique sur le comptage
            # physique : il n'est pas soumis au contrôle de disponibilité.
            if rec.movement_type != 'inventory':
                rec._check_availability()
            rec.reserve_id._ensure_config()
            reserve = rec.reserve_id
            res_acc = reserve.account_id
            journal = reserve.journal_id
            moves = self.env['account.move']
            if rec.movement_type == 'change':
                # Réapprovisionnement de la réserve : échange de coupures
                # auprès d'une banque, de la BCEAO ou d'une autre source, à
                # montant égal. Les espèces transitent par le 585001 :
                # entrée   Dr 571200 / Cr 585001
                # sortie   Dr 585001 / Cr 571200
                if rec.source_type == 'bceao':
                    if not reserve.bceao_source:
                        raise UserError(_(
                            "L'échange à la BCEAO n'est pas autorisé sur la "
                            "réserve « %s ».", reserve.name))
                    source = _("BCEAO")
                elif rec.source_type == 'other':
                    if not rec.source_other:
                        raise UserError(_(
                            "Précisez auprès de qui l'échange de coupures "
                            "est effectué."))
                    source = rec.source_other
                elif not rec.cash_journal_id:
                    raise UserError(_(
                        "Sélectionnez la banque auprès de laquelle le "
                        "réapprovisionnement est effectué."))
                else:
                    source = rec.cash_journal_id.display_name
                if reserve.company_id.currency_id.compare_amounts(
                        rec.net_amount, 0.0) != 0:
                    raise UserError(_(
                        "Réapprovisionnement de la réserve : le montant "
                        "entrant (%(i)s) doit être égal au montant sortant "
                        "(%(o)s) — l'échange de coupures ne modifie pas la "
                        "valeur de la réserve.",
                        i=rec.amount_in, o=rec.amount_out))
                transit = reserve.transit_account_id
                if not transit:
                    raise UserError(_(
                        "Configurez le compte de transfert de liquidités "
                        "(585001) sur la réserve."))
                triplets = []
                if rec.amount_in > 0:
                    triplets += [
                        (res_acc, rec.amount_in, 0.0,
                         _("Coupures reçues (%s)", source)),
                        (transit, 0.0, rec.amount_in,
                         _("Transfert de liquidités")),
                    ]
                if rec.amount_out > 0:
                    triplets += [
                        (transit, rec.amount_out, 0.0,
                         _("Transfert de liquidités")),
                        (res_acc, 0.0, rec.amount_out,
                         _("Coupures remises (%s)", source)),
                    ]
                if triplets:
                    moves |= rec._create_move(
                        journal, triplets,
                        _("Réapprovisionnement de la réserve %s", rec.name))
            elif rec.movement_type in ('bon', 'constitution', 'fund_out',
                                       'inventory'):
                # La composition de la réserve change ; les écritures sont
                # portées par le bon, la constitution du fonds ou
                # l'inventaire.
                pass
            elif rec.movement_type == 'fund_in':
                # Entrée des espèces remises par une caisse (sortie fond de
                # caisse au point de vente). L'approbation par la
                # comptabilité constate l'entrée en réserve :
                # Dr 571200 / Cr 585001.
                transit = reserve.transit_account_id
                if not transit:
                    raise UserError(_(
                        "Configurez le compte de transfert de liquidités "
                        "(585001) sur la réserve."))
                amount = rec.amount_in
                if amount <= 0:
                    raise UserError(_("Le billetage entrant est vide."))
                moves |= rec._create_move(journal, [
                    (res_acc, amount, 0.0,
                     _("Entrée en réserve (fonds de caisse)")),
                    (transit, 0.0, amount, _("Transfert de liquidités")),
                ], _("Entrée réserve %s", rec.name))
            else:  # bank : réapprovisionnement de la réserve depuis la banque
                if rec.source_type != 'bank':
                    raise UserError(_(
                        "On ne retire des espèces que d'une banque de la "
                        "société. Pour un échange de coupures à la BCEAO ou "
                        "auprès d'une autre source, choisissez le type "
                        "« Réapprovisionnement de la réserve (coupures) »."))
                if not rec.cash_journal_id:
                    raise UserError(_("Sélectionnez le journal de banque."))
                bank_acc = rec.cash_journal_id.default_account_id
                if not bank_acc:
                    raise UserError(_("Le journal « %s » n'a pas de compte "
                                      "par défaut.", rec.cash_journal_id.name))
                amount = rec.amount_in
                if amount <= 0:
                    raise UserError(_("Le billetage entrant est vide."))
                # Dr 571200 Réserve centrale / Cr 521 Banque
                moves |= rec._create_move(journal, [
                    (res_acc, amount, 0.0, _("Réapprovisionnement réserve")),
                    (bank_acc, 0.0, amount, _("Retrait banque en monnaie")),
                ], _("Réapprovisionnement réserve %s", rec.name))
            rec.write({'state': 'done', 'account_move_ids': [(6, 0, moves.ids)]})
            rec.message_post(body=_("Mouvement validé par %(u)s.",
                                    u=self.env.user.name))

    def action_generate_lines(self):
        """Pré-remplit le billetage avec toutes les dénominations, afin de
        saisir les quantités face à ce qui reste en réserve."""
        self.ensure_one()
        existing = {int(l.denom) for l in self.line_ids if l.denom}
        self.line_ids = [(0, 0, {'denom': str(d)})
                         for d in DENOMINATIONS if d not in existing]

    def _check_availability(self):
        """Interdit de sortir plus de coupures qu'il n'y en a en réserve."""
        self.ensure_one()
        theo = self.reserve_id._theoretical_qty_by_denom()
        short = []
        for line in self.line_ids:
            if not line.denom or line.qty_out <= 0:
                continue
            available = theo.get(int(line.denom), 0.0)
            if line.qty_out > available:
                short.append(_(
                    "· %(denom)s : sortie de %(out)s pour %(avail)s "
                    "disponible(s)",
                    denom='{:,}'.format(int(line.denom)).replace(',', ' '),
                    out=int(line.qty_out), avail=int(available)))
        if short:
            raise UserError(_(
                "⛔ Stock de réserve insuffisant\n\n%s\n\n"
                "Corrigez les quantités sorties ou réapprovisionnez la "
                "réserve avant de valider.", "\n".join(short)))

    def action_cancel(self):
        for rec in self:
            if rec.state == 'done':
                for move in rec.account_move_ids.filtered(
                        lambda m: m.state == 'posted'):
                    move.button_draft()
                    move.button_cancel()
            rec.state = 'cancel'

    def action_view_moves(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _("Écritures"),
            'res_model': 'account.move',
            'domain': [('id', 'in', self.account_move_ids.ids)],
            'view_mode': 'list,form',
        }


class CashReserveMovementLine(models.Model):
    _name = 'cash.reserve.movement.line'
    _description = "Billetage d'un mouvement de réserve"
    _order = 'denom_value desc'

    movement_id = fields.Many2one('cash.reserve.movement', required=True,
                                  ondelete='cascade')
    denom = fields.Selection(DENOM_SELECTION, string="Dénomination",
                             required=True)
    denom_value = fields.Integer(compute='_compute_denom_value', store=True)
    qty_in = fields.Float(string="Entrée (qté)", default=0.0)
    qty_out = fields.Float(string="Sortie (qté)", default=0.0)
    qty_available = fields.Float(
        string="Disponible en réserve", compute='_compute_qty_available',
        help="Quantité actuellement en réserve pour cette coupure "
             "(mouvements validés). Une sortie ne peut pas la dépasser.")
    amount = fields.Monetary(string="Montant net",
                             compute='_compute_amount')
    currency_id = fields.Many2one(related='movement_id.currency_id')

    def init(self):
        """Les quantités laissées vides étaient stockées à NULL : en SQL,
        « qty_in - qty_out » vaut alors NULL et la ligne disparaissait du
        cumul de l'analyse de réserve. On normalise l'existant à 0."""
        self.env.cr.execute("""
            UPDATE cash_reserve_movement_line
               SET qty_in = COALESCE(qty_in, 0),
                   qty_out = COALESCE(qty_out, 0)
             WHERE qty_in IS NULL OR qty_out IS NULL
        """)

    @api.depends('denom')
    def _compute_denom_value(self):
        for line in self:
            line.denom_value = int(line.denom) if line.denom else 0

    @api.depends('denom', 'movement_id.reserve_id')
    def _compute_qty_available(self):
        for line in self:
            reserve = line.movement_id.reserve_id
            theo = reserve._theoretical_qty_by_denom() if reserve else {}
            line.qty_available = theo.get(int(line.denom), 0.0) \
                if line.denom else 0.0

    @api.depends('denom', 'qty_in', 'qty_out')
    def _compute_amount(self):
        for line in self:
            d = int(line.denom) if line.denom else 0
            line.amount = d * (line.qty_in - line.qty_out)


class CashReserveInventory(models.Model):
    _name = 'cash.reserve.inventory'
    _description = "Inventaire physique de la réserve"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string="Référence", default='/', copy=False,
                       readonly=True, index=True)
    reserve_id = fields.Many2one('cash.reserve', string="Réserve",
                                 required=True, ondelete='restrict')
    company_id = fields.Many2one(related='reserve_id.company_id', store=True)
    currency_id = fields.Many2one(related='reserve_id.currency_id')
    date = fields.Datetime(string="Date", default=fields.Datetime.now,
                           required=True)
    state = fields.Selection([
        ('draft', "Brouillon"), ('done', "Validé"), ('cancel', "Annulé")],
        default='draft', required=True, tracking=True, copy=False)
    line_ids = fields.One2many('cash.reserve.inventory.line', 'inventory_id',
                               string="Billetage physique", copy=True)
    physical_amount = fields.Monetary(compute='_compute_physical_amount',
                                      store=True, string="Montant physique")
    theoretical_amount = fields.Monetary(compute='_compute_difference',
                                         string="Montant théorique")
    difference_amount = fields.Monetary(compute='_compute_difference',
                                        string="Écart")
    account_move_id = fields.Many2one(
        'account.move', string="Écriture d'écart", readonly=True, copy=False,
        help="Écriture constatant l'écart d'inventaire : Dr 571200 / "
             "Cr 585001 pour un excédent, sens inverse pour un manquant.")
    note = fields.Text(string="Remarques")

    # Méthodes de calcul distinctes pour les champs stockés et non stockés
    # (exigence Odoo 19 : un même compute ne doit pas mélanger les deux).
    @api.depends('line_ids.qty_physique', 'line_ids.denom')
    def _compute_physical_amount(self):
        for rec in self:
            rec.physical_amount = sum(
                int(l.denom) * l.qty_physique for l in rec.line_ids if l.denom)

    @api.depends('physical_amount', 'reserve_id', 'state')
    def _compute_difference(self):
        for rec in self:
            theo = rec.reserve_id._theoretical_qty_by_denom() \
                if rec.reserve_id else {}
            rec.theoretical_amount = sum(
                d * q for d, q in theo.items())
            rec.difference_amount = rec.physical_amount - rec.theoretical_amount

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'cash.reserve.inventory') or '/'
        return super().create(vals_list)

    def action_generate_lines(self):
        """Pré-remplit le billetage physique avec les dénominations et la
        quantité théorique courante (à corriger au comptage)."""
        self.ensure_one()
        theo = self.reserve_id._theoretical_qty_by_denom()
        self.line_ids = [(5, 0, 0)] + [(0, 0, {
            'denom': str(d), 'qty_physique': theo.get(d, 0.0),
        }) for d in DENOMINATIONS]

    def action_validate(self):
        for rec in self:
            if rec.state != 'draft':
                raise UserError(_("Cet inventaire n'est plus en brouillon."))
            if not rec.line_ids:
                raise UserError(_("Saisissez le billetage physique."))
            # Mouvement d'ajustement pour aligner le théorique sur le physique
            theo = rec.reserve_id._theoretical_qty_by_denom()
            ecart = rec.physical_amount - sum(d * q for d, q in theo.items())
            adj_lines = []
            for line in rec.line_ids:
                d = int(line.denom)
                delta = line.qty_physique - theo.get(d, 0.0)
                if rec.company_id.currency_id.compare_amounts(delta, 0.0) == 0:
                    continue
                adj_lines.append((0, 0, {
                    'denom': line.denom,
                    'qty_in': delta if delta > 0 else 0.0,
                    'qty_out': -delta if delta < 0 else 0.0,
                }))
            if adj_lines:
                rec._create_adjustment(adj_lines)
            if rec.company_id.currency_id.compare_amounts(ecart, 0.0) != 0:
                rec.account_move_id = rec._post_gap_move(ecart)
            rec.state = 'done'
            rec.message_post(body=_(
                "Inventaire validé par %(u)s. Écart : %(e)s.",
                u=self.env.user.name, e=rec.difference_amount))

    def _post_gap_move(self, ecart):
        """Écriture de l'écart d'inventaire : Dr 571200 / Cr 585001 pour un
        excédent, sens inverse pour un manquant."""
        self.ensure_one()
        reserve = self.reserve_id
        reserve._ensure_config()
        if not reserve.transit_account_id:
            raise UserError(_(
                "Configurez le compte de transfert de liquidités (585001) "
                "sur la réserve pour constater l'écart d'inventaire."))
        amount = abs(ecart)
        if ecart > 0:
            triplets = [
                (reserve.account_id, amount, 0.0,
                 _("Écart d'inventaire (excédent)")),
                (reserve.transit_account_id, 0.0, amount,
                 _("Transfert de liquidités")),
            ]
        else:
            triplets = [
                (reserve.transit_account_id, amount, 0.0,
                 _("Transfert de liquidités")),
                (reserve.account_id, 0.0, amount,
                 _("Écart d'inventaire (manquant)")),
            ]
        move = self.env['account.move'].create({
            'journal_id': reserve.journal_id.id,
            'date': (self.date or fields.Datetime.now()).date(),
            'ref': _("Écart d'inventaire %s", self.name),
            'move_type': 'entry',
            'company_id': self.company_id.id,
            'line_ids': [(0, 0, {
                'account_id': acc.id, 'debit': dr, 'credit': cr, 'name': lbl,
            }) for acc, dr, cr, lbl in triplets],
        })
        move.action_post()
        return move

    def action_view_move(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _("Écriture d'écart"),
            'res_model': 'account.move', 'view_mode': 'form',
            'res_id': self.account_move_id.id,
        }

    def _create_adjustment(self, adj_lines):
        """Aligne le billetage théorique sur le physique compté, via un
        mouvement d'ajustement. L'écart en valeur est constaté par une
        écriture dédiée (voir ``_post_gap_move``)."""
        self.ensure_one()
        movement = self.env['cash.reserve.movement'].create({
            'reserve_id': self.reserve_id.id,
            'movement_type': 'inventory',
            'date': self.date,
            'line_ids': adj_lines,
            'note': _("Ajustement d'inventaire %s", self.name),
        })
        movement.state = 'done'
        return movement


class CashReserveInventoryLine(models.Model):
    _name = 'cash.reserve.inventory.line'
    _description = "Billetage physique d'un inventaire de réserve"
    _order = 'denom_value desc'

    inventory_id = fields.Many2one('cash.reserve.inventory', required=True,
                                   ondelete='cascade')
    denom = fields.Selection(DENOM_SELECTION, string="Dénomination",
                             required=True)
    denom_value = fields.Integer(compute='_compute_denom_value', store=True)
    qty_theorique = fields.Float(string="Qté théorique",
                                 compute='_compute_theorique')
    qty_physique = fields.Float(string="Qté physique")
    ecart_qty = fields.Float(string="Écart (qté)", compute='_compute_theorique')
    amount = fields.Monetary(string="Montant physique",
                             compute='_compute_amount')
    currency_id = fields.Many2one(related='inventory_id.currency_id')

    @api.depends('denom')
    def _compute_denom_value(self):
        for line in self:
            line.denom_value = int(line.denom) if line.denom else 0

    @api.depends('denom', 'qty_physique', 'inventory_id.reserve_id')
    def _compute_theorique(self):
        for line in self:
            theo = line.inventory_id.reserve_id._theoretical_qty_by_denom() \
                if line.inventory_id.reserve_id else {}
            tq = theo.get(int(line.denom), 0.0) if line.denom else 0.0
            line.qty_theorique = tq
            line.ecart_qty = line.qty_physique - tq

    @api.depends('denom', 'qty_physique')
    def _compute_amount(self):
        for line in self:
            line.amount = (int(line.denom) if line.denom else 0) \
                * line.qty_physique


class CashReserveStock(models.Model):
    """Analyse du stock de la réserve : quantité restante par coupure
    (somme des mouvements validés), avec l'écart par rapport au dernier
    inventaire validé."""
    _name = 'cash.reserve.stock'
    _description = "Analyse du stock de la réserve"
    _auto = False
    _order = 'reserve_id, denom_value desc'

    reserve_id = fields.Many2one('cash.reserve', string="Réserve",
                                 readonly=True)
    company_id = fields.Many2one('res.company', string="Société",
                                 readonly=True)
    currency_id = fields.Many2one('res.currency', readonly=True)
    denom_value = fields.Integer(string="Coupure", readonly=True)
    qty = fields.Float(string="Quantité en réserve", readonly=True)
    qty_in = fields.Float(string="Entrées (qté)", readonly=True)
    qty_out = fields.Float(string="Sorties (qté)", readonly=True)
    amount = fields.Monetary(string="Montant", readonly=True)
    qty_physical = fields.Float(string="Qté dernier inventaire",
                                compute='_compute_inventory')
    ecart_qty = fields.Float(string="Écart (qté)",
                             compute='_compute_inventory')

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE OR REPLACE VIEW cash_reserve_stock AS (
                SELECT
                    MIN(l.id) AS id,
                    m.reserve_id AS reserve_id,
                    r.company_id AS company_id,
                    c.currency_id AS currency_id,
                    l.denom::integer AS denom_value,
                    SUM(COALESCE(l.qty_in, 0) - COALESCE(l.qty_out, 0))
                        AS qty,
                    SUM(COALESCE(l.qty_in, 0)) AS qty_in,
                    SUM(COALESCE(l.qty_out, 0)) AS qty_out,
                    SUM((COALESCE(l.qty_in, 0) - COALESCE(l.qty_out, 0))
                        * l.denom::integer) AS amount
                FROM cash_reserve_movement_line l
                JOIN cash_reserve_movement m ON m.id = l.movement_id
                JOIN cash_reserve r ON r.id = m.reserve_id
                JOIN res_company c ON c.id = r.company_id
                WHERE m.state = 'done'
                GROUP BY m.reserve_id, r.company_id, c.currency_id, l.denom
            )
        """)

    def _compute_inventory(self):
        for rec in self:
            inv = rec.reserve_id._last_inventory() if rec.reserve_id else None
            line = None
            if inv:
                line = inv.line_ids.filtered(
                    lambda l: int(l.denom) == rec.denom_value)[:1]
            rec.qty_physical = line.qty_physique if line else 0.0
            rec.ecart_qty = (rec.qty_physical - rec.qty) if inv else 0.0
