# -*- coding: utf-8 -*-
"""Choix du cheque au moment du paiement.

Le standard ne propose qu'une case texte libre (`check_number`). Ici le
numero est choisi parmi les cheques disponibles du carnet rattache au
journal, et le champ standard reste alimente pour que l'impression de
cheque et les libelles d'ecriture continuent de fonctionner.

Un cheque d'un carnet de portage impose sa contrepartie (compte de mandat)
au paiement : le paiement pour le compte d'un tiers ne peut ni partir sur le
compte fournisseur de la societe, ni consommer un cheque propre.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

CODES_CHEQUE = ('check_printing', 'cheque_recu')


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    cheque_id = fields.Many2one(
        'cheque.bancaire', string="Cheque", copy=False,
        index='btree_not_null',
        domain="['&', ('state', 'in', ('disponible', 'affecte')),"
               " '&', ('sens', '=', cheque_sens),"
               " '|', ('journal_id', '=', False),"
               " ('journal_id', '=', journal_id)]",
        help="Cheque du registre consomme par ce paiement. Le numero est "
             "reporte sur le champ standard « Numero de cheque ».")
    cheque_sens = fields.Char(
        string="Sens du cheque", compute='_compute_cheque_sens')
    afficher_cheque = fields.Boolean(compute='_compute_afficher_cheque')
    pour_compte_de_id = fields.Many2one(
        related='cheque_id.pour_compte_de_id', string="Pour le compte de")
    contrepartie_libre = fields.Boolean(
        related='journal_id.contrepartie_libre')

    # Le standard tire le numero de la sequence du journal a la
    # comptabilisation quand la numerotation est geree par Odoo, et ecrase
    # ainsi le numero choisi en brouillon. Un cheque du registre porte deja
    # son numero : pour ce paiement, la sequence ne s'applique pas.
    check_manual_sequencing = fields.Boolean(
        related=False, compute='_compute_check_manual_sequencing')

    # ------------------------------------------------------------------ calculs
    @api.depends('payment_type')
    def _compute_cheque_sens(self):
        for payment in self:
            payment.cheque_sens = \
                'emis' if payment.payment_type == 'outbound' else 'recu'

    @api.depends('payment_method_line_id.code')
    def _compute_afficher_cheque(self):
        for payment in self:
            payment.afficher_cheque = \
                payment.payment_method_line_id.code in CODES_CHEQUE

    @api.depends('journal_id.check_manual_sequencing', 'cheque_id')
    def _compute_check_manual_sequencing(self):
        for payment in self:
            payment.check_manual_sequencing = \
                payment.journal_id.check_manual_sequencing \
                and not payment.cheque_id

    @api.depends('cheque_id')
    def _compute_check_number(self):
        super()._compute_check_number()
        for payment in self:
            if payment.cheque_id \
                    and payment.payment_method_code == 'check_printing':
                payment.check_number = payment.cheque_id.numero

    @api.depends('cheque_id.carnet_id.compte_mandat_id')
    def _compute_destination_account_id(self):
        super()._compute_destination_account_id()
        for payment in self:
            if payment.state != 'draft' and payment.move_id:
                # Comptabilise, le paiement garde la contrepartie de son
                # ecriture : changer de cheque ne la deplace pas.
                _liquidite, contrepartie, _autres = payment._seek_for_lines()
                if contrepartie:
                    payment.destination_account_id = contrepartie[0].account_id
                continue
            compte = payment.cheque_id.carnet_id.compte_mandat_id
            if compte:
                payment.destination_account_id = compte

    # ------------------------------------------------------------------ ecriture
    @api.model_create_multi
    def create(self, vals_list):
        payments = super().create(vals_list)
        for payment in payments.filtered('cheque_id'):
            payment.cheque_id._affecter(payment)
        return payments

    def write(self, vals):
        suivis = ('cheque_id', 'amount', 'partner_id', 'date')
        precedents = {p.id: p.cheque_id for p in self} \
            if 'cheque_id' in vals else {}

        res = super().write(vals)

        if any(champ in vals for champ in suivis):
            for payment in self:
                ancien = precedents.get(payment.id)
                if ancien and ancien != payment.cheque_id \
                        and ancien.state == 'affecte':
                    ancien.action_liberer()
                if payment.cheque_id and payment.state == 'draft':
                    payment.cheque_id._affecter(payment)
        return res

    # ------------------------------------------------------------------ etats
    def action_post(self):
        self._verifier_portage()
        res = super().action_post()
        for payment in self.filtered('cheque_id'):
            payment.cheque_id._emettre()
            payment._reporter_numero_cheque()
        return res

    def action_draft(self):
        res = super().action_draft()
        for payment in self.filtered('cheque_id'):
            if payment.cheque_id.state == 'emis':
                payment.cheque_id.state = 'affecte'
        return res

    def action_cancel(self):
        res = super().action_cancel()
        for payment in self.filtered('cheque_id'):
            if payment.cheque_id.state in ('affecte', 'emis'):
                payment.cheque_id.action_liberer()
        return res

    # ------------------------------------------------------------------ controles
    def _verifier_portage(self):
        """Cheque de portage et compte de mandat vont ensemble.

        La contrepartie est le critere comptable du portage ; le carnet
        n'en est que le support. Les deux doivent donc dire la meme chose,
        dans un sens comme dans l'autre.
        """
        comptes_mandat = self.env['cheque.carnet'].search([
            ('compte_mandat_id', '!=', False),
            ('company_id', 'in', self.company_id.ids),
        ]).compte_mandat_id
        for payment in self.filtered(
                lambda p: p.payment_type == 'outbound'):
            impose = payment.cheque_id.carnet_id.compte_mandat_id
            if impose and payment.destination_account_id != impose:
                raise UserError(_(
                    "Le cheque %(numero)s est tire sur le carnet « %(carnet)s "
                    "» pour le compte de %(mandant)s : la contrepartie du "
                    "paiement doit etre %(compte)s, pas %(actuel)s.",
                    numero=payment.cheque_id.numero,
                    carnet=payment.cheque_id.carnet_id.name,
                    mandant=payment.cheque_id.pour_compte_de_id.display_name,
                    compte=impose.display_name,
                    actuel=payment.destination_account_id.display_name))
            if payment.afficher_cheque and not impose \
                    and payment.destination_account_id in comptes_mandat:
                raise UserError(_(
                    "Le paiement %(paiement)s est passe en %(compte)s "
                    "(portage) : il doit consommer un cheque d'un carnet de "
                    "portage, pas %(cheque)s.",
                    paiement=payment.display_name,
                    compte=payment.destination_account_id.display_name,
                    cheque=payment.cheque_id.numero
                    or _("un cheque hors registre")))

    # ------------------------------------------------------------------ helpers
    def _reporter_numero_cheque(self):
        """Aligne les champs standards sur le cheque choisi.

        Filet de securite : le numero est deja calcule depuis le cheque en
        brouillon (`_compute_check_number`), mais on le reaffirme apres la
        comptabilisation. Pour un cheque recu, le numero part dans le memo,
        seul endroit ou le moteur de rapprochement standard ira le chercher.
        """
        for payment in self.filtered('cheque_id'):
            numero = payment.cheque_id.numero
            if payment.payment_method_code == 'check_printing':
                if payment.check_number != numero:
                    payment.check_number = numero
            elif not (payment.memo or '').strip():
                payment.memo = _("Cheque %s", numero)

    def _substituer_cheque(self, ancien, nouveau):
        """Remplace le cheque d'un paiement deja comptabilise.

        L'ecriture ne change pas (meme beneficiaire, meme montant, meme
        contrepartie) : seul le numero est remplace, sur le paiement, dans
        son memo et dans les libelles de son ecriture.
        """
        self.ensure_one()
        self.cheque_id = nouveau
        nouveau._affecter(self)
        nouveau._emettre()
        if self.payment_method_code == 'check_printing':
            self.check_number = nouveau.numero
        self._remplacer_numero_memo(ancien, nouveau)
        for ligne in self.move_id.line_ids:
            if ancien.numero and ancien.numero in (ligne.name or ''):
                ligne.name = ligne.name.replace(ancien.numero, nouveau.numero)
        self.message_post(body=_(
            "Cheque %(ancien)s remplace par le cheque %(nouveau)s.",
            ancien=ancien.numero, nouveau=nouveau.numero))

    def _remplacer_numero_memo(self, ancien, nouveau):
        """Le memo cite le numero du cheque (« OP-... / CHQ n° / ... ») :
        il suit le remplacement."""
        for payment in self:
            if ancien.numero and ancien.numero in (payment.memo or ''):
                payment.memo = payment.memo.replace(
                    ancien.numero, nouveau.numero)

    def _ligne_releve_du_cheque(self):
        """Ligne de releve qui a solde le compte d'attente du paiement.

        Le cheque n'est debite que lorsque la ligne d'attente (521203 pour
        un cheque emis) est entierement lettree avec une ligne de releve.
        L'etat « paye » du paiement ne suffit pas : il est aussi atteint
        quand la facture reglee est soldee, avant tout passage en banque.
        """
        self.ensure_one()
        if self.state == 'draft' or not self.move_id:
            return self.env['account.bank.statement.line']
        liquidite = self._seek_for_lines()[0].filtered(
            lambda l: l.account_id.reconcile)
        if not liquidite or not all(liquidite.mapped('reconciled')):
            return self.env['account.bank.statement.line']
        partielles = liquidite.matched_debit_ids | liquidite.matched_credit_ids
        contreparties = (partielles.debit_move_id
                         | partielles.credit_move_id) - liquidite
        return contreparties.move_id.statement_line_id[:1]

    def _synchroniser_cheque_releve(self):
        """Encaisse le cheque quand son paiement est rapproche du releve, et
        le remet « Emis » si ce rapprochement est defait."""
        for payment in self.filtered('cheque_id'):
            cheque = payment.cheque_id
            if cheque.state not in ('emis', 'encaisse'):
                continue
            ligne = payment._ligne_releve_du_cheque()
            if ligne:
                cheque._encaisser(ligne)
                if not ligne.cheque_id:
                    ligne.cheque_id = cheque
            elif cheque.state == 'encaisse':
                cheque._desencaisser()

    def _libelle_cheque(self):
        """Reference textuelle du cheque, pour les recherches de lettrage."""
        self.ensure_one()
        return self.check_number or self.cheque_id.numero or ''

    def action_voir_cheque(self):
        self.ensure_one()
        if not self.cheque_id:
            raise UserError(_("Aucun cheque n'est rattache a ce paiement."))
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'cheque.bancaire',
            'res_id': self.cheque_id.id,
            'view_mode': 'form',
        }
