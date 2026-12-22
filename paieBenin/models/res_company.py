from odoo import api, fields, models, _
from .bj_avantage_forfait import BJ_DEFAULT_FORFAITS
from odoo.exceptions import UserError, ValidationError

# Valeurs de repli utilisées uniquement si la société n'a pas encore été
# paramétrée (installation neuve, société créée après l'installation du module).
# Elles reproduisent le barème béninois en vigueur (réforme 2022).
BJ_DEFAULT_ITS_BRACKETS = [
    # (limite supérieure, taux %, tranche terminale)
    (60000.0, 0.0, False),
    (150000.0, 10.0, False),
    (250000.0, 15.0, False),
    (500000.0, 19.0, False),
    (0.0, 30.0, True),
]

class ResCompany(models.Model):
    _inherit = 'res.company'

    # ------------------------------------------------------------------
    # Comptabilisation de la paie
    # ------------------------------------------------------------------
    bj_payroll_journal_id = fields.Many2one(
        'account.journal', string="Journal de Paie (Bénin)",
        domain="[('type', '=', 'general')]")
    bj_account_salary_expense_id = fields.Many2one(
        'account.account', string="Compte Charges Salaires (Bénin)")
    bj_account_social_expense_id = fields.Many2one(
        'account.account', string="Compte Charges Patronales (Bénin)")
    bj_account_net_payable_id = fields.Many2one(
        'account.account', string="Compte Net à Payer (Bénin)")
    bj_account_cnss_payable_id = fields.Many2one(
        'account.account', string="Compte CNSS à Reverser (Bénin)")
    bj_account_its_payable_id = fields.Many2one(
        'account.account', string="Compte ITS à Reverser (Bénin)")
    bj_account_srtb_payable_id = fields.Many2one(
        'account.account', string="Compte SRTB à reverser",
        help="Redevance audiovisuelle retenue au salarié et reversée. Sans "
             "ce compte, la comptabilisation d'un lot de mars ou de juin est "
             "refusée : la retenue n'aurait nulle part où aller.")

    bj_account_vps_payable_id = fields.Many2one(
        'account.account', string="Compte VPS à Reverser (Bénin)")

    # ------------------------------------------------------------------
    # Taux de cotisations et d'imposition
    #
    # Ces taux étaient auparavant écrits en dur à deux endroits : dans les
    # règles de salaire XML et dans le calcul Python de l'assiette ITS. Une
    # modification de l'un sans l'autre faisait diverger l'impôt du bulletin.
    # Ils n'ont désormais qu'une seule source : la société.
    # ------------------------------------------------------------------
    bj_cnss_employee_rate = fields.Float(
        string="CNSS salariale (%)", default=3.6, digits=(5, 3),
        help="Cotisation vieillesse à la charge du salarié. 3,6 % au Bénin.")
    # La cotisation patronale se décompose en trois branches (source CLEISS,
    # taux au 1er janvier 2024). Le bulletin doit les détailler : un salarié
    # ne peut pas vérifier un taux global de 16,4 % qui n'existe dans aucun
    # texte. Le total reste calculé, pour tout ce qui raisonne globalement.
    bj_cnss_pension_rate = fields.Float(
        string="CNSS pension — patronale (%)", default=6.4, digits=(5, 3),
        help="Branche vieillesse, invalidité, décès. 6,4 % à la charge de "
             "l'employeur, en regard des 3,6 % du salarié.")
    bj_cnss_family_rate = fields.Float(
        string="CNSS prestations familiales (%)", default=9.0, digits=(5, 3),
        help="Prestations familiales, dont 0,2 % au titre de la maternité. "
             "9 % entièrement à la charge de l'employeur.")
    bj_cnss_atmp_rate = fields.Float(
        string="CNSS risques professionnels AT/MP (%)", default=1.0, digits=(5, 3),
        help="Accidents du travail et maladies professionnelles : de 1 à 4 % "
             "selon le risque de votre activité. Reportez le taux qui vous a "
             "été notifié par la CNSS.")
    bj_cnss_employer_rate = fields.Float(
        string="CNSS patronale totale (%)", digits=(5, 3),
        compute='_compute_bj_cnss_employer_rate', store=True,
        help="Somme des trois branches. Calculé : il ne peut plus diverger "
             "du détail imprimé sur le bulletin.")

    @api.depends('bj_cnss_pension_rate', 'bj_cnss_family_rate', 'bj_cnss_atmp_rate')
    def _compute_bj_cnss_employer_rate(self):
        for company in self:
            company.bj_cnss_employer_rate = (
                (company.bj_cnss_pension_rate or 0.0)
                + (company.bj_cnss_family_rate or 0.0)
                + (company.bj_cnss_atmp_rate or 0.0))

    bj_vps_rate = fields.Float(
        string="VPS (%)", default=4.0, digits=(5, 3),
        help="Versement Patronal Supplémentaire.")
    bj_transport_exempt_ceiling = fields.Monetary(
        string="Indemnité de transport exonérée — plafond", default=0.0,
        help="ATTENTION — À VALIDER AVEC VOTRE COMPTABLE.\n\n"
             "Part de l'indemnité de transport retirée de l'assiette des "
             "cotisations et de l'impôt. Le brut reste inchangé sur le "
             "bulletin ; seule la base cotisable en est diminuée.\n"
             "Les sources consultées indiquent un plafond fixé par décret, "
             "usuellement 30 000 F CFA par mois.\n"
             "La valeur par défaut de 0 laisse l'indemnité entièrement "
             "imposable — le calcul historique du module — afin de ne "
             "modifier aucun bulletin sans décision explicite de votre part.")

    bj_cnss_ceiling = fields.Monetary(
        string="Plafond CNSS mensuel", default=0.0,
        help="Plafond mensuel de l'assiette CNSS. Laisser à 0 pour une "
             "cotisation déplafonnée (cas actuel au Bénin).")

    bj_its_allowance_rate = fields.Float(
        string="Abattement forfaitaire ITS (%)", default=10.0, digits=(5, 3),
        help="ATTENTION — SANS BASE LÉGALE IDENTIFIÉE.\n\n"
             "Abattement appliqué à l'assiette après déduction de la CNSS.\n"
             "Le Code général des impôts 2025 ne prévoit aucun abattement "
             "forfaitaire sur les traitements et salaires : l'article 122 vise "
             "les montants bruts, l'article 124 énumère limitativement les "
             "exclusions, et le seul abattement du chapitre — 25 % — est "
             "réservé aux indemnités de fin de carrière (article 126-3).\n"
             "La valeur de 10 % reproduit le calcul historique du module. "
             "Faites établir sa base légale, ou ramenez-la à 0.")

    bj_its_deduct_cnss = fields.Boolean(
        string="Déduire la CNSS salariale de la base ITS", default=True,
        help="ATTENTION — À FAIRE CONFIRMER PAR ÉCRIT.\n\n"
             "Coché (valeur par défaut), la cotisation CNSS salariale est "
             "retranchée du brut avant application du barème — pratique de "
             "paie courante dans la sous-région.\n"
             "Le texte ne la prévoit pas explicitement : l'article 122 définit "
             "la base comme les montants bruts et l'article 124 dresse une "
             "liste limitative d'exclusions où la cotisation salariale ne "
             "figure pas. Une lecture stricte conduit à décocher.")

    # ------------------------------------------------------------------
    # Heures supplémentaires
    #
    # Les taux de majoration eux-mêmes ne sont pas stockés ici : ils vivent
    # sur les types de prestation (`hr.work.entry.type.amount_rate`), qui
    # sont le mécanisme natif d'Odoo. Un seul endroit à modifier quand un
    # taux change, et il est déjà éditable depuis l'interface standard.
    # ------------------------------------------------------------------
    bj_overtime_base = fields.Selection(
        [('base', "Salaire de base (catégoriel + sursalaire)"),
         ('gross', "Salaire brut (primes et avantages compris)")],
        string="Base du taux horaire des heures supplémentaires",
        default='base', required=True,
        help="Salaire divisé par 173,33 h pour obtenir le taux horaire servant "
             "aux heures supplémentaires.\n\n"
             "« Salaire de base » est la base déjà utilisée par le module pour "
             "déduire les absences : les deux restent cohérents.\n"
             "« Salaire brut » majore sensiblement le coût de chaque heure. Les "
             "heures supplémentaires sont exclues de ce brut, faute de quoi le "
             "taux dépendrait des heures qu'il sert à valoriser.")

    bj_its_bracket_ids = fields.One2many(
        'bj.its.bracket', 'company_id', string="Barème ITS")

    bj_avantage_forfait_ids = fields.One2many(
        'bj.avantage.forfait', 'company_id',
        string="Forfaits d'avantages en nature")

    # ------------------------------------------------------------------
    # Redevance audiovisuelle SRTB (CGI 2025, article 125-2)
    #
    # « L'impôt résultant de l'application du barème ci-dessus est majoré
    #   d'une redevance au profit de l'office de radiodiffusion et télévision
    #   du Bénin de : mille (1 000) francs CFA sur le salaire du mois de mars ;
    #   trois mille (3 000) francs CFA sur le salaire du mois de juin. Les
    #   personnes dont le montant du revenu imposable n'excède pas la première
    #   tranche du barème de l'impôt sont exonérées du prélèvement de trois
    #   mille (3 000) francs CFA. »
    #
    # Deux prélèvements par an, pas une retenue mensuelle. Le seuil
    # d'exonération n'est pas saisi ici : c'est la première tranche du barème
    # ci-dessus, déjà paramétrable. Une réforme du barème déplace donc le
    # seuil toute seule.
    # ------------------------------------------------------------------
    bj_srtb_march_amount = fields.Monetary(
        string="Redevance SRTB — mars", default=1000.0,
        help="Prélevée sur le salaire de mars. Due par tous les salariés, "
             "sans condition de revenu.")
    bj_srtb_june_amount = fields.Monetary(
        string="Redevance SRTB — juin", default=3000.0,
        help="Prélevée sur le salaire de juin. Les salariés dont le revenu "
             "imposable n'excède pas la première tranche du barème ITS "
             "(0 % jusqu'à 60 000 F CFA) en sont exonérés.")

    # ------------------------------------------------------------------
    # Bulletin de paie imprimé
    # ------------------------------------------------------------------
    bj_prorata_basis = fields.Selection(
        [('calendar', "Jours calendaires du mois"),
         ('thirty', "Trentièmes (mois forfaitaire de 30 jours)")],
        string="Base du prorata d'entrée et de sortie", default='calendar',
        required=True,
        help="Un salarié embauché le 15 mars est payé 17 jours. Reste à dire "
             "sur quoi : les 31 jours réels de mars — 350 000 × 17/31 = "
             "191 935 — ou les 30 jours du mois forfaitaire retenu par la "
             "CNSS — 350 000 × 17/30 = 198 333. Un mois complet reste payé "
             "en entier dans les deux cas.")
    bj_prorata_primes = fields.Boolean(
        string="Proratiser aussi les primes fixes", default=True,
        help="Transport, logement, rendement, ancienneté, responsabilité et "
             "caisse suivent alors le même prorata que le salaire. Les heures "
             "supplémentaires et les primes saisies pour le mois ne sont "
             "jamais proratisées : elles correspondent à un fait réel.")

    # Assiette du treizième mois, prime par prime.
    #
    # Un commutateur unique ne convenait pas : chaque prime répond à une
    # question de contrat distincte, et la réponse peut différer d'une
    # société à l'autre. La liste retenue doit figurer dans les contrats ou
    # dans une note interne signée — le treizième mois n'étant pas une
    # obligation légale au Bénin, c'est l'écrit qui fait la règle, et c'est
    # lui que le salarié comme le commissaire aux comptes viendront lire.
    #
    # Jamais dans l'assiette, et sans réglage possible : les avantages en
    # nature, les primes variables du mois, les indemnités de rupture et la
    # gratification elle-même.
    bj_13m_prime_transport = fields.Boolean(
        string="Transport dans l'assiette du 13ème mois", default=False,
        help="Hors assiette par défaut : l'indemnité de transport rembourse "
             "un frais, elle ne rémunère pas le travail. À ne pas confondre "
             "avec son imposition — l'article 122 la range bien dans "
             "l'assiette de l'ITS, mais l'impôt et le contrat ne répondent "
             "pas à la même question.")
    bj_13m_prime_logement = fields.Boolean(
        string="Logement dans l'assiette du 13ème mois", default=False,
        help="À trancher sur les contrats. Forfait versé en lieu et place "
             "d'un logement, il rémunère et entre dans l'assiette ; "
             "remboursement d'un loyer réel sur justificatif, il suit le "
             "sort du transport et en sort.")
    bj_13m_prime_rendement = fields.Boolean(
        string="Rendement dans l'assiette du 13ème mois", default=False,
        help="Hors assiette par défaut : une prime de rendement est variable "
             "par nature, même si le module lui réserve une ligne "
             "permanente. L'inclure ferait dépendre la gratification "
             "annuelle de la performance d'un seul mois.")
    bj_13m_prime_anciennete = fields.Boolean(
        string="Ancienneté dans l'assiette du 13ème mois", default=True,
        help="Dans l'assiette : élément fixe attaché au poste.")
    bj_13m_prime_responsabilite = fields.Boolean(
        string="Responsabilité dans l'assiette du 13ème mois", default=True,
        help="Dans l'assiette : élément fixe attaché au poste.")
    bj_13m_prime_caisse = fields.Boolean(
        string="Caisse dans l'assiette du 13ème mois", default=True,
        help="Dans l'assiette : élément fixe attaché au poste.")

    bj_its_126_assiette = fields.Selection(
        [('mois', "Rémunération ordinaire du mois"),
         ('historique', "Moyenne des douze derniers bulletins")],
        string="Salaire moyen — article 126", default='mois', required=True,
        help="L'article 126-3 impose la rémunération exceptionnelle à partir "
             "d'un « salaire moyen des douze derniers mois ». Reste à dire "
             "ce qu'est ce salaire moyen.\n"
             "Rémunération ordinaire du mois (valeur par défaut) : la paie "
             "du bulletin, hors gratification et hors indemnités de rupture. "
             "L'impôt du mois se calcule au barème sur cette part, et "
             "l'exceptionnel au taux moyen qui en résulte. Le calcul ne "
             "dépend que du bulletin.\n"
             "Moyenne des douze derniers bulletins : la lettre du texte. "
             "Elle hérite de l'historique — un mois d'embauche partiel, un "
             "bulletin absent ou erroné abaissent la moyenne, donc le taux, "
             "donc la retenue, dont la société répond.\n"
             "À faire confirmer par la DGI.")

    bj_conges_mois_sans_bulletin = fields.Selection(
        [('contrat', "Au salaire contractuel"),
         ('zero', "Pour zéro")],
        string="Mois de présence sans bulletin — indemnité de congés",
        default='contrat', required=True,
        help="L'indemnité de congés de l'article 165 se calcule sur les "
             "rémunérations de la période de référence, lues sur les "
             "bulletins. Que faire d'un mois de présence dont le bulletin "
             "manque ?\n"
             "Au salaire contractuel (valeur par défaut) : le mois est "
             "valorisé au salaire de base du contrat. L'assiette rejoint "
             "celle du treizième mois, qui compte les mois de présence.\n"
             "Pour zéro : lecture stricte des « rémunérations perçues ». "
             "Un bulletin oublié ampute alors l'indemnité du salarié, sans "
             "autre signal que la mention portée sur la liste du départ.")

    bj_its_126_divisor = fields.Selection(
        [('history', "Mois effectivement rémunérés"),
         ('twelve', "Douze, toujours")],
        string="Diviseur du salaire moyen — article 126", default='history',
        required=True,
        help="L'article 126-3 calcule l'impôt d'une rémunération "
             "exceptionnelle sur « le salaire moyen des douze derniers "
             "mois ».\n"
             "Mois effectivement rémunérés (valeur par défaut) : la moyenne "
             "est divisée par le nombre de bulletins validés trouvés. Un "
             "salarié entré en août a une moyenne proche de son salaire, et "
             "sa gratification est imposée.\n"
             "Douze, toujours : la moyenne d'un salarié entré en cours "
             "d'année tombe sous le seuil imposable et sa gratification "
             "ressort non imposée. Lecture littérale du texte, mais l'ITS "
             "est retenu à la source et c'est la société qui répond du "
             "reversement.\n"
             "À faire confirmer par la DGI.")

    bj_collective_agreement = fields.Char(
        string="Convention collective",
        help="Imprimée sur le bulletin. Exemple : « Convention collective "
             "générale du travail — Bénin ». À défaut, le nom de la structure "
             "de paie est utilisé.")
    bj_amo_employer_rate = fields.Float(
        string="Prise en charge employeur — assurance maladie (%)",
        default=80.0, digits=(5, 2),
        help="Décret n° 2025-672 : part de la prime d'assurance maladie "
             "obligatoire prise en charge par l'employeur, 80 % au minimum. "
             "Le solde est retenu sur le salaire. À 100 %, aucune retenue.")
    bj_cnss_employer_number = fields.Char(
        string="N° employeur CNSS",
        help="Numéro d'immatriculation de l'employeur à la CNSS. Aucun champ "
             "standard ne le porte, alors qu'il figure en en-tête du bulletin.")
    bj_paid_leave_type_id = fields.Many2one(
        'hr.leave.type', string="Type de congé payé",
        help="Type de congé utilisé pour le décompte acquis / pris / solde "
             "imprimé sur le bulletin.")
    bj_leave_days_per_month = fields.Float(
        string="Jours de congé acquis par mois", default=2.0,
        help="Base légale béninoise : 24 jours ouvrables par an, soit 2 jours "
             "par mois de service effectif.")

    # ------------------------------------------------------------------
    # Contrôles
    # ------------------------------------------------------------------
    @api.constrains('bj_cnss_employee_rate', 'bj_cnss_pension_rate',
                    'bj_cnss_family_rate', 'bj_cnss_atmp_rate',
                    'bj_vps_rate', 'bj_its_allowance_rate')
    def _check_bj_rates(self):
        labels = {
            'bj_cnss_employee_rate': "CNSS salariale",
            'bj_cnss_pension_rate': "CNSS pension patronale",
            'bj_cnss_family_rate': "CNSS prestations familiales",
            'bj_cnss_atmp_rate': "CNSS risques professionnels",
            'bj_vps_rate': "VPS",
            'bj_its_allowance_rate': "Abattement forfaitaire ITS",
        }
        for company in self:
            for fname, label in labels.items():
                value = company[fname]
                if not 0.0 <= value <= 100.0:
                    raise ValidationError(
                        "Le taux « %s » doit être compris entre 0 et 100 %% "
                        "(valeur reçue : %s)." % (label, value))

    @api.constrains('bj_amo_employer_rate')
    def _check_bj_amo_employer_rate(self):
        for company in self:
            if not 80.0 <= company.bj_amo_employer_rate <= 100.0:
                raise ValidationError(_(
                    "La prise en charge employeur de l'assurance maladie doit "
                    "être comprise entre 80 %% (minimum réglementaire) et "
                    "100 %% (valeur reçue : %s).") % company.bj_amo_employer_rate)

    # ------------------------------------------------------------------
    # Barème
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        # Une société créée après l'installation du module doit disposer d'un
        # barème, sinon son ITS retomberait sur les valeurs de repli sans que
        # personne ne puisse le constater depuis l'écran de configuration.
        companies._bj_ensure_its_brackets()
        companies._bj_ensure_avantage_forfaits()
        return companies

    def _bj_ensure_its_brackets(self):
        """Crée le barème par défaut pour les sociétés qui n'en ont pas encore."""
        Bracket = self.env['bj.its.bracket'].sudo()
        for company in self:
            if company.bj_its_bracket_ids:
                continue
            for upper, rate, is_last in BJ_DEFAULT_ITS_BRACKETS:
                Bracket.create({
                    'company_id': company.id,
                    'upper_bound': upper,
                    'rate': rate,
                    'is_last': is_last,
                })

    # ------------------------------------------------------------------
    # Contrôle du paramétrage
    #
    # Un bulletin peut être juste au franc près et rester inutilisable : la
    # mauvaise devise, un IFU manquant, un journal appartenant à une autre
    # société. Ces défauts ne se voient pas sur les montants, et il est trop
    # tard pour les corriger une fois les bulletins générés : le contrôle vit
    # donc ici, là où le paramétrage se fait.
    # ------------------------------------------------------------------
    def _bj_configuration_warnings(self):
        """Défauts de paramétrage qui rendent la paie inexploitable."""
        self.ensure_one()
        warnings = []

        if self.currency_id and self.currency_id.name != 'XOF':
            warnings.append(_(
                "Devise de la société : %s. La paie béninoise se libelle en "
                "francs CFA (XOF).") % self.currency_id.name)

        manquants = [label for label, value in (
            (_("adresse"), self.street),
            (_("ville"), self.city),
            (_("IFU"), self.vat),
            (_("RCCM"), self.company_registry),
        ) if not value]
        if manquants:
            warnings.append(_(
                "Mentions légales de l'employeur absentes : %s. Un bulletin "
                "sans identifiants fiscaux n'est pas opposable.")
                % ", ".join(manquants))

        if not self.bj_cnss_employer_number:
            warnings.append(_(
                "Numéro d'employeur CNSS non renseigné : il figure en en-tête "
                "du bulletin."))

        journal = self.bj_payroll_journal_id
        if journal and journal.company_id != self:
            warnings.append(_(
                "Le journal de paie « %(journal)s » appartient à la société "
                "%(autre)s. La comptabilisation échouera.",
                journal=journal.name, autre=journal.company_id.name))

        if not self.bj_paid_leave_type_id:
            warnings.append(_(
                "Aucun type de congé payé désigné : le solde de congés imprimé "
                "sur le bulletin restera à zéro."))
        elif 'hr.leave.type' in self.env:
            doublons = self.env['hr.leave.type'].search_count([
                ('requires_allocation', '=', 'yes'), ('time_type', '=', 'leave')])
            if doublons > 1:
                warnings.append(_(
                    "%s types de congés payés coexistent. Vérifiez que les "
                    "allocations sont saisies sur celui désigné ci-dessus, "
                    "sinon le solde imprimé sera faux.") % doublons)

        if not self.bj_avantage_forfait_ids:
            warnings.append(_(
                "Barème des avantages en nature absent : les forfaits de "
                "l'article 123 ne s'appliqueront pas."))
        if not self.bj_its_bracket_ids:
            warnings.append(_(
                "Barème ITS absent : l'impôt retombe sur les valeurs de repli."))

        warnings += self._bj_leave_mapping_warnings()

        # Une règle sans compte ne produit aucune ligne comptable : le compte
        # 422 cesse de correspondre au net payé, et rien ne le dit.
        sans_compte = self._bj_rules_without_accounts()
        if sans_compte:
            warnings.append(_(
                "%(nombre)s règle(s) de paie sans compte comptable "
                "(%(codes)s). Leur montant ne sera pas comptabilisé : "
                "utilisez « Appliquer le plan comptable SYSCOHADA » dans le "
                "bloc Comptabilisation.",
                nombre=len(sans_compte), codes=", ".join(sans_compte[:8])))

        return warnings

    # ------------------------------------------------------------------
    # Comptes des règles de paie (SYSCOHADA)
    #
    # Odoo comptabilise règle par règle : chaque règle portant un compte de
    # débit et un compte de crédit produit ses deux lignes. Une règle sans
    # compte ne produit rien — d'où un compte 422 qui ne correspond plus au
    # net payé, sans que rien ne le signale.
    #
    # Sur un montant NEGATIF, Odoo inverse : il crédite le compte saisi en
    # débit et débite celui saisi en credit. Les retenues sont donc saisies
    # à l'envers de l'intuition. C'est la source d'erreur principale, et la
    # raison d'être de ce tableau.
    # ------------------------------------------------------------------
    _BJ_RULE_ACCOUNTS = {
        # Rémunérations : le brut crédite le personnel.
        'BASIC':           ('661100', '422000'),
        'SURSALAIRE':      ('661100', '422000'),
        'ABS':             ('661100', '422000'),   # négatif : réduit le brut
        # Indemnités et primes : le SYSCOHADA leur réserve des comptes
        # distincts du salaire. Valeurs relevées sur un plan de production.
        'TRANSPORT':       ('663400', '422000'),
        'INDEM_LOG':       ('663100', '422000'),
        'OTHER_ALW':       ('661200', '422000'),
        'PRIME_ANC':       ('661200', '422000'),
        'PRIME_RESP':      ('661200', '422000'),
        'PRIME_CAISSE':    ('661200', '422000'),
        'PRIME_EMUL':      ('661200', '422000'),
        # Gratification annuelle : charge de personnel distincte du
        # salaire, que le commissaire aux comptes doit retrouver seule.
        'PRIME_13M':       ('661200', '422000'),
        'PRIME_DIV':       ('661200', '422000'),
        'PRIME_SPEC':      ('661200', '422000'),
        # Indemnités de rupture : compte 6614 du SYSCOHADA.
        'IND_CARRIERE':    ('661400', '422000'),
        'PRIME_DEPART':    ('661400', '422000'),
        'IND_PREAVIS':     ('661400', '422000'),
        'IND_CONGES_RUPT': ('661400', '422000'),
        # Heures supplémentaires, sur leur propre compte de charge.
        'HS':              ('661120', '422000'),
        'HS_12':           ('661120', '422000'),
        'HS_35':           ('661120', '422000'),
        'HS_NUIT':         ('661120', '422000'),
        'HS_FERIE':        ('661120', '422000'),
        # Retenues salariales : montants négatifs, comptes à l'envers.
        'CNSS_S':          ('431300', '422000'),   # 3,6 % = branche vieillesse
        'ITS':             ('447210', '422000'),
        'SRTB':            ('447210', '422000'),
        'AVANCE':          ('421100', '422000'),
        # Charges patronales : la charge au débit, la dette au crédit.
        'CNSS_PENSION':    ('664100', '431300'),
        'CNSS_PF':         ('664100', '431100'),
        'CNSS_ATMP':       ('664100', '431200'),
        'VPS':             ('641310', '447220'),
        # Assurance maladie obligatoire (décret n° 2025-672) : le 433300
        # porte la dette totale envers l'assureur, part patronale + salariale.
        'AMO_P':           ('668500', '433300'),
        'AMO_S':           ('433300', '422000'),   # négatif : réduit le net
    }

    # Le compte du personnel. Sur une retenue, dont le montant est négatif,
    # Odoo inverse les deux comptes : le 422 doit donc figurer en CRÉDIT pour
    # finir au débit. Le trouver en débit sur une retenue, c'est la signature
    # de l'erreur de sens — celle qui crédite le personnel de ses propres
    # retenues.
    _BJ_PERSONNEL_ACCOUNT = '422000'
    _BJ_NEGATIVE_RULES = ('ABS', 'CNSS_S', 'AMO_S', 'ITS', 'SRTB', 'AVANCE', 'OPPOSITION')

    # Ces règles restent SANS compte, et c'est voulu :
    #  - GROSS, TOTAL_AI, NET totalisent des lignes déjà comptabilisées ;
    #    leur donner un compte doublerait l'écriture ;
    #  - ADVANTAGES et AVANTAGE_DEDUC s'annulent (l'avantage entre dans le
    #    brut imposable mais n'est pas versé) : ils ne touchent pas le 422 ;
    #  - CNSS_P est l'ancienne cotisation patronale globale, remplacée par
    #    les trois branches ;
    #  - OPPOSITION attend le compte de créditeurs divers du tiers saisissant,
    #    qui se choisit avec le comptable.
    _BJ_RULES_WITHOUT_ACCOUNTS = ('GROSS', 'TOTAL_AI', 'NET', 'ADVANTAGES',
                                  'AVANTAGE_DEDUC', 'CNSS_P')

    # Comptes de tiers à lettrer : sans lettrage, le reversement mensuel à la
    # CNSS n'apure pas la charge constatée et les soldes s'accumulent sans
    # qu'un oubli devienne visible.
    _BJ_ACCOUNTS_TO_RECONCILE = ('431100', '431200', '431300', '433300')

    def _bj_leave_mapping_warnings(self):
        """Types de congé dont le traitement CNSS n'est pas univoque.

        Le caractère « assimilé » vit sur le type de prestation. Deux défauts
        le rendent incertain : un type de congé sans prestation (ses jours
        n'atteignent pas le bulletin), et une prestation partagée par
        plusieurs types de congé (ils héritent forcément du même traitement).
        """
        self.ensure_one()
        if 'hr.leave.type' not in self.env:
            return []
        LeaveType = self.env['hr.leave.type']
        if 'work_entry_type_id' not in LeaveType._fields:
            return []
        types = LeaveType.search([('company_id', 'in', (False, self.id))])
        warnings = []
        sans = types.filtered(lambda t: not t.work_entry_type_id)
        if sans:
            warnings.append(_(
                "Type(s) de congé sans type de prestation : %s. Leurs jours "
                "ne remontent pas au bulletin et ne peuvent être classés ni "
                "en jours travaillés ni en jours assimilés CNSS.")
                % ", ".join(sans.mapped('name')))
        partages = {}
        for leave_type in types.filtered('work_entry_type_id'):
            partages.setdefault(leave_type.work_entry_type_id, []).append(leave_type.name)
        for wtype, noms in partages.items():
            if len(noms) > 1:
                warnings.append(_(
                    "Le type de prestation « %(prestation)s » est partagé par "
                    "%(conges)s : ces congés reçoivent forcément le même "
                    "traitement CNSS. Donnez-leur une prestation distincte si "
                    "l'un est assimilé et l'autre non.",
                    prestation=wtype.name, conges=", ".join(noms)))
        return warnings

    def _bj_benin_rules(self):
        """Les règles de la structure béninoise."""
        self.ensure_one()
        structure = self.env.ref('paieBenin.hr_payroll_structure_benin',
                                 raise_if_not_found=False)
        if not structure:
            return self.env['hr.salary.rule']
        return self.env['hr.salary.rule'].with_context(
            active_test=False).search([('struct_id', '=', structure.id)])

    def _bj_find_account(self, code):
        """Compte de CETTE société, par son code. Jamais créé.

        Un code absent du plan n'est pas une occasion d'en inventer un :
        mieux vaut une règle laissée sans compte, et signalée, qu'une
        écriture imputée au hasard.
        """
        self.ensure_one()
        Account = self.env['account.account'].with_company(self)
        return Account.search(
            [('code', '=', code), ('company_ids', 'in', self.ids)], limit=1)

    def _bj_configure_rule_accounts(self):
        """Applique le plan comptable de paie aux règles béninoises.

        Les comptes sont résolus par leur code dans le plan de la societe.
        Un code absent n'est jamais créé ni remplacé par une approximation :
        il est signalé, et la règle reste telle quelle.

        `account_debit` et `account_credit` dépendent de la société : on
        écrit donc dans son contexte, faute de quoi on modifierait les
        réglages d'une autre société.
        """
        self.ensure_one()
        # Le tableau est celui du SYSCOHADA : 431300 y est la caisse de
        # retraite, 661100 les salaires. Sur un autre plan, ces codes
        # désignent autre chose — un plan américain porte des 4xxx sans
        # rapport. Imputer à l'aveugle serait pire que ne rien faire.
        if self.country_id and self.country_id.code != 'BJ':
            raise UserError(_(
                "Cette société est rattachée au pays %s. Le plan applique "
                "ici est celui du SYSCOHADA : appliquer ses codes à un autre "
                "plan comptable imputerait les écritures sur des comptes "
                "sans rapport. Renseignez les comptes des règles à la main "
                "pour cette societe.") % self.country_id.name)

        rules = self._bj_benin_rules()
        remplies, redressees, conservees, a_verifier = [], [], [], []
        codes_absents, non_traitees = set(), []

        for rule in rules:
            cible = self._BJ_RULE_ACCOUNTS.get(rule.code)
            if not cible:
                if rule.code not in self._BJ_RULES_WITHOUT_ACCOUNTS:
                    non_traitees.append(rule.code)
                continue

            vue = rule.with_company(self)
            actuel_debit, actuel_credit = vue.account_debit, vue.account_credit

            # Une règle déjà renseignée n'est réécrite que si son sens est
            # faux. Le choix du compte, lui, appartient au comptable : sur un
            # plan travaillé, l'indemnité de transport va au 663400 et non au
            # 661100 que propose cette table. Écraser serait une régression.
            if actuel_debit and actuel_credit:
                sens_faux = (rule.code in self._BJ_NEGATIVE_RULES
                             and actuel_debit.code == self._BJ_PERSONNEL_ACCOUNT)
                if not sens_faux:
                    codes = (actuel_debit.code, actuel_credit.code)
                    # Une retenue doit toucher le compte du personnel : c'est
                    # par là qu'elle diminue ce qui reste dû au salarié. Si
                    # aucun des deux comptes n'est le 422, le net du bulletin
                    # et le solde du compte cesseront de se correspondre —
                    # sans que rien ne le signale.
                    if (rule.code in self._BJ_NEGATIVE_RULES
                            and self._BJ_PERSONNEL_ACCOUNT not in codes):
                        a_verifier.append((rule.code, codes[1]))
                    elif codes != cible:
                        conservees.append(rule.code)
                    continue

            debit = self._bj_find_account(cible[0])
            credit = self._bj_find_account(cible[1])
            if not debit:
                codes_absents.add(cible[0])
            if not credit:
                codes_absents.add(cible[1])
            if not debit or not credit:
                continue
            vue.write({'account_debit': debit.id, 'account_credit': credit.id})
            (redressees if (actuel_debit and actuel_credit) else remplies).append(rule.code)

        # Lettrage des comptes de tiers sociaux.
        lettres = []
        for code in self._BJ_ACCOUNTS_TO_RECONCILE:
            compte = self._bj_find_account(code)
            if compte and not compte.reconcile:
                compte.reconcile = True
                lettres.append(code)

        return {
            'remplies': remplies,
            'redressees': redressees,
            'conservees': conservees,
            'a_verifier': a_verifier,
            'codes_absents': sorted(codes_absents),
            'non_traitees': non_traitees,
            'lettrees': lettres,
        }

    def _bj_net_payable_account(self):
        """Le compte du net à payer, celui qui doit porter le salarié en tiers.

        On prend le compte déjà désigné dans les paramètres ; à défaut, celui
        dont le code est le compte du personnel du plan SYSCOHADA. Rien n'est
        créé ni deviné au-delà.
        """
        self.ensure_one()
        if self.bj_account_net_payable_id:
            return self.bj_account_net_payable_id
        return self._bj_find_account(self._BJ_PERSONNEL_ACCOUNT)

    def _bj_rules_without_accounts(self):
        """Règles qui devraient porter un compte et n'en ont pas."""
        self.ensure_one()
        manquantes = []
        for rule in self._bj_benin_rules():
            if rule.code not in self._BJ_RULE_ACCOUNTS:
                continue
            vue = rule.with_company(self)
            if not vue.account_debit or not vue.account_credit:
                manquantes.append(rule.code)
        return manquantes

    def _bj_ensure_avantage_forfaits(self):
        """Crée le barème de l'article 123-3 pour les sociétés qui n'en ont pas."""
        Forfait = self.env['bj.avantage.forfait'].sudo()
        for company in self:
            if company.bj_avantage_forfait_ids:
                continue
            for seq, (code, label, pct, rate, cadre, employe) in enumerate(
                    BJ_DEFAULT_FORFAITS, start=1):
                Forfait.create({
                    'company_id': company.id, 'code': code, 'name': label,
                    'sequence': seq * 10, 'is_percent': pct,
                    'percent_rate': rate, 'amount_cadre': cadre,
                    'amount_employe': employe,
                })

    def _bj_get_its_brackets(self):
        """Barème ordonné, sous forme de liste ``[(limite, taux décimal), ...]``.

        La tranche terminale est renvoyée avec une limite infinie. En l'absence
        de barème en base, on retombe sur les valeurs par défaut plutôt que de
        renvoyer un impôt nul, qui passerait inaperçu.
        """
        self.ensure_one()
        brackets = self.bj_its_bracket_ids.filtered(lambda b: not b.is_last)
        result = [(b.upper_bound, b.rate / 100.0)
                  for b in brackets.sorted('upper_bound')]
        last = self.bj_its_bracket_ids.filtered(lambda b: b.is_last)[:1]
        if last:
            result.append((float('inf'), last.rate / 100.0))
        if not result:
            result = [(u if not l else float('inf'), r / 100.0)
                      for u, r, l in BJ_DEFAULT_ITS_BRACKETS]
        return result

    def _bj_compute_its(self, taxable_amount):
        """Applique le barème progressif à une assiette mensuelle."""
        self.ensure_one()
        if taxable_amount <= 0:
            return 0.0
        tax = 0.0
        previous_limit = 0.0
        for limit, rate in self._bj_get_its_brackets():
            if taxable_amount <= previous_limit:
                break
            segment = min(taxable_amount, limit) - previous_limit
            tax += segment * rate
            previous_limit = limit
        return tax
