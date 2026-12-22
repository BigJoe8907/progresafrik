# -*- coding: utf-8 -*-
"""Annuler ou rejeter un cheque, et le remplacer.

Le numero annule reste dans la sequence, avec son motif et son
proces-verbal : c'est ce qui permet de justifier un trou dans le carnet.
Le cheque de remplacement reprend le meme paiement tant que le premier n'a
pas ete debite : la dette reglee, le beneficiaire et l'ecriture sont les
memes, seul le numero change. Un cheque debite puis recredite par la banque
se traite au releve : le paiement d'origine reste paye, le remplacement est
un nouveau paiement.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.cheque_bancaire import MOTIFS


class ChequeAnnulationWizard(models.TransientModel):
    _name = 'cheque.annulation.wizard'
    _description = "Annulation ou rejet d'un cheque"

    cheque_id = fields.Many2one(
        'cheque.bancaire', string="Cheque", required=True, readonly=True)
    operation = fields.Selection([
        ('annuler', "Annuler"),
        ('rejeter', "Rejet bancaire"),
    ], string="Operation", required=True, default='annuler')
    motif = fields.Selection(MOTIFS, string="Motif", required=True)
    note = fields.Text(string="Precisions")
    pv_fichier = fields.Binary(string="Proces-verbal")
    pv_nom_fichier = fields.Char(string="Nom du fichier du PV")

    payment_id = fields.Many2one(related='cheque_id.payment_id')
    paiement_comptabilise = fields.Boolean(
        compute='_compute_situation')
    peut_remplacer = fields.Boolean(compute='_compute_situation')
    remplacer = fields.Boolean(
        string="Remplacer par un autre cheque", default=True)
    nouveau_cheque_id = fields.Many2one(
        'cheque.bancaire', string="Cheque de remplacement",
        compute='_compute_nouveau_cheque_id', store=True, readonly=False,
        domain="[('state', '=', 'disponible'), ('sens', '=', 'emis'),"
               " ('journal_id', '=', journal_id), ('id', '!=', cheque_id)]")
    journal_id = fields.Many2one(related='cheque_id.journal_id')
    date_remise = fields.Date(
        string="Date de remise du remplacant",
        default=fields.Date.context_today,
        help="Date a laquelle le cheque de remplacement est remis au "
             "beneficiaire.")
    avertissement = fields.Text(compute='_compute_situation')

    # ------------------------------------------------------------------ calculs
    @api.depends('cheque_id', 'remplacer', 'operation')
    def _compute_situation(self):
        for wizard in self:
            cheque = wizard.cheque_id
            paiement = cheque.payment_id
            wizard.paiement_comptabilise = bool(paiement) \
                and paiement.state != 'draft'
            wizard.peut_remplacer = bool(paiement) \
                and cheque.state in ('affecte', 'emis')
            if cheque.state == 'encaisse':
                wizard.avertissement = _(
                    "Ce cheque a ete debite. Enregistrez le recredit sur le "
                    "releve (contrepartie du paiement d'origine), puis "
                    "emettez le remplacement par un nouveau paiement.")
            elif wizard.paiement_comptabilise and not wizard.remplacer:
                wizard.avertissement = _(
                    "Sans remplacement, le paiement %s sera annule : son "
                    "ecriture disparait, la dette reste ouverte.",
                    paiement.display_name)
            else:
                wizard.avertissement = False

    @api.depends('cheque_id', 'remplacer')
    def _compute_nouveau_cheque_id(self):
        # Les cheques se consomment dans l'ordre du carnet : le remplacant
        # naturel est le premier disponible apres le cheque annule.
        for wizard in self:
            cheque = wizard.cheque_id
            carnet = cheque.carnet_id
            if not (wizard.remplacer and carnet) or wizard.nouveau_cheque_id:
                continue
            suivants = carnet.cheque_ids.filtered(
                lambda c: c.state == 'disponible'
                and carnet._dans_plage(c.numero)
                and int(c.numero) > int(cheque.numero))
            wizard.nouveau_cheque_id = \
                suivants.sorted(lambda c: int(c.numero))[:1] \
                or carnet.prochain_disponible()

    # ------------------------------------------------------------------ action
    def action_valider(self):
        self.ensure_one()
        cheque = self.cheque_id
        self._verifier()

        etat = 'rejete' if self.operation == 'rejeter' else 'annule'
        cheque.write({
            'motif': self.motif,
            'note': "\n".join(filter(None, [cheque.note, self.note])),
            **({'pv_fichier': self.pv_fichier,
                'pv_nom_fichier': self.pv_nom_fichier}
               if self.pv_fichier else {}),
        })

        if cheque.state == 'encaisse':
            # Le paiement est paye et rapproche : on n'y touche pas.
            cheque.state = etat
            cheque.message_post(body=_(
                "Cheque rejete apres debit (%s).",
                dict(MOTIFS)[self.motif]))
            return True

        paiement = cheque.payment_id
        remplacant = self.nouveau_cheque_id \
            if self.remplacer and self.peut_remplacer else \
            self.env['cheque.bancaire']
        cheque._detacher(etat)

        if remplacant:
            cheque.remplace_par_id = remplacant
            if paiement.state == 'draft':
                paiement.cheque_id = remplacant
                paiement._remplacer_numero_memo(cheque, remplacant)
            else:
                paiement._substituer_cheque(cheque, remplacant)
                remplacant.date_emission = self.date_remise
        elif paiement and paiement.state != 'draft':
            # Plus de cheque, plus de paiement : l'ecriture est retiree.
            paiement.action_draft()
            paiement.action_cancel()

        cheque.message_post(body=_(
            "%(operation)s (%(motif)s).%(suite)s",
            operation=dict(self._fields['operation'].selection)[self.operation],
            motif=dict(MOTIFS)[self.motif],
            suite=_(" Remplace par le cheque %s.", remplacant.numero)
            if remplacant else ""))
        return True

    def _verifier(self):
        cheque = self.cheque_id
        if self.operation == 'rejeter' \
                and cheque.state not in ('emis', 'encaisse'):
            raise UserError(_(
                "Seul un cheque remis (emis ou encaisse) peut etre rejete "
                "par la banque."))
        if self.operation == 'annuler' \
                and cheque.state in ('encaisse', 'annule', 'rejete'):
            raise UserError(_(
                "Le cheque %s ne peut plus etre annule.", cheque.numero))
        if self.remplacer and self.peut_remplacer:
            nouveau = self.nouveau_cheque_id
            if not nouveau:
                raise UserError(_(
                    "Choisissez le cheque de remplacement, ou decochez "
                    "« Remplacer par un autre cheque »."))
            if nouveau.state != 'disponible':
                raise UserError(_(
                    "Le cheque %s n'est pas disponible.", nouveau.numero))
            if nouveau.journal_id != cheque.journal_id:
                raise UserError(_(
                    "Le cheque de remplacement doit etre tire sur le meme "
                    "compte bancaire (%s).", cheque.journal_id.display_name))
            if nouveau.carnet_id.compte_mandat_id \
                    != cheque.carnet_id.compte_mandat_id:
                raise UserError(_(
                    "Le cheque %(nouveau)s n'appartient pas a un carnet de "
                    "meme nature que le %(ancien)s (portage ou cheques "
                    "propres) : la contrepartie du paiement changerait.",
                    nouveau=nouveau.numero, ancien=cheque.numero))
