from odoo import models, fields, api, _
from odoo.exceptions import UserError
from dateutil.relativedelta import relativedelta


class HrPayslipRun(models.Model):
    _name = 'hr.payslip.run'
    _inherit = ['hr.payslip.run', 'mail.thread']

    # --- Options de paie (Bénin) ---
    # À cocher sur le lot AVANT de générer les bulletins (décochées par défaut).
    # Le calcul reste identique à un mois normal ; le marqueur sert au libellé et au reporting.
    is_13th_month = fields.Boolean(string="13ème Mois", tracking=True, default=False)
    is_14th_month = fields.Boolean(string="14ème Mois", tracking=True, default=False)

    # --- Pilotage / contrôle de gestion ---
    masse_salariale_previsionnelle = fields.Monetary(
        string="Masse Salariale Prévisionnelle",
        help="Montant brut prévu pour ce lot, utilisé pour détecter les écarts.")

    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id', readonly=True)

    # --- Tableau de synthèse (étape 6) ---
    total_brut = fields.Monetary(compute='_compute_benin_totals', string="Masse Salariale Brute")
    total_retenues_sal = fields.Monetary(compute='_compute_benin_totals', string="Retenues Salariales (CNSS + ITS)")
    total_net = fields.Monetary(compute='_compute_benin_totals', string="Net à Payer")
    total_charges_pat = fields.Monetary(compute='_compute_benin_totals', string="Charges Patronales (CNSS + VPS)")
    cout_employeur = fields.Monetary(compute='_compute_benin_totals', string="Coût Employeur Total")

    # --- Contrôle de cohérence (étapes 3 & 4, Alt 2 & 3) ---
    coherence_report = fields.Html(compute='_compute_coherence', string="Contrôle de Cohérence")
    anomaly_count = fields.Integer(compute='_compute_coherence', string="Anomalies")

    # --- Comptabilité (étape 11) ---
    move_id = fields.Many2one('account.move', string="Écriture Comptable", readonly=True, copy=False)

    # --- Archivage légal (étape 10) ---
    date_archivage_legal = fields.Date(
        compute='_compute_archivage', string="Conservation Légale Jusqu'au", store=True,
        help="Date jusqu'à laquelle les bulletins doivent être conservés (15 ans).")

    # ------------------------------------------------------------------
    # Identification des lots 13ème / 14ème mois
    # ------------------------------------------------------------------
    @api.model
    def _bj_strip_marker(self, name):
        """Retire le marqueur « 13ème / 14ème Mois » d'un nom.

        Le marqueur distinguait deux lots portant la même période et la même
        structure, du temps où la gratification faisait bulletin à part. Il
        n'y a plus qu'un lot par mois : le garder reviendrait à titrer
        « 13ème Mois » un document qui porte toute la paie du mois.

        Le retrait reste nécessaire, lui : il faut nettoyer les noms déjà
        écrits, et ceux d'un lot dont on décoche la case.
        """
        base = name or ''
        for label in (_("13ème Mois"), _("14ème Mois")):
            base = base.replace(" - %s" % label, '').replace(label, '')
        return base.strip(' -')

    def _bj_sync_name_marker(self):
        """Retire le marqueur du lot et de ses bulletins."""
        for run in self:
            propre = self._bj_strip_marker(run.name)
            if propre and propre != run.name:
                run.name = propre
            for slip in run.slip_ids:
                propre = self._bj_strip_marker(slip.name)
                if propre and propre != slip.name:
                    slip.name = propre

    def write(self, vals):
        res = super().write(vals)
        if 'is_13th_month' in vals or 'is_14th_month' in vals:
            self._bj_sync_name_marker()
        return res

    # ------------------------------------------------------------------
    @staticmethod
    def _bj_domain_version_ids(domain):
        """Identifiants d'un domaine de la forme [('id', 'in', [...])].

        Renvoie None si le domaine n'a pas cette forme : mieux vaut ne rien
        toucher que de reecrire une selection qu'on n'a pas su lire.
        """
        if not isinstance(domain, (list, tuple)) or len(domain) != 1:
            return None
        feuille = domain[0]
        if (isinstance(feuille, (list, tuple)) and len(feuille) == 3
                and feuille[0] == 'id' and feuille[1] == 'in'
                and isinstance(feuille[2], (list, tuple))):
            return list(feuille[2])
        return None

    # ------------------------------------------------------------------
    # La cotisation patronale est detaillee par branche depuis la 19.0.10 ;
    # CNSS_P reste cite pour les bulletins calcules avant ce changement.
    _BJ_EMPLOYER_CODES = ('CNSS_P', 'CNSS_PENSION', 'CNSS_PF', 'CNSS_ATMP', 'AMO_P', 'VPS')
    _BJ_CNSS_EMPLOYER_CODES = ('CNSS_P', 'CNSS_PENSION', 'CNSS_PF', 'CNSS_ATMP')

    @staticmethod
    def _slip_amount(slips, codes):
        return sum(l.total for l in slips.mapped('line_ids') if l.code in codes)

    @api.depends('slip_ids.line_ids.total')
    def _compute_benin_totals(self):
        for run in self:
            slips = run.slip_ids
            run.total_brut = self._slip_amount(slips, ('GROSS',))
            # Les lignes CNSS_S / ITS sont stockées négatives -> on affiche en positif
            run.total_retenues_sal = -self._slip_amount(slips, ('CNSS_S', 'ITS'))
            run.total_charges_pat = self._slip_amount(slips, self._BJ_EMPLOYER_CODES)
            run.total_net = self._slip_amount(slips, ('NET',))
            run.cout_employeur = run.total_brut + run.total_charges_pat

    @api.depends('date_end')
    def _compute_archivage(self):
        for run in self:
            run.date_archivage_legal = (run.date_end + relativedelta(years=15)) if run.date_end else False

    def _bj_run_configuration_warnings(self):
        """Le contrôle du paramétrage vit sur la societe ; on le rappelle ici
        pour qu'un lot déjà généré signale malgre tout ce qui cloche."""
        self.ensure_one()
        company = self.company_id or self.env.company
        return company._bj_configuration_warnings()

    def _bj_employee_warnings(self, slips):
        """Données salarié manquantes, qui laissent des cases vides au bulletin."""
        self.ensure_one()
        sans_matricule = slips.employee_id.filtered(lambda e: not e.registration_number)
        sans_cnss = slips.employee_id.filtered(lambda e: not e.ssnid)
        sans_adresse = slips.filtered(lambda s: not s._bj_employee_address()).employee_id
        sans_ifu = slips.employee_id.filtered(lambda e: not e.bj_ifu)
        warnings = []
        if sans_ifu:
            warnings.append(_(
                "⚠️ %s salarié(s) sans IFU : la déclaration DGI-CNSS sera "
                "refusée.") % len(sans_ifu))
        if sans_matricule:
            warnings.append(_("⚠️ %s salarié(s) sans matricule.") % len(sans_matricule))
        if sans_cnss:
            warnings.append(_("⚠️ %s salarié(s) sans numéro CNSS.") % len(sans_cnss))
        if sans_adresse:
            warnings.append(_(
                "⚠️ %s salarié(s) sans adresse : le bloc « Salarié » du bulletin "
                "n'affichera que le nom.") % len(sans_adresse))
        return warnings

    @api.depends('slip_ids', 'slip_ids.line_ids.total', 'masse_salariale_previsionnelle')
    def _compute_coherence(self):
        for run in self:
            anomalies = run._bj_run_configuration_warnings()
            anomalies += run._bj_employee_warnings(run.slip_ids)
            for slip in run.slip_ids:
                emp_name = slip.employee_id.name or _("(inconnu)")
                # Alt 2 : salarié sans contrat / statut inconnu
                if not slip._bj_has_contract():
                    anomalies.append(_("⛔ %s : aucun contrat/version avec salaire — dossier à régulariser.") % emp_name)
                    continue
                net = self._slip_amount(slip, ('NET',))
                brut = self._slip_amount(slip, ('GROSS',))
                if brut <= 0:
                    anomalies.append(_("⚠️ %s : salaire brut nul.") % emp_name)
                if net < 0:
                    anomalies.append(_("⚠️ %s : net à payer négatif (%.0f).") % (emp_name, net))
                # Étape 4 : cas sensibles (nouvel embauché / fin de contrat sur la période)
                for fname in ('version_id', 'contract_id'):
                    if fname in slip._fields and slip[fname]:
                        rec = slip[fname]
                        ds = getattr(rec, 'date_start', False) or getattr(rec, 'date_version', False)
                        de = getattr(rec, 'date_end', False)
                        if ds and slip.date_from and slip.date_to and slip.date_from <= ds <= slip.date_to:
                            anomalies.append(_("ℹ️ %s : nouvel embauché ce mois (à vérifier).") % emp_name)
                        if de and slip.date_from and slip.date_to and slip.date_from <= de <= slip.date_to:
                            # Le bulletin se qualifie seul desormais : le lot
                            # n'a plus a poser la question, il dit ou en est
                            # le depart.
                            if getattr(slip, 'bj_solde_verifie', False):
                                anomalies.append(_(
                                    "ℹ️ %s : solde de tout compte, éléments "
                                    "de départ vérifiés.") % emp_name)
                            else:
                                anomalies.append(_(
                                    "⚠️ %s : solde de tout compte — éléments "
                                    "de départ NON vérifiés. Le bulletin ne "
                                    "pourra pas être validé en l'état.")
                                    % emp_name)
                        break
            # Alt 3 : écart masse calculée vs prévisionnel (> 5 %)
            prev = run.masse_salariale_previsionnelle
            brut_total = self._slip_amount(run.slip_ids, ('GROSS',))
            if prev and abs(brut_total - prev) > (prev * 0.05):
                anomalies.append(_("📊 Écart masse salariale : calculée %.0f vs prévisionnelle %.0f (écart %.0f).") % (
                    brut_total, prev, brut_total - prev))

            run.anomaly_count = len(anomalies)
            if anomalies:
                items = "".join("<li>%s</li>" % a for a in anomalies)
                run.coherence_report = "<ul>%s</ul>" % items
            else:
                run.coherence_report = _("<p>✅ Aucune anomalie détectée.</p>")

    # ------------------------------------------------------------------
    def action_check_coherence(self):
        """ Force le recalcul du contrôle et affiche une notification. """
        self.ensure_one()
        self._compute_coherence()
        config = len(self._bj_run_configuration_warnings())
        if not self.anomaly_count:
            msg = _("Aucune anomalie : paramétrage et bulletins sont cohérents.")
        elif config:
            msg = _("%(total)s anomalie(s), dont %(config)s de paramétrage.",
                    total=self.anomaly_count, config=config)
        else:
            msg = _("%s anomalie(s) sur les bulletins.") % self.anomaly_count
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': _("Contrôle de cohérence"),
                'message': msg,
                'type': 'warning' if self.anomaly_count else 'success',
                'sticky': False,
            }
        }

    # ------------------------------------------------------------------
    # Contrôle avant déclaration DGI-CNSS
    #
    # Contrairement au contrôle de cohérence, qui informe, celui-ci bloque :
    # une déclaration partie avec un IFU manquant est rejetée par la
    # plateforme, et c'est au moment de la produire qu'il faut l'arrêter.
    # ------------------------------------------------------------------
    def _bj_declaration_errors(self):
        """Défauts qui empêchent de déclarer ce lot."""
        self.ensure_one()
        company = self.company_id or self.env.company
        slips = self.slip_ids.filtered(lambda s: not s.credit_note)
        errors = []
        if not slips:
            errors.append(_("Le lot ne contient aucun bulletin."))
        non_valides = slips.filtered(lambda s: s.state not in ('done', 'paid'))
        if non_valides:
            errors.append(_("%s bulletin(s) non validé(s) : on ne déclare que "
                            "des bulletins définitifs.") % len(non_valides))
        if not company.vat:
            errors.append(_("IFU de l'employeur non renseigné (fiche société)."))
        if not company.bj_cnss_employer_number:
            errors.append(_("Numéro d'employeur CNSS non renseigné (paramètres "
                            "de la paie)."))
        Employee = self.env['hr.employee']
        employees = slips.employee_id
        sans_ifu = employees.filtered(lambda e: not e.bj_ifu)
        if sans_ifu:
            errors.append(_("IFU manquant : %s.") % ", ".join(sans_ifu.mapped('name')))
        ifu_faux = employees.filtered(
            lambda e: e.bj_ifu and not Employee._BJ_IFU_PATTERN.match(e.bj_ifu))
        if ifu_faux:
            errors.append(_("IFU invalide (treize chiffres attendus) : %s.")
                          % ", ".join(ifu_faux.mapped('name')))
        sans_cnss = employees.filtered(lambda e: not e.ssnid)
        if sans_cnss:
            errors.append(_("N° CNSS manquant : %s.") % ", ".join(sans_cnss.mapped('name')))
        return errors

    def action_bj_check_declaration(self):
        """Contrôle bloquant préalable à la déclaration DGI-CNSS."""
        self.ensure_one()
        errors = self._bj_declaration_errors()
        if errors:
            raise UserError(_("Déclaration impossible en l'état :\n\n%s")
                            % "\n".join("• %s" % e for e in errors))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': _("Déclaration DGI-CNSS"),
                'message': _("Contrôles passés : les %s bulletin(s) du lot "
                             "sont prêts à être déclarés.") % len(self.slip_ids),
                'type': 'success',
                'sticky': False,
            }
        }

    def action_open_import_wizard(self):
        """ Ouvre l'assistant d'import Excel des éléments variables (étape 2 / Alt 6). """
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Import des éléments variables"),
            'res_model': 'benin.payroll.import.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_payslip_run_id': self.id},
        }

    def action_bj_print_payslips(self):
        """ Imprime le bulletin béninois de tous les bulletins du lot. """
        self.ensure_one()
        if not self.slip_ids:
            raise UserError(_("Ce lot ne contient aucun bulletin à imprimer."))
        # config=False : voir hr.payslip.action_bj_print_payslip — le bulletin
        # n'utilise pas le modèle de document de la société.
        return self.env['hr.payslip']._bj_report().report_action(
            self.slip_ids, config=False)

    def action_open_overtime_wizard(self):
        """ Ouvre l'assistant de saisie groupée des heures supplémentaires. """
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Heures supplémentaires"),
            'res_model': 'benin.overtime.entry.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_payslip_run_id': self.id},
        }

    def action_reopen(self):
        """ Réouverture exceptionnelle après clôture (Alt 4) avec historisation. """
        self.ensure_one()
        self.write({'state': '01_ready'})
        self.message_post(body=_(
            "Réouverture exceptionnelle du lot par %s.") % self.env.user.name)
        return True

    # ------------------------------------------------------------------
    # Écriture comptable (étape 11)
    # ------------------------------------------------------------------
    def action_generate_accounting_entry(self):
        self.ensure_one()
        if self.move_id:
            raise UserError(_("Une écriture comptable existe déjà pour ce lot."))
        company = self.company_id
        # Deux mécanismes de comptabilisation coexistent : celui d'Odoo, qui
        # produit une écriture par bulletin à partir des comptes portés par
        # les règles, et celui-ci, qui produit une écriture consolidée par
        # lot. Les faire tourner tous les deux comptabilise la paie deux
        # fois. Dès que les règles portent des comptes, c'est qu'Odoo s'en
        # charge : on refuse plutôt que de doubler.
        if not company._bj_rules_without_accounts():
            raise UserError(_(
                "Les règles de paie portent des comptes comptables : Odoo "
                "génère déjà une écriture par bulletin à la validation. "
                "Passer en plus cette écriture consolidée comptabiliserait "
                "la paie deux fois. "
                "Utilisez l'un ou l'autre, pas les deux. Pour revenir à "
                "l'écriture consolidée, retirez les comptes des règles."))
        journal = company.bj_payroll_journal_id
        accounts = {
            'salaires': company.bj_account_salary_expense_id,
            'charges': company.bj_account_social_expense_id,
            'net': company.bj_account_net_payable_id,
            'cnss': company.bj_account_cnss_payable_id,
            'its': company.bj_account_its_payable_id,
            'vps': company.bj_account_vps_payable_id,
        }
        # Le compte SRTB n'est exigé que si une redevance figure dans le lot :
        # onze mois sur douze, elle est absente et l'imposer bloquerait une
        # paie parfaitement comptabilisable.
        accounts['srtb'] = company.bj_account_srtb_payable_id
        obligatoires = {k: v for k, v in accounts.items() if k != 'srtb'}
        if -self._slip_amount(self.slip_ids, ('SRTB',)) > 0.5:
            obligatoires['srtb'] = accounts['srtb']
        missing = [k for k, v in obligatoires.items() if not v] + ([] if journal else ['journal'])
        if missing:
            raise UserError(_(
                "Configuration comptable Paie Bénin incomplète. Éléments manquants : %s.\n"
                "Renseignez-les dans Paramètres > Paie Bénin.") % ", ".join(missing))

        slips = self.slip_ids
        brut = self._slip_amount(slips, ('GROSS',))
        cnss_s = -self._slip_amount(slips, ('CNSS_S',))
        its = -self._slip_amount(slips, ('ITS',))
        srtb = -self._slip_amount(slips, ('SRTB',))
        cnss_p = self._slip_amount(slips, self._BJ_CNSS_EMPLOYER_CODES)
        vps = self._slip_amount(slips, ('VPS',))
        # L'écriture consolidée ne connaît pas de compte d'assureur : plutôt
        # que d'omettre la prime, on renvoie vers la comptabilisation par
        # règle, qui porte 668500 / 433300.
        if abs(self._slip_amount(slips, ('AMO_P', 'AMO_S'))) > 0.5:
            raise UserError(_(
                "Ce lot porte l'assurance maladie obligatoire, que l'écriture "
                "consolidée ne sait pas imputer. Renseignez les comptes des "
                "règles (« Appliquer le plan comptable SYSCOHADA ») et laissez "
                "Odoo comptabiliser à la validation des bulletins."))

        # Le net était pris comme figure d'équilibre : brut moins CNSS moins
        # ITS. L'écriture tombait donc toujours juste, mais elle créditait au
        # personnel un montant que personne ne recevait dès qu'une autre
        # retenue existait — redevance SRTB de mars et juin, avance sur
        # salaire, opposition. Le compte 422 ne se rapprochait plus des
        # bulletins et l'écart ne se voyait nulle part.
        #
        # On part désormais du net réellement porté par les bulletins, et
        # toute retenue sans compte fait refuser l'écriture plutôt que
        # produire un équilibre de façade.
        net = self._slip_amount(slips, ('NET',))
        ecart = brut - cnss_s - its - srtb - net
        if abs(ecart) > 0.5:
            detail = []
            for code, libelle in (('AVANCE', _("avances sur salaire")),
                                  ('OPPOSITION', _("oppositions et saisies-arrêts")),
                                  ('AVANTAGE_DEDUC', _("déduction des avantages en nature")),
                                  ('AMO_S', _("assurance maladie, part salariale")),
                                  ('CREDIT', _("crédits au personnel")),
                                  ('MUTUELLE', _("prélèvements mutuelle"))):
                montant = -self._slip_amount(slips, (code,))
                if abs(montant) > 0.5:
                    detail.append("%s : %s" % (libelle, self.env.company.currency_id.round(montant)))
            raise UserError(_(
                "Ce lot porte des retenues qui n'ont pas de compte dédié : "
                "%(detail)s.\n\n"
                "Comptabiliser en l'état créditerait au personnel "
                "%(plug)s au lieu de %(net)s, et le compte des salaires "
                "à payer ne se rapprocherait plus des bulletins. Passez "
                "l'écriture à la main, ou faites ajouter les comptes "
                "correspondants.",
                detail=" ; ".join(detail) or _("écart de %s") % ecart,
                plug=brut - cnss_s - its - srtb, net=net))

        ref = _("Paie %s") % (self.name or '')
        lines = [
            (0, 0, {'name': _("Salaires bruts"), 'account_id': accounts['salaires'].id, 'debit': brut, 'credit': 0.0}),
            (0, 0, {'name': _("Charges patronales"), 'account_id': accounts['charges'].id, 'debit': cnss_p + vps, 'credit': 0.0}),
            (0, 0, {'name': _("Net à payer"), 'account_id': accounts['net'].id, 'debit': 0.0, 'credit': net}),
            (0, 0, {'name': _("CNSS à reverser"), 'account_id': accounts['cnss'].id, 'debit': 0.0, 'credit': cnss_s + cnss_p}),
            (0, 0, {'name': _("ITS à reverser"), 'account_id': accounts['its'].id, 'debit': 0.0, 'credit': its}),
            (0, 0, {'name': _("VPS à reverser"), 'account_id': accounts['vps'].id, 'debit': 0.0, 'credit': vps}),
            (0, 0, {'name': _("SRTB à reverser"), 'account_id': accounts['srtb'].id if accounts['srtb'] else False,
                    'debit': 0.0, 'credit': srtb}),
        ]
        # On ne garde que les lignes non nulles
        lines = [l for l in lines if l[2]['debit'] or l[2]['credit']]
        move = self.env['account.move'].create({
            'move_type': 'entry',
            'journal_id': journal.id,
            'date': self.date_end or fields.Date.context_today(self),
            'ref': ref,
            'line_ids': lines,
        })
        self.move_id = move.id
        self.message_post(body=_("Écriture comptable générée : %s.") % move.name)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': move.id,
            'view_mode': 'form',
        }

    def action_view_move(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.move_id.id,
            'view_mode': 'form',
        }
