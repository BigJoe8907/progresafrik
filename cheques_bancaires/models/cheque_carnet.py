# -*- coding: utf-8 -*-
"""Carnets de cheques recus de la banque.

Un carnet porte une plage de numeros continue sur un journal de banque
donne. Les numeros sont manipules en chaine et non en entier : les carnets
reels sont numerotes avec des zeros de tete (0000123) qu'il faut restituer
tels quels sur le cheque imprime et sur le releve.

Cycle : Brouillon -> Genere. La generation fige la plage ; pour allonger
(ou corriger) un carnet, on le remet en brouillon, on change la plage et on
regenere : seuls les cheques manquants sont crees.

Un carnet de portage (« pour le compte de » un mandant) impose sa
contrepartie aux paiements qui consomment ses cheques : c'est ce qui separe
en comptabilite les cheques tires pour un tiers des cheques propres.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

# Champs qui definissent la plage : figes tant que le carnet est genere.
CHAMPS_PLAGE = ('journal_id', 'numero_debut', 'nombre')


class ChequeCarnet(models.Model):
    _name = 'cheque.carnet'
    _description = "Carnet de cheques"
    _inherit = ['mail.thread']
    _order = 'journal_id, numero_debut'
    _check_company_auto = True

    name = fields.Char(
        string="Reference", required=True, tracking=True,
        help="Reference du carnet telle qu'imprimee par la banque.")
    serie = fields.Char(
        string="Numero de serie", tracking=True,
        help="Serie du chequier (ex. ECB), affichee devant le numero du "
             "cheque : « ECB 12453 ».")
    journal_id = fields.Many2one(
        'account.journal', string="Journal de banque", required=True,
        domain="[('type', '=', 'bank')]", tracking=True)
    company_id = fields.Many2one(
        related='journal_id.company_id', store=True, index=True)
    bank_id = fields.Many2one(
        'res.bank', string="Banque", compute='_compute_bank_id',
        store=True, readonly=False)

    numero_debut = fields.Char(
        string="Premier numero", required=True, tracking=True,
        help="Zeros de tete conserves : 0000123 genere 0000123, 0000124, etc.")
    nombre = fields.Integer(
        string="Nombre de cheques", required=True, default=25, tracking=True)
    numero_fin = fields.Char(
        string="Dernier numero", compute='_compute_numero_fin', store=True)

    type_cheque = fields.Selection([
        ('barre', "Barre"),
        ('porteur', "Au porteur"),
    ], string="Type de cheque", required=True, default='barre', tracking=True,
        help="Barre : encaissable seulement sur le compte du beneficiaire.\n"
             "Au porteur : payable a celui qui le presente ; la decharge du "
             "beneficiaire est exigee a la remise.")

    # Portage (mandat de paiement) : les cheques de ce carnet paient pour le
    # compte d'un tiers. La contrepartie du paiement est alors imposee : c'est
    # elle, et non le carnet, qui fait foi en comptabilite.
    pour_compte_de_id = fields.Many2one(
        'res.partner', string="Pour le compte de", tracking=True,
        help="Mandant : les cheques de ce carnet sont tires pour le compte de "
             "ce tiers (ex. SOPAI). Laisser vide pour les cheques propres de "
             "la societe.")
    compte_mandat_id = fields.Many2one(
        'account.account', string="Compte de mandat", tracking=True,
        check_company=True,
        domain="[('reconcile', '=', True),"
               " ('account_type', 'not in', ('asset_cash', 'liability_credit_card', 'off_balance'))]",
        help="Contrepartie imposee a tout paiement tire sur ce carnet "
             "(ex. 473110 Mandant - fonds detenus).")

    date_reception = fields.Date(
        string="Recu le", default=fields.Date.context_today)
    active = fields.Boolean(string="Actif", default=True)
    state = fields.Selection([
        ('brouillon', "Brouillon"),
        ('genere', "Genere"),
    ], string="Etat", default='brouillon', required=True, readonly=True,
        tracking=True, copy=False,
        help="Brouillon : la plage se modifie.\n"
             "Genere : les cheques sont crees et la plage est figee. Pour "
             "allonger le carnet, remettez-le en brouillon, changez le "
             "nombre de cheques et regenerez.")

    cheque_ids = fields.One2many(
        'cheque.bancaire', 'carnet_id', string="Cheques")
    # Stockes : le filtre « Epuises » de la vue de recherche porte dessus,
    # et un compte non stocke n'est pas filtrable.
    nb_cheques = fields.Integer(
        string="Cheques generes", compute='_compute_compteurs', store=True)
    nb_disponibles = fields.Integer(
        string="Disponibles", compute='_compute_compteurs', store=True)

    _name_uniq = models.Constraint(
        'unique (name, company_id)',
        "Cette reference de carnet existe deja.",
    )

    # ------------------------------------------------------------------ calculs
    @api.depends('journal_id')
    def _compute_bank_id(self):
        for carnet in self:
            carnet.bank_id = carnet.journal_id.bank_id

    @api.depends('numero_debut', 'nombre')
    def _compute_numero_fin(self):
        for carnet in self:
            # Le calcul tourne pendant la saisie : un numero encore incomplet
            # ne doit pas faire tomber le formulaire sur un ValueError.
            lisible = (carnet.numero_debut or '').isdecimal() \
                and carnet.nombre > 0
            carnet.numero_fin = \
                carnet._numero(carnet.nombre - 1) if lisible else False

    @api.depends('cheque_ids', 'cheque_ids.state')
    def _compute_compteurs(self):
        for carnet in self:
            carnet.nb_cheques = len(carnet.cheque_ids)
            carnet.nb_disponibles = len(
                carnet.cheque_ids.filtered(lambda c: c.state == 'disponible'))

    # ------------------------------------------------------------------ controles
    @api.constrains('numero_debut', 'nombre')
    def _check_plage(self):
        for carnet in self:
            if not (carnet.numero_debut or '').isdecimal():
                raise ValidationError(_(
                    "Le premier numero doit etre compose de chiffres "
                    "uniquement : « %s ».", carnet.numero_debut))
            if carnet.nombre <= 0:
                raise ValidationError(_(
                    "Le nombre de cheques du carnet doit etre positif."))

    @api.constrains('pour_compte_de_id', 'compte_mandat_id')
    def _check_portage(self):
        # Un carnet de portage sans compte de mandat laisserait la
        # contrepartie au choix de chacun : c'est justement ce qu'il faut
        # eviter. L'inverse, un compte de mandat sans mandant, ne dirait pas
        # pour qui les cheques sont tires.
        for carnet in self:
            if bool(carnet.pour_compte_de_id) != bool(carnet.compte_mandat_id):
                raise ValidationError(_(
                    "Le carnet « %s » : un carnet de portage porte a la fois "
                    "le mandant (« Pour le compte de ») et son compte de "
                    "mandat.", carnet.name))

    @api.constrains('numero_debut', 'nombre', 'journal_id')
    def _check_chevauchement(self):
        """Deux carnets d'un meme journal ne peuvent pas se recouvrir.

        Le standard impose deja l'unicite du numero de cheque par journal
        (contrainte de `account_check_printing`) : laisser deux carnets se
        recouvrir produirait une erreur au moment du paiement, bien plus
        difficile a comprendre qu'ici.
        """
        for carnet in self:
            if not (carnet.numero_debut or '').isdecimal():
                continue  # signale par _check_plage, message plus clair
            debut, fin = carnet._bornes()
            autres = self.search([
                ('id', '!=', carnet.id),
                ('journal_id', '=', carnet.journal_id.id),
            ])
            for autre in autres:
                if not (autre.numero_debut or '').isdecimal():
                    continue
                a_debut, a_fin = autre._bornes()
                if debut <= a_fin and a_debut <= fin:
                    raise ValidationError(_(
                        "La plage %(debut)s - %(fin)s recoupe le carnet "
                        "« %(autre)s » (%(a_debut)s - %(a_fin)s) sur le meme "
                        "journal.",
                        debut=carnet.numero_debut, fin=carnet.numero_fin,
                        autre=autre.name, a_debut=autre.numero_debut,
                        a_fin=autre.numero_fin))

    @api.constrains('numero_debut', 'nombre', 'journal_id')
    def _check_cheques_utilises(self):
        """Une nouvelle plage garde tous les cheques deja utilises.

        La regeneration ne retire que des cheques encore disponibles : un
        cheque affecte, emis, encaisse, rejete ou annule a une histoire
        (paiement, releve) qu'on ne supprime pas pour reduire un carnet.
        """
        for carnet in self:
            if not (carnet.numero_debut or '').isdecimal():
                continue  # signale par _check_plage
            utilises = carnet.cheque_ids.filtered(
                lambda c: c.state != 'disponible')
            hors_plage = utilises.filtered(
                lambda c: not carnet._dans_plage(c.numero))
            if hors_plage:
                raise ValidationError(_(
                    "La plage %(debut)s - %(fin)s exclurait des cheques deja "
                    "utilises du carnet « %(carnet)s » : %(numeros)s.",
                    debut=carnet.numero_debut, fin=carnet.numero_fin,
                    carnet=carnet.name,
                    numeros=", ".join(hors_plage[:10].mapped('numero'))))
            if utilises.filtered(lambda c: c.journal_id != carnet.journal_id):
                raise ValidationError(_(
                    "Le carnet « %s » a des cheques deja utilises sur son "
                    "journal actuel : son journal ne peut plus changer.",
                    carnet.name))

    # ------------------------------------------------------------------ helpers
    def _bornes(self):
        self.ensure_one()
        debut = int(self.numero_debut)
        return debut, debut + max(self.nombre, 1) - 1

    def _dans_plage(self, numero):
        """Le numero tombe-t-il dans la plage ? Compare en entier : les zeros
        de tete ne comptent pas (0000123 et 123 sont le meme cheque)."""
        self.ensure_one()
        if not (numero or '').isdecimal():
            return False
        debut, fin = self._bornes()
        return debut <= int(numero) <= fin

    def _plage_modifiee(self, vals):
        """`vals` change-t-il vraiment la plage de ce carnet ?"""
        self.ensure_one()
        return any(
            champ in vals and vals[champ] != (
                self.journal_id.id if champ == 'journal_id' else self[champ])
            for champ in CHAMPS_PLAGE)

    def _reference_suivie(self, ancien_debut, ancien_fin):
        """Reference recalee sur la nouvelle plage, si elle se terminait par
        l'ancienne : « ATLANTIQUE 5555026-5555075 » allonge de 25 cheques
        devient « ATLANTIQUE 5555026-5555100 ». Une reference libre, qui ne
        finit pas par la plage, n'est pas touchee."""
        self.ensure_one()
        nom = self.name or ''
        if not (ancien_fin and self.numero_fin):
            return nom
        for ancien, nouveau in (
            ("%s-%s" % (ancien_debut, ancien_fin),
             "%s-%s" % (self.numero_debut, self.numero_fin)),
            ("-%s" % ancien_fin, "-%s" % self.numero_fin),
        ):
            if nom.endswith(ancien):
                return nom[:-len(ancien)] + nouveau
        return nom

    # ------------------------------------------------------------------ crud
    def write(self, vals):
        modifies = self.filtered(lambda c: c._plage_modifiee(vals))
        figes = modifies.filtered(lambda c: c.state == 'genere')
        if figes and vals.get('state') != 'brouillon':
            raise UserError(_(
                "Le carnet « %s » est genere : remettez-le en brouillon pour "
                "changer son journal, son premier numero ou son nombre de "
                "cheques, puis regenerez.", figes[0].name))
        anciennes = {c.id: (c.numero_debut, c.numero_fin) for c in modifies}
        res = super().write(vals)
        if 'name' not in vals:
            for carnet in modifies:
                nom = carnet._reference_suivie(*anciennes[carnet.id])
                if nom != carnet.name:
                    carnet.name = nom
        return res

    def _numero(self, rang):
        """Numero du cheque de rang `rang` (0 = premier), zeros de tete inclus."""
        self.ensure_one()
        return str(int(self.numero_debut) + rang).zfill(len(self.numero_debut))

    # ------------------------------------------------------------------ actions
    def action_generer_cheques(self):
        """Aligne les cheques sur la plage du carnet, puis le passe « Genere ».

        Rejouable sans doublon. Apres un retour en brouillon :
        * allongement : seuls les cheques manquants sont crees ;
        * reduction ou decalage : les cheques encore disponibles sortis de la
          plage sont retires (les cheques utilises, eux, sont proteges par
          _check_cheques_utilises) ;
        * changement de journal : les cheques disponibles suivent.
        """
        cheques = self.env['cheque.bancaire']
        for carnet in self:
            # Un cheque a pu etre consomme pendant le brouillon.
            carnet._check_cheques_utilises()
            disponibles = carnet.cheque_ids.filtered(
                lambda c: c.state == 'disponible')
            retires = disponibles.filtered(
                lambda c: not carnet._dans_plage(c.numero))
            a_recaler = (disponibles - retires).filtered(
                lambda c: c.journal_id != carnet.journal_id)
            existants = {
                int(n) for n in (carnet.cheque_ids - retires).mapped('numero')
                if (n or '').isdecimal()}
            debut = int(carnet.numero_debut)
            a_creer = [
                {
                    'numero': carnet._numero(rang),
                    'carnet_id': carnet.id,
                    'sens': 'emis',
                }
                for rang in range(carnet.nombre)
                if debut + rang not in existants
            ]

            if retires:
                numeros = sorted(retires.mapped('numero'))
                retires.unlink()
                carnet.message_post(body=_(
                    "%(nb)s cheque(s) disponible(s) retire(s), hors de la "
                    "plage : %(numeros)s.",
                    nb=len(numeros), numeros=", ".join(numeros[:20])))
            if a_recaler:
                a_recaler.write({
                    'journal_id': carnet.journal_id.id,
                    'bank_id': carnet.bank_id.id,
                })
            if a_creer:
                cheques |= self.env['cheque.bancaire'].create(a_creer)
                carnet.message_post(body=_(
                    "%(nb)s cheque(s) genere(s) : %(premier)s a %(dernier)s.",
                    nb=len(a_creer), premier=a_creer[0]['numero'],
                    dernier=a_creer[-1]['numero']))
            carnet.state = 'genere'
        return cheques

    def action_remettre_brouillon(self):
        """Rouvre la plage. Aucun cheque n'est touche : ceux deja generes
        restent utilisables, la regeneration fera le reste."""
        self.write({'state': 'brouillon'})

    def prochain_disponible(self):
        """Prochain cheque DISPONIBLE du carnet (plus petit numero), ou vide.
        Sert au deboursement Vital : on consomme les cheques dans l'ordre.
        Un cheque sorti de la plage d'un carnet en brouillon (pas encore
        regenere) n'est pas propose."""
        self.ensure_one()
        dispo = self.cheque_ids.filtered(
            lambda c: c.state == 'disponible' and self._dans_plage(c.numero))
        return dispo.sorted(lambda c: int(c.numero))[:1]

    def action_voir_cheques(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Cheques de %s", self.name),
            'res_model': 'cheque.bancaire',
            'view_mode': 'list,form',
            'domain': [('carnet_id', '=', self.id)],
            'context': {'default_carnet_id': self.id, 'default_sens': 'emis'},
        }

    def unlink(self):
        engages = self.cheque_ids.filtered(lambda c: c.state != 'disponible')
        if engages:
            raise UserError(_(
                "Le carnet « %(carnet)s » contient des cheques deja utilises "
                "(%(numeros)s). Archivez-le plutot que de le supprimer.",
                carnet=engages[0].carnet_id.name,
                numeros=", ".join(engages[:5].mapped('numero'))))
        return super().unlink()
