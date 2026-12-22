from markupsafe import escape

from odoo import api, fields, models, _


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # --- Comptabilisation de la paie ---
    bj_payroll_journal_id = fields.Many2one(
        related='company_id.bj_payroll_journal_id', readonly=False,
        string="Journal de Paie (Bénin)")
    bj_account_salary_expense_id = fields.Many2one(
        related='company_id.bj_account_salary_expense_id', readonly=False,
        string="Compte Charges Salaires (Bénin)")
    bj_account_social_expense_id = fields.Many2one(
        related='company_id.bj_account_social_expense_id', readonly=False,
        string="Compte Charges Patronales (Bénin)")
    bj_account_net_payable_id = fields.Many2one(
        related='company_id.bj_account_net_payable_id', readonly=False,
        string="Compte Net à Payer (Bénin)")
    bj_account_cnss_payable_id = fields.Many2one(
        related='company_id.bj_account_cnss_payable_id', readonly=False,
        string="Compte CNSS à Reverser (Bénin)")
    bj_account_its_payable_id = fields.Many2one(
        related='company_id.bj_account_its_payable_id', readonly=False,
        string="Compte ITS à Reverser (Bénin)")
    bj_account_srtb_payable_id = fields.Many2one(
        related='company_id.bj_account_srtb_payable_id', readonly=False)
    bj_account_vps_payable_id = fields.Many2one(
        related='company_id.bj_account_vps_payable_id', readonly=False,
        string="Compte VPS à Reverser (Bénin)")

    # --- Taux de cotisations et d'imposition ---
    bj_cnss_employee_rate = fields.Float(
        related='company_id.bj_cnss_employee_rate', readonly=False,
        string="CNSS salariale (%)")
    bj_cnss_pension_rate = fields.Float(
        related='company_id.bj_cnss_pension_rate', readonly=False,
        string="CNSS pension — patronale (%)")
    bj_cnss_family_rate = fields.Float(
        related='company_id.bj_cnss_family_rate', readonly=False,
        string="CNSS prestations familiales (%)")
    bj_cnss_atmp_rate = fields.Float(
        related='company_id.bj_cnss_atmp_rate', readonly=False,
        string="CNSS risques professionnels AT/MP (%)")
    bj_cnss_employer_rate = fields.Float(
        related='company_id.bj_cnss_employer_rate', readonly=True,
        string="CNSS patronale totale (%)")
    bj_transport_exempt_ceiling = fields.Monetary(
        related='company_id.bj_transport_exempt_ceiling', readonly=False,
        string="Indemnité de transport exonérée — plafond")
    bj_amo_employer_rate = fields.Float(
        related='company_id.bj_amo_employer_rate', readonly=False,
        string="Prise en charge employeur — assurance maladie (%)")
    bj_prorata_basis = fields.Selection(
        related='company_id.bj_prorata_basis', readonly=False)
    bj_prorata_primes = fields.Boolean(
        related='company_id.bj_prorata_primes', readonly=False)
    bj_13m_prime_transport = fields.Boolean(
        related='company_id.bj_13m_prime_transport', readonly=False)
    bj_13m_prime_logement = fields.Boolean(
        related='company_id.bj_13m_prime_logement', readonly=False)
    bj_13m_prime_rendement = fields.Boolean(
        related='company_id.bj_13m_prime_rendement', readonly=False)
    bj_13m_prime_anciennete = fields.Boolean(
        related='company_id.bj_13m_prime_anciennete', readonly=False)
    bj_13m_prime_responsabilite = fields.Boolean(
        related='company_id.bj_13m_prime_responsabilite', readonly=False)
    bj_13m_prime_caisse = fields.Boolean(
        related='company_id.bj_13m_prime_caisse', readonly=False)
    bj_its_126_assiette = fields.Selection(
        related='company_id.bj_its_126_assiette', readonly=False)
    bj_conges_mois_sans_bulletin = fields.Selection(
        related='company_id.bj_conges_mois_sans_bulletin', readonly=False)
    bj_its_126_divisor = fields.Selection(
        related='company_id.bj_its_126_divisor', readonly=False)
    bj_vps_rate = fields.Float(
        related='company_id.bj_vps_rate', readonly=False,
        string="VPS (%)")
    bj_cnss_ceiling = fields.Monetary(
        related='company_id.bj_cnss_ceiling', readonly=False,
        string="Plafond CNSS mensuel")
    bj_its_allowance_rate = fields.Float(
        related='company_id.bj_its_allowance_rate', readonly=False,
        string="Abattement forfaitaire ITS (%)")
    bj_its_deduct_cnss = fields.Boolean(
        related='company_id.bj_its_deduct_cnss', readonly=False,
        string="Déduire la CNSS salariale de la base ITS")
    bj_avantage_forfait_ids = fields.One2many(
        related='company_id.bj_avantage_forfait_ids', readonly=False,
        string="Forfaits d'avantages en nature")
    bj_its_bracket_ids = fields.One2many(
        related='company_id.bj_its_bracket_ids', readonly=False,
        string="Barème ITS")

    bj_overtime_base = fields.Selection(
        related='company_id.bj_overtime_base', readonly=False,
        string="Base du taux horaire des heures supplémentaires")

    bj_srtb_march_amount = fields.Monetary(
        related='company_id.bj_srtb_march_amount', readonly=False,
        string="Redevance SRTB — mars")
    bj_srtb_june_amount = fields.Monetary(
        related='company_id.bj_srtb_june_amount', readonly=False,
        string="Redevance SRTB — juin")

    # --- Bulletin de paie imprimé ---
    bj_collective_agreement = fields.Char(
        related='company_id.bj_collective_agreement', readonly=False,
        string="Convention collective")
    bj_cnss_employer_number = fields.Char(
        related='company_id.bj_cnss_employer_number', readonly=False,
        string="N° employeur CNSS")
    bj_paid_leave_type_id = fields.Many2one(
        related='company_id.bj_paid_leave_type_id', readonly=False,
        string="Type de congé payé")
    bj_leave_days_per_month = fields.Float(
        related='company_id.bj_leave_days_per_month', readonly=False,
        string="Jours de congé acquis par mois")

    def action_bj_open_overtime_types(self):
        """Ouvre les types de prestation portant une majoration d'heures sup.

        Les taux vivent sur le mécanisme natif d'Odoo plutôt que dans un
        modèle propre au module : c'est là qu'un utilisateur les cherchera,
        et c'est là que les autres fonctions de paie les lisent.
        """
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Majorations des heures supplémentaires"),
            'res_model': 'hr.work.entry.type',
            'view_mode': 'list,form',
            'domain': [('is_extra_hours', '=', True)],
            'context': {'default_is_extra_hours': True, 'default_is_work': True},
        }

    # Le rapport est calculé, pas stocké : il reflète l'état au moment où
    # l'écran s'ouvre, y compris les champs que l'utilisateur vient de
    # corriger et d'enregistrer.
    bj_config_report = fields.Html(
        string="Contrôle du paramétrage", compute='_compute_bj_config_report')

    @api.depends('company_id')
    def _compute_bj_config_report(self):
        for wizard in self:
            company = wizard.company_id or wizard.env.company
            warnings = company._bj_configuration_warnings()
            if not warnings:
                wizard.bj_config_report = (
                    '<div class="alert alert-success mb-0" role="alert">'
                    '<i class="fa fa-check me-1"/>%s</div>'
                    % escape(_("Paramétrage complet : rien ne bloque la paie.")))
                continue
            items = "".join('<li>%s</li>' % escape(w) for w in warnings)
            wizard.bj_config_report = (
                '<div class="alert alert-warning mb-0" role="alert">'
                '<strong>%s</strong><ul class="mb-0 mt-1">%s</ul></div>'
                % (escape(_("%s point(s) à corriger avant de lancer la paie :")
                          % len(warnings)), items))

    def action_bj_configure_rule_accounts(self):
        """Applique le plan comptable de paie aux règles béninoises.

        Douze règles à renseigner à la main, deux comptes chacune, et les
        retenues à saisir dans le sens inverse de l'intuition : c'est une
        source d'erreur permanente, et l'erreur ne se voit qu'après
        comptabilisation. Autant l'écrire une fois.
        """
        self.ensure_one()
        resultat = self.company_id._bj_configure_rule_accounts()

        morceaux = []
        if resultat['remplies']:
            morceaux.append(_("%s règle(s) sans compte renseignée(s).")
                            % len(resultat['remplies']))
        if resultat['redressees']:
            morceaux.append(_(
                "Sens corrigé sur %s : le compte du personnel était saisi au "
                "débit d'une retenue, ce qui le créditait de ses propres "
                "retenues.") % ", ".join(resultat['redressees']))
        if resultat['conservees']:
            morceaux.append(_(
                "Comptes existants conservés sur %s : votre choix prime sur "
                "le plan proposé.") % ", ".join(resultat['conservees']))
        if resultat['a_verifier']:
            morceaux.append(_(
                "À vérifier — %s : cette retenue ne touche pas le compte du "
                "personnel (%s à la place). Le solde du compte cessera de "
                "correspondre au net des bulletins.") % (
                    ", ".join(code for code, _compte in resultat['a_verifier']),
                    ", ".join(compte for _code, compte in resultat['a_verifier'])))
        if resultat['lettrees']:
            morceaux.append(_("Lettrage activé sur %s.")
                            % ", ".join(resultat['lettrees']))
        if resultat['codes_absents']:
            morceaux.append(_(
                "Comptes introuvables dans le plan : %s. Les règles "
                "correspondantes sont restées sans compte.")
                % ", ".join(resultat['codes_absents']))
        if resultat['non_traitees']:
            morceaux.append(_("À décider avec le comptable : %s.")
                            % ", ".join(resultat['non_traitees']))
        if not morceaux:
            morceaux.append(_("Aucun changement : le paramétrage est déjà en place."))

        alerte = bool(resultat['codes_absents'] or resultat['non_traitees']
                      or resultat['a_verifier'])
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': _("Comptes des règles de paie"),
                'message': " ".join(morceaux),
                'type': 'warning' if alerte else 'success',
                'sticky': alerte,
            }
        }

    def action_bj_open_avantage_forfaits(self):
        """Ouvre le barème en pleine largeur.

        Huit lignes de six colonnes ne tiennent pas dans la colonne étroite
        d'un écran de paramètres : le tableau y sortait tronqué, avec une
        barre de défilement horizontale.
        """
        self.ensure_one()
        self.company_id._bj_ensure_avantage_forfaits()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Forfaits d'avantages en nature"),
            'res_model': 'bj.avantage.forfait',
            'view_mode': 'list',
            'domain': [('company_id', '=', self.company_id.id)],
            'context': {'default_company_id': self.company_id.id},
        }

    def action_bj_reset_avantage_forfaits(self):
        """Rétablit le barème de l'article 123-3."""
        self.ensure_one()
        self.company_id.bj_avantage_forfait_ids.unlink()
        self.company_id._bj_ensure_avantage_forfaits()
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def action_bj_reset_its_brackets(self):
        """Réinitialise le barème de la société au barème béninois par défaut."""
        self.ensure_one()
        self.company_id.bj_its_bracket_ids.unlink()
        self.company_id._bj_ensure_its_brackets()
        return {'type': 'ir.actions.client', 'tag': 'reload'}
