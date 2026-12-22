# -*- coding: utf-8 -*-
#############################################################################
#    A part of Open HRMS Project <https://www.openhrms.com>
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2025-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Techno Solutions(<https://www.cybrosys.com>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################
import logging
import time
from datetime import datetime
from dateutil.relativedelta import relativedelta
from odoo import exceptions
from odoo.exceptions import UserError, ValidationError
from odoo import api, fields, models, _

_logger = logging.getLogger(__name__)

# Nombre de mensualités au-delà duquel la Direction Générale doit approuver.
DG_APPROVAL_THRESHOLD = 6
# Jour du mois après lequel une demande n'est plus recevable.
REQUEST_WINDOW_LAST_DAY = 10
# Part du salaire mensuel qu'une avance ne peut dépasser : le tiers.
# Écrit en fraction et non en pourcentage, pour que 600 000 donne exactement
# 200 000 et non 199 980 — sur un plafond, l'arrondi se remarque.
QUOTITE_MAXIMALE = 1.0 / 3.0


class SalaryAdvance(models.Model):
    """Class for the model salary_advance. Contains methods and fields of the
       model."""
    _name = "salary.advance"
    _description = "Salary Advance"
    _inherit = ['mail.thread', 'mail.activity.mixin']

    name = fields.Char(string='Référence', readonly=True,
                       default=lambda self: 'Adv/',
                       help='Nom de la demande d\'avance de salaire.')
    employee_id = fields.Many2one('hr.employee', string='Employé',
                                  required=True, help="Nom de l'employé")
    date = fields.Date(string='Date', required=True,
                       default=lambda self: fields.Date.today(),
                       help="Date de soumission de la demande d'avance.")
    reason = fields.Text(string='Motif', help="Motif de la demande d'avance de salaire.")
    currency_id = fields.Many2one('res.currency', string='Devise',
                                  required=True,
                                  help='Devise de la société.',
                                  default=lambda self: self.env.user.
                                  company_id.currency_id)
    company_id = fields.Many2one('res.company', string='Société',
                                 required=True,
                                 help='Société de l\'employé.',
                                 default=lambda self: self.env.user.company_id)
    advance = fields.Float(string='Montant de l\'avance', required=True,
                           help='Montant demandé.')
    payment_method_id = fields.Many2one('account.journal',
                                        string='Moyen de Paiement',
                                        help='Moyen de paiement de l\'avance.')
    exceed_condition = fields.Boolean(string='Dépasser le Maximum',
                                      help="Cocher pour accorder une avance supérieure au tiers du "
                                           "salaire brut mensuel. Le dépassement reste "
                                           "tracé sur la demande.")
    department_id = fields.Many2one('hr.department', string='Département',
                                    related='employee_id.department_id',
                                    help='Département de l\'employé.')
    state = fields.Selection([('draft', 'Brouillon'),
                              ('submit', 'Soumis'),
                              ('waiting_dg', 'En attente Direction Générale'),
                              ('waiting_approval', 'En attente de validation'),
                              ('approve', 'Approuvé'),
                              ('cancel', 'Annulé'),
                              ('reject', 'Rejeté')], string='Statut',
                             # track_visibility a disparu avec Odoo 12 :
                             # le suivi s'écrit tracking=True depuis.
                             # Laissé tel quel, le paramètre était ignoré
                             # et le changement de statut ne laissait
                             # aucune trace au chatter.
                             default='draft', tracking=True,
                             help='Statut de la demande d\'avance.')
    debit_id = fields.Many2one('account.account', string='Compte de Débit',
                               help='Compte débité pour l\'avance.')
    credit_id = fields.Many2one('account.account', string='Compte de Crédit',
                                help='Compte crédité pour l\'avance.')
    journal_id = fields.Many2one('account.journal', string='Journal Comptable',
                                 help='Journal comptable utilisé pour l\'avance.')
    nb_mensualites = fields.Integer(
        string="Nombre de mensualités", required=True, default=DG_APPROVAL_THRESHOLD,
        help="Nombre de mois sur lesquels l'avance est remboursée. Au-delà de "
             "%s mensualités, l'approbation de la Direction Générale est "
             "requise." % DG_APPROVAL_THRESHOLD)
    date_premiere_echeance = fields.Date(
        string="Première échéance", compute='_compute_date_premiere_echeance',
        store=True, readonly=False,
        help="Mois de la première retenue. Par défaut, le mois suivant la "
             "demande.")
    line_ids = fields.One2many(
        'salary.advance.line', 'advance_id', string="Échéancier",
        copy=True,
        help="Détail des retenues mensuelles. Généré à partir du montant et "
             "du nombre de mensualités, puis modifiable à la main.")
    montant_planifie = fields.Monetary(
        string="Total planifié", compute='_compute_montant_planifie',
        help="Somme des échéances. Doit être égale au montant de l'avance.")
    ecart_echeancier = fields.Monetary(
        string="Reste à répartir", compute='_compute_ecart_echeancier',
        help="Différence entre le montant de l'avance et le total de "
             "l'échéancier. Doit être nul pour soumettre.")

    @api.depends('advance', 'line_ids.amount')
    def _compute_ecart_echeancier(self):
        for record in self:
            record.ecart_echeancier = (record.advance or 0.0) - sum(
                record.line_ids.mapped('amount'))

    # ------------------------------------------------------------------
    # Le plafond : un tiers du BRUT, et non du salaire de base
    # ------------------------------------------------------------------
    # Le module ne calculait aucun tiers : il acceptait toute avance
    # inférieure au salaire de base, soit trois fois ce que la règle autorise.
    # Le plafond est désormais explicite, affiché avant la demande, et assis
    # sur le brut — primes et avantages compris — et non sur la seule base.
    salaire_brut = fields.Monetary(
        string="Salaire brut mensuel", compute='_compute_salaire_brut',
        store=True, readonly=False, compute_sudo=True,
        help="Brut d'un mois ordinaire : salaire de base, primes fixes, "
             "avantages en nature. Repris de la fiche employé, modifiable "
             "si la situation du salarié a changé.")
    plafond_avance = fields.Monetary(
        string="Plafond de l'avance", compute='_compute_plafond_avance',
        help="Un tiers du salaire brut mensuel. Le dépasser demande de "
             "cocher explicitement l'autorisation.")

    @api.depends('employee_id')
    def _compute_salaire_brut(self):
        """Interroge le moteur de paie plutôt que de redéfinir le brut."""
        for record in self:
            employee = record.employee_id
            record.salaire_brut = employee._bj_brut_mensuel() if employee else 0.0

    @api.depends('salaire_brut')
    def _compute_plafond_avance(self):
        for record in self:
            record.plafond_avance = (record.salaire_brut or 0.0) * QUOTITE_MAXIMALE

    def _check_plafond(self):
        """Refuse une avance qui dépasse le tiers du brut."""
        for record in self:
            if record.exceed_condition:
                continue
            plafond = record.plafond_avance or 0.0
            if plafond <= 0:
                # Brut inconnu — salarié sans contrat, par exemple. On ne
                # bloque pas sur une valeur absente : le contrôle du contrat
                # se fait ailleurs, et un plafond nul refuserait tout.
                continue
            currency = record.currency_id or record.company_id.currency_id
            if currency and currency.compare_amounts(
                    record.advance, plafond) > 0:
                raise UserError(
                    _("Le montant demandé (%(avance)s) dépasse le tiers du "
                      "salaire brut mensuel.\n\nBrut de référence : "
                      "%(brut)s — plafond : %(plafond)s.\n\nPour accorder "
                      "malgré tout, cochez « Dépasser le maximum ».",
                      avance=record.advance,
                      brut=record.salaire_brut,
                      plafond=plafond))

    dg_required = fields.Boolean(
        string="Approbation DG requise", compute='_compute_dg_required',
        store=True,
        help="Vrai lorsque l'échéancier dépasse %s mensualités."
             % DG_APPROVAL_THRESHOLD)

    # Odoo 19 : le contrat est une version de la fiche employé (hr.version).
    employee_contract_id = fields.Many2one('hr.version', string='Contract',
                                           compute="_compute_employee_contract_id",
                                           store=True, readonly=False,
                                           help='Running contract of the '
                                                'employee.')

    @api.depends('employee_id')
    def _compute_employee_contract_id(self):
        """Le contrat en cours du salarié ; à défaut, son contrat le plus récent.

        Odoo 19 : la version en cours, si elle est sous contrat (date de début
        de contrat) ; à défaut, la plus récente version sous contrat.
        """
        Version = self.env['hr.version'].sudo()
        for record in self:
            employee = record.employee_id.sudo()
            if not employee:
                record.employee_contract_id = False
                continue
            courante = employee.version_id
            contract = courante if courante.contract_date_start else Version.search([
                ('employee_id', '=', employee.id),
                ('contract_date_start', '!=', False),
            ], order='contract_date_start desc, date_version desc', limit=1)
            record.employee_contract_id = contract

    @api.depends('date')
    def _compute_date_premiere_echeance(self):
        """Par défaut, le remboursement démarre le mois suivant la demande."""
        for record in self:
            if record.date:
                record.date_premiere_echeance = (
                    record.date + relativedelta(months=1, day=1))
            else:
                record.date_premiere_echeance = False

    @api.depends('line_ids.amount')
    def _compute_montant_planifie(self):
        for record in self:
            record.montant_planifie = sum(record.line_ids.mapped('amount'))

    @api.depends('nb_mensualites')
    def _compute_dg_required(self):
        for record in self:
            record.dg_required = record.nb_mensualites > DG_APPROVAL_THRESHOLD

    def _build_schedule_commands(self):
        """Construit les commandes One2many de l'échéancier : mensualités
           égales, le reliquat d'arrondi étant porté par la dernière."""
        self.ensure_one()
        if (not self.advance or self.nb_mensualites <= 0
                or not self.date_premiere_echeance):
            return [(5, 0, 0)]
        currency = self.currency_id or self.company_id.currency_id
        mensualite = self.advance / self.nb_mensualites
        if currency:
            mensualite = currency.round(mensualite)
        commands = [(5, 0, 0)]
        cumul = 0.0
        for index in range(self.nb_mensualites):
            if index == self.nb_mensualites - 1:
                montant = self.advance - cumul
            else:
                montant = mensualite
            cumul += montant
            commands.append((0, 0, {
                'date': self.date_premiere_echeance + relativedelta(
                    months=index),
                'amount': montant,
            }))
        return commands

    echeancier_personnalise = fields.Boolean(
        string="Échéancier saisi à la main", default=False, copy=False,
        help="Vrai dès qu'une échéance a été modifiée manuellement. Le "
             "découpage automatique cesse alors de l'écraser. Le bouton "
             "« Régénérer » rend la main au calcul.")

    @api.onchange('line_ids')
    def _onchange_line_ids(self):
        """L'échéancier touché à la main devient celui qui fait foi.

        Une avance de 500 000 peut se rembourser en 300 000 puis 200 000 :
        le découpage en parts égales n'est qu'une proposition. Le nombre de
        mensualités suit le nombre de lignes, faute de quoi le contrôle de
        cohérence refuserait un échéancier pourtant juste.
        """
        for record in self:
            if record.state not in ('draft', 'submit'):
                continue
            if not record.line_ids:
                continue
            record.nb_mensualites = len(record.line_ids)
            # Le drapeau se déduit d'une comparaison plutôt que de se
            # confier à un événement : on regarde si l'échéancier ressemble
            # encore à ce que le découpage égal produirait. Un état qu'on
            # recalcule ne peut pas se désynchroniser de ce qu'il décrit.
            record.echeancier_personnalise = not record._echeancier_est_egal()
            record._reporter_le_reste()

    def _reporter_le_reste(self):
        """La dernière échéance absorbe ce qui reste à solder.

        Modifier une échéance sans toucher aux autres laissait un total qui
        ne tombait plus juste — 100 000 puis deux fois 66 667 pour une avance
        de 200 000 — et l'écart ne se découvrait qu'à la soumission.

        La dernière ligne fait donc le compte. C'est ce qui rend la saisie
        praticable : on fixe les échéances qu'on veut, de haut en bas, et
        celle du bas suit. Elle n'est jamais forcée à zéro ou en négatif :
        dans ce cas on la laisse telle quelle et le contrôle de cohérence
        dira ce qui cloche, plutôt que d'écrire un montant impossible.
        """
        self.ensure_one()
        if not self.line_ids or not self.advance:
            return
        currency = self.currency_id or self.company_id.currency_id
        lignes = self.line_ids.sorted(
            lambda l: (l.date or fields.Date.today(), l.id or 0))
        derniere = lignes[-1]
        somme_avant = sum(lignes[:-1].mapped('amount'))
        reste = self.advance - somme_avant
        if reste <= 0:
            return
        if currency:
            reste = currency.round(reste)
            if currency.compare_amounts(derniere.amount, reste) == 0:
                return
        elif abs(derniere.amount - reste) < 0.01:
            return
        derniere.amount = reste

    def _echeancier_est_egal(self):
        """L'échéancier correspond-il encore au découpage en parts égales ?"""
        self.ensure_one()
        if not self.line_ids or not self.advance:
            return True
        currency = self.currency_id or self.company_id.currency_id
        attendu = self.advance / len(self.line_ids)
        if currency:
            attendu = currency.round(attendu)
        # La dernière échéance porte le reliquat d'arrondi : on la compare
        # au reste plutôt qu'à la part.
        lignes = self.line_ids.sorted(lambda l: (l.date or fields.Date.today(),
                                                 l.id))
        cumul = 0.0
        for index, ligne in enumerate(lignes):
            cible = (self.advance - cumul) if index == len(lignes) - 1                 else attendu
            cumul += cible
            if currency:
                if currency.compare_amounts(ligne.amount, cible) != 0:
                    return False
            elif abs(ligne.amount - cible) > 0.01:
                return False
        return True

    @api.onchange('advance', 'nb_mensualites', 'date_premiere_echeance')
    def _onchange_schedule(self):
        """Propose un échéancier égal, sans jamais écraser une saisie.

        Le découpage automatique ne repasse pas sur un échéancier saisi à la
        main : quelqu'un qui a réparti 300 000 puis 200 000 ne doit pas
        perdre son travail parce qu'il revient corriger une date.
        """
        for record in self:
            if record.state not in ('draft', 'submit'):
                continue
            if record.echeancier_personnalise and record.line_ids:
                continue
            record.line_ids = record._build_schedule_commands()

    def action_generate_schedule(self):
        """Bouton : reprendre le découpage en parts égales.

        C'est le seul geste qui efface une saisie manuelle, et il est
        explicite. Le drapeau retombe : le calcul reprend la main jusqu'à la
        prochaine retouche.
        """
        for record in self:
            if record.state not in ('draft', 'submit'):
                raise UserError(
                    _("L'échéancier ne peut plus être régénéré une fois la "
                      "demande validée."))
            record.line_ids = record._build_schedule_commands()
            record.echeancier_personnalise = False
        return True

    @api.constrains('nb_mensualites')
    def _check_nb_mensualites(self):
        for record in self:
            if record.nb_mensualites <= 0:
                raise ValidationError(
                    _("Le nombre de mensualités doit être d'au moins 1."))

    def _check_request_window(self):
        """Une demande n'est recevable que du 1er au %s du mois.

        Le contrôle porte sur DEUX dates, et il le faut. La date saisie
        d'abord : elle ne peut pas désigner un jour hors fenêtre. Le jour
        où l'on soumet ensuite : sans lui, il suffisait de taper le 5 et de
        soumettre le 25 pour passer outre, la date étant libre à la saisie.
        """
        aujourdhui = fields.Date.context_today(self)
        for record in self:
            if record.date and record.date.day > REQUEST_WINDOW_LAST_DAY:
                raise UserError(
                    _("Les demandes d'avance ne sont recevables que du 1er au "
                      "%(last_day)s du mois. La date de cette demande est le "
                      "%(date)s.",
                      last_day=REQUEST_WINDOW_LAST_DAY,
                      date=record.date.strftime('%d/%m/%Y')))
            if aujourdhui.day > REQUEST_WINDOW_LAST_DAY:
                raise UserError(
                    _("Nous sommes le %(jour)s : les demandes d'avance ne se "
                      "soumettent que du 1er au %(last_day)s du mois. "
                      "Reprenez cette demande au début du mois prochain.",
                      jour=aujourdhui.strftime('%d/%m/%Y'),
                      last_day=REQUEST_WINDOW_LAST_DAY))

    def _check_schedule(self):
        """L'échéancier doit exister et solder exactement l'avance."""
        for record in self:
            if not record.line_ids:
                raise UserError(
                    _("Vous devez définir l'échéancier de remboursement avant "
                      "de soumettre la demande."))
            currency = record.currency_id or record.company_id.currency_id
            ecart = record.montant_planifie - record.advance
            if currency and currency.compare_amounts(
                    record.montant_planifie, record.advance) != 0:
                raise UserError(
                    _("Le total de l'échéancier (%(planifie)s) ne correspond "
                      "pas au montant de l'avance (%(avance)s) : écart de "
                      "%(ecart)s.",
                      planifie=record.montant_planifie,
                      avance=record.advance,
                      ecart=ecart))
            # Le nombre de mensualités SUIT l'échéancier, il ne le commande
            # pas : ajouter ou retirer une échéance à la main est légitime, et
            # refuser un échéancier qui solde l'avance au prétexte d'un compte
            # divergent n'aidait personne. On aligne, on ne bloque pas.
            if len(record.line_ids) != record.nb_mensualites:
                record.nb_mensualites = len(record.line_ids)

    @api.onchange('company_id')
    def _onchange_company_id(self):
        """This method will trigger when there is a change in company_id."""
        company = self.company_id
        domain = [('company_id.id', '=', company.id)]
        result = {
            'domain': {
                'journal_id': domain,
            },
        }
        return result

    def action_submit_to_manager(self):
        """Method of a button. Changing the state of the salary advance."""
        self._check_request_window()
        self._check_plafond()
        self._check_schedule()
        self.state = 'submit'

    def action_cancel(self):
        """Method of a button. Changing the state of the salary advance."""
        self.state = 'cancel'

    def action_reject(self):
        """Method of a button. Changing the state of the salary advance."""
        self.state = 'reject'

    def action_approve_dg(self):
        """Approbation de la Direction Générale, requise lorsque
           l'échéancier dépasse le seuil de mensualités."""
        for record in self:
            if record.state != 'waiting_dg':
                raise UserError(
                    _("Seule une demande en attente de la Direction Générale "
                      "peut être approuvée à cette étape."))
            record._check_schedule()
            record.state = 'waiting_approval'
        return True

    # ------------------------------------------------------------------
    # Report de l'avance sur les bulletins en brouillon
    # ------------------------------------------------------------------
    # `avance_salaire` est un champ calculé stocké, mais ses dépendances ne
    # peuvent pas désigner les avances : le calcul les CHERCHE, il ne les
    # suit pas. Approuver une avance ne touchait donc aucun bulletin déjà
    # créé — il restait à zéro et rien ne le signalait, si bien que le mois
    # se payait sans la retenue. On redemande le calcul explicitement.
    #
    # Deux garde-fous. Seuls les bulletins EN BROUILLON sont touchés : un
    # bulletin validé ou payé est un engagement, il ne se réécrit pas dans
    # le dos de la paie. Et un report qui échoue ne fait jamais échouer
    # l'avance : une demande accordée doit le rester, quitte à recalculer
    # le lot à la main.
    _BJ_CHAMPS_REPORTES = ('state', 'advance', 'employee_id', 'date',
                           'line_ids')

    def _bj_employes_concernes(self):
        """Salariés dont un bulletin peut dépendre de ces avances.

        Seules les avances APPROUVÉES entrent dans un bulletin : c'est le
        seul état que le calcul regarde. Déclencher le report pour une
        demande en brouillon, refusée ou annulée n'apporterait rien et
        écraserait une avance saisie à la main sur un bulletin en cours —
        c'est ainsi que se reprend un mois antérieur à la mise en service.
        """
        return self.filtered(lambda a: a.state == 'approve').employee_id

    def _bj_bulletins_a_rafraichir(self, employees):
        """Bulletins dont l'avance doit être recalculée."""
        Payslip = self.env['hr.payslip'].sudo()
        if not employees:
            return Payslip
        # Odoo 19 : plus d'état « verify » ; un bulletin calculé mais pas
        # validé reste en brouillon.
        domaine = [('employee_id', 'in', employees.ids),
                   ('state', '=', 'draft')]
        # Un bulletin repris de l'ancien logiciel porte ses montants dans
        # ses lignes, jamais dans ses champs : le recalculer les viderait.
        if 'bj_historique' in Payslip._fields:
            domaine.append(('bj_historique', '=', False))
        return Payslip.search(domaine)

    def _bj_reporter_sur_bulletins(self, employees):
        """Redemande le calcul, sans jamais bloquer l'appelant."""
        try:
            slips = self._bj_bulletins_a_rafraichir(employees)
            if slips:
                self.env.add_to_compute(slips._fields['avance_salaire'],
                                        slips)
        except Exception as erreur:        # noqa: BLE001 - voir ci-dessus
            _logger.warning(
                "Avance sur salaire : report impossible sur les bulletins en "
                "brouillon de %s (%s). Les avances sont enregistrées ; "
                "recalculez le lot pour qu'elles y entrent.",
                employees.ids if employees else [], erreur)

    @api.model_create_multi
    def create(self, vals_list):
        """Override create to generate sequence for salary advance."""
        for vals in vals_list:
            if not vals.get('name'):
                vals['name'] = self.env['ir.sequence'].next_by_code('salary.advance.seq') or '/'
        records = super(SalaryAdvance, self).create(vals_list)
        records._bj_reporter_sur_bulletins(records._bj_employes_concernes())
        return records

    def write(self, vals):
        # Relevé avant ET après : une avance qui SORT de l'état approuvé
        # doit retirer sa retenue autant qu'une avance qui y entre doit
        # l'ajouter. Et si l'employé change, l'ancien bulletin la perd
        # pendant que le nouveau la prend.
        concernes = self._bj_employes_concernes()
        res = super().write(vals)
        if set(vals) & set(self._BJ_CHAMPS_REPORTES):
            self._bj_reporter_sur_bulletins(
                concernes | self._bj_employes_concernes())
        return res

    def unlink(self):
        # Relevés AVANT la suppression : après, l'avance n'existe plus et
        # plus rien ne dit quels bulletins recalculer.
        concernes = self._bj_employes_concernes()
        res = super().unlink()
        self.browse()._bj_reporter_sur_bulletins(concernes)
        return res

    def approve_request(self):
        """This Approves the employee salary advance request."""
        self._check_request_window()
        self._check_schedule()
        if not self.employee_id.address_id.id:
            raise UserError("Veuillez renseigner l'adresse personnelle de l'employé dans ses informations privées.")
        salary_advance_search = self.search(
            [('employee_id', '=', self.employee_id.id), ('id', '!=', self.id),
             ('state', '=', 'approve')])
        current_month = datetime.strptime(str(self.date),
                                          '%Y-%m-%d').date().month
        for each_advance in salary_advance_search:
            existing_month = datetime.strptime(str(each_advance.date),
                                               '%Y-%m-%d').date().month
            if current_month == existing_month:
                raise UserError("Une avance de salaire ne peut être demandée qu'une seule fois par mois.")
        if not self.employee_contract_id:
            raise UserError("Veuillez définir un contrat pour cet employé.")
        self._check_plafond()

        if not self.advance:
            raise UserError("Vous devez renseigner le montant de l'avance.")
        payslip_ids = self.env['hr.payslip'].search(
            [('employee_id', '=', self.employee_id.id),
             ('state', '=', 'validated'), ('date_from', '<=', self.date),     # Odoo 19 : « done » devient « validated »
             ('date_to', '>=', self.date)])
        if payslip_ids:
            raise UserError("Le salaire de ce mois a déjà été calculé.")
        for slip in self.env['hr.payslip'].search(
                [('employee_id', '=', self.employee_id.id)]):
            slip_moth = datetime.strptime(str(slip.date_from),
                                          '%Y-%m-%d').date().month
            if current_month == slip_moth + 1:
                slip_day = datetime.strptime(str(slip.date_from),
                                             '%Y-%m-%d').date().day
                current_day = datetime.strptime(str(self.date),
                                                '%Y-%m-%d').date().day
                # Le délai est porté par la structure de paie : celle que le
                # type de structure du contrat désigne par défaut.
                struct = self.employee_contract_id.structure_type_id.default_struct_id
                advance_date = struct.advance_date if struct else 0
                if (current_day - slip_day < advance_date):
                    raise exceptions.UserError(
                        _('La demande peut être faite après "%s" jours à compter du salaire du mois précédent.') % advance_date)
        # Au-delà du seuil de mensualités, la Direction Générale arbitre
        # l'engagement avant que la comptabilité ne passe l'écriture.
        self.state = 'waiting_dg' if self.dg_required else 'waiting_approval'

    def approve_request_acc_dept(self):
        """This Approves the employee salary advance request from accounting
         department."""
        salary_advance_search = self.search(
            [('employee_id', '=', self.employee_id.id), ('id', '!=', self.id),
             ('state', '=', 'approve')])
        current_month = datetime.strptime(str(self.date),
                                          '%Y-%m-%d').date().month
        for each_advance in salary_advance_search:
            existing_month = datetime.strptime(str(each_advance.date),
                                               '%Y-%m-%d').date().month
            if current_month == existing_month:
                raise UserError("Une avance de salaire ne peut être demandée qu'une seule fois par mois.")
        if not self.debit_id or not self.credit_id or not self.journal_id:
            raise UserError("Vous devez renseigner les comptes Débit / Crédit et le journal pour approuver.")
        if not self.advance:
            raise UserError("Vous devez renseigner le montant de l'avance.")
        line_ids = []
        debit_sum = 0.0
        credit_sum = 0.0
        for request in self:
            move = {
                'narration': 'Avance sur salaire de ' + request.employee_id.name,
                'ref': request.name,
                'journal_id': request.journal_id.id,
                'date': time.strftime('%Y-%m-%d'),
            }
            if request.debit_id.id:
                debit_line = (0, 0, {
                    'name': request.employee_id.name,
                    'account_id': request.debit_id.id,
                    'journal_id': request.journal_id.id,
                    'date': time.strftime('%Y-%m-%d'),
                    'debit': request.advance > 0.0 and request.advance or 0.0,
                    'credit': request.advance < 0.0 and -request.advance or 0.0,
                })
                line_ids.append(debit_line)
                debit_sum += debit_line[2]['debit'] - debit_line[2]['credit']
            if request.credit_id.id:
                credit_line = (0, 0, {
                    'name': request.employee_id.name,
                    'account_id': request.credit_id.id,
                    'journal_id': request.journal_id.id,
                    'date': time.strftime('%Y-%m-%d'),
                    'debit': request.advance < 0.0 and -request.advance or 0.0,
                    'credit': request.advance > 0.0 and request.advance or 0.0,
                })
                line_ids.append(credit_line)
                credit_sum += credit_line[2]['credit'] - credit_line[2][
                    'debit']
            move.update({'line_ids': line_ids})
            draft = self.env['account.move'].create(move)
            draft.action_post()
            self.state = 'approve'
            return True
