# -*- coding: utf-8 -*-
"""Données d'impression du bulletin de paie.

Tout ce que le template QWeb affiche passe par ``_bj_report_data()`` : le
template ne fait que de la mise en forme, et toute la logique métier vit
ici, testable et modifiable sans toucher au XML.
"""
from datetime import date

from odoo import api, fields, models, _
from odoo.exceptions import UserError


# --- Classement des règles de paie par bloc du bulletin -----------------
# Les codes sont ceux de la structure « Structure Salariale ».
# CNSS_P est l'ancienne règle patronale globale, désactivée au profit du
# détail par branche ; elle reste listée pour les bulletins calculés avant
# ce changement, qui portent encore sa ligne.
CODES_CNSS = ("CNSS_S", "CNSS_P", "CNSS_PENSION", "CNSS_PF", "CNSS_ATMP")
CODES_IMPOTS = ("ITS", "VPS", "SRTB")
# Assurance maladie obligatoire : bloc distinct, ce n'est pas une cotisation CNSS.
CODES_AMO = ("AMO_S", "AMO_P")
CODES_RETENUES_NETTES = ("AVANCE", "OPPOSITION", "AVANTAGE_DEDUC")
# Règles de totalisation : elles ont leur propre ligne dans la maquette.
CODES_TOTAUX = ("GROSS", "NET", "TOTAL_AI")
# Heures supplémentaires : le bulletin affiche heures × taux horaire majoré.
CODES_HEURES_SUP = {
    "HS_12": "BJ_HS_12",
    "HS_35": "BJ_HS_35",
    "HS_NUIT": "BJ_HS_NUIT",
    "HS_FERIE": "BJ_HS_FERIE",
}


class HrPayslip(models.Model):
    _inherit = "hr.payslip"

    bj_payment_mode = fields.Selection(
        selection=[
            ("bank", "Virement bancaire"),
            ("momo", "Mobile Money"),
            ("cash", "Espèces"),
            ("check", "Chèque"),
        ],
        string="Mode de paiement",
        help="Mention portée sur le bulletin et sur le reçu. Elle n'entre "
             "dans aucun calcul et reste modifiable après validation ou "
             "paiement.\n"
             "Sans valeur par défaut, volontairement : un défaut « virement "
             "bancaire » faisait affirmer au bulletin un mode de règlement "
             "que personne n'avait indiqué — des salaires réglés par chèque "
             "s'y annonçaient en virement.",
    )

    # ------------------------------------------------------------------
    # Impression
    #
    # Le rapport est déclaré avec `binding_model_id`, ce qui devrait suffire
    # à le faire apparaître dans le menu ⚙ > Imprimer. Sur le formulaire du
    # bulletin, Odoo n'affiche pas cette section : l'en-tête porte son propre
    # bouton « Imprimer », câblé sur le rapport standard. Le bulletin
    # béninois resterait donc inaccessible depuis l'écran. D'où ce bouton
    # dédié, qui ne dépend d'aucun mécanisme d'affichage automatique.
    # ------------------------------------------------------------------
    def action_bj_print_payslip(self):
        # config=False : sans lui, Odoo intercale l'assistant « Configurer
        # l'agencement de votre document » tant que la société n'a pas choisi
        # de modèle de document. Ce bulletin s'appuie sur `web.basic_layout`
        # et dessine son propre en-tête : ce réglage ne l'affecte en rien, et
        # l'assistant ne fait que retarder l'impression.
        return self._bj_report().report_action(self, config=False)

    @api.model
    def _bj_report(self):
        """Action d'impression du bulletin béninois.

        Message explicite si elle manque : sur une base où le module n'a pas
        été mis à jour, l'erreur brute d'identifiant externe n'apprend rien.
        """
        report = self.env.ref(
            'paieBenin.action_report_bulletin_bj', raise_if_not_found=False)
        if not report:
            raise UserError(_(
                "Le rapport « Bulletin de paie (Bénin) » est introuvable.\n"
                "Mettez le module PaieBénin à jour (version 19.0.7.0.0 ou "
                "supérieure) pour l'installer."))
        return report

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _bj_amount(self, code):
        """Montant de la règle <code> sur ce bulletin (0.0 si absente)."""
        self.ensure_one()
        line = self.line_ids.filtered(lambda l: l.code == code)
        return sum(line.mapped("total"))

    def _bj_payment_mode_label(self):
        self.ensure_one()
        selection = dict(self._fields["bj_payment_mode"]._description_selection(self.env))
        return selection.get(self.bj_payment_mode, "")

    def _bj_version_info(self):
        """Éléments du contrat affichés en tête du bulletin.

        Les noms de champs du contrat ont changé au fil des versions d'Odoo
        (hr.contract fusionné dans hr.version). On lit défensivement plutôt
        que de faire échouer l'impression entière sur un champ absent : un
        bulletin qui s'imprime avec une case vide vaut mieux qu'un PDF qui
        ne sort pas.
        """
        self.ensure_one()
        version = self.version_id if "version_id" in self._fields else False
        if not version and "contract_id" in self._fields:
            version = self.contract_id

        def first(*names):
            for name in names:
                if version and name in version._fields:
                    value = version[name]
                    if value:
                        return value
            return False

        def employee_first(*names):
            for name in names:
                if name in self.employee_id._fields:
                    value = self.employee_id[name]
                    if value:
                        return value
            return False

        calendar = first("resource_calendar_id")
        if not calendar:
            calendar = self.employee_id.resource_calendar_id
        contract_type = first("contract_type_id")
        schedule = calendar.name if calendar else ""
        if schedule:
            schedule = "%s (%s h/mois)" % (
                schedule, self._bj_fmt(self._BJ_MONTHLY_HOURS, 2))
        return {
            # R14a : ne pas prendre la date de la VERSION de contrat. À la
            # première modification de contrat, l'ancienneté repartirait de
            # zéro. On cherche d'abord la date d'embauche, sur le contrat
            # puis sur la fiche employé, et la version ne sert que de repli.
            "date_start": (first("contract_date_start")
                           or employee_first("first_contract_date", "create_date")
                           or first("date_start", "date_version")),
            "contract_type": contract_type.name if contract_type else "",
            "calendar": schedule,
        }

    def _bj_employee_label(self):
        """Nom du salarié, précédé de sa civilité : « M. Koffi ADJOVI »."""
        self.ensure_one()
        employee = self.employee_id
        civility = dict(employee._fields['bj_civility']._description_selection(
            self.env)).get(employee.bj_civility, '')
        return ("%s %s" % (civility, employee.name or '')).strip()

    def _bj_seniority_label(self):
        """« ancienneté 4 ans 11 mois », à la date de référence du départ.

        L'en-tête comptait les mois jusqu'au dernier jour de la période sans
        inclure ce jour-là : un contrat du 01/08 au 31/10 donnait deux mois,
        quand la liste des éléments de départ, sur le même écran, en
        annonçait trois. Deux anciennetés pour un même salarié sur un même
        document — et c'est elle qui conditionne le préavis et l'indemnité
        de licenciement.

        Un seul calcul désormais, _bj_anciennete(), qui inclut le dernier
        jour du contrat et se réfère à la date de fin lorsqu'il y en a une.
        """
        self.ensure_one()
        anc = (self._bj_anciennete() or {}) if hasattr(
            self, '_bj_anciennete') else {}
        if not anc:
            return ""
        years, rest = anc['annees'], anc['mois']
        parts = []
        if years:
            parts.append(_("%s an", years) if years == 1 else _("%s ans", years))
        if rest:
            parts.append(_("%s mois", rest))
        return _("ancienneté %s") % " ".join(parts) if parts else ""

    def _bj_collective_agreement(self):
        """Convention collective, et rien d'autre.

        Le repli imprimait le nom de la structure de paie sous la mention
        « Convention » : « Structure Salariale » s'y présentait comme une
        convention collective. Un objet de paramétrage ne vaut pas une
        source de droit, et le lecteur du bulletin ne peut pas faire la
        différence. Non renseignée, la mention ne s'imprime pas.
        """
        self.ensure_one()
        return self.company_id.bj_collective_agreement or ""

    def _bj_reference(self):
        """Référence courte du bulletin, du type « 2026-05-0042 ».

        `hr.payslip` n'a pas de numéro en Odoo 19 : son `name` est une
        phrase (« Fiche de paie - JONH EDDY - mai 2026 »), qui déborde de
        la case « Bulletin n° » et n'identifie rien de façon compacte.
        """
        self.ensure_one()
        if not self.date_to:
            return self.name or ""
        return "%s-%04d" % (self.date_to.strftime("%Y-%m"), self.id or 0)

    def _bj_employee_address(self):
        """Les lignes d'adresse du salarié, telles qu'elles s'impriment.

        Odoo a déplacé ces champs plusieurs fois : selon les versions et les
        modules installés, l'adresse privée vit sur l'employé (`private_*`)
        ou sur un partenaire rattaché. On tente les deux, dans cet ordre,
        plutôt que de supposer une forme et d'imprimer un bloc vide.

        L'adresse professionnelle n'est jamais utilisée en repli : c'est
        celle du siège, et l'imprimer sous « Salarié » serait un faux.
        """
        self.ensure_one()
        employee = self.employee_id
        if not employee:
            return []

        def lignes(rue, rue2, code, ville, pays):
            sortie = [rue, rue2]
            derniere = " ".join(x for x in (code, ville) if x)
            if pays:
                derniere = "%s \u2014 %s" % (derniere, pays) if derniere else pays
            sortie.append(derniere)
            return [x.strip() for x in sortie if x and x.strip()]

        if 'private_street' in employee._fields:
            trouve = lignes(
                employee.private_street, employee.private_street2,
                employee.private_zip, employee.private_city,
                employee.private_country_id.name
                if 'private_country_id' in employee._fields else None)
            if trouve:
                return trouve

        for champ in ('private_address_id', 'address_home_id'):
            if champ in employee._fields and employee[champ]:
                partenaire = employee[champ]
                trouve = lignes(partenaire.street, partenaire.street2,
                                partenaire.zip, partenaire.city,
                                partenaire.country_id.name)
                if trouve:
                    return trouve
        return []

    def _bj_line_vals(self, line, base=0.0, rate=0.0, employer_rate=0.0):
        """Une ligne du corps, prête à afficher.

        Les règles sont des règles python : ni la base ni le taux ne sont
        stockés sur la ligne. On les injecte donc depuis les paramètres
        société pour les cotisations (voir _bj_report_data).
        """
        is_employer = line.category_id.code == "COMP"
        # À défaut de base explicite, on affiche le prix unitaire calculé par
        # Odoo, mais seulement quand la quantité n'est pas 1 : sur une prime
        # forfaitaire, le montant unitaire vaut le total et la colonne Base
        # ne ferait que répéter le gain. Sur le salaire de base (173,33 h) ou
        # une tranche d'heures supplémentaires, elle porte le taux horaire —
        # exactement ce que montre la maquette.
        # R14e : `line.amount` est arrondi à la précision de la devise —
        # 692 au lieu de 692,32 pour le franc CFA, qui n'a pas de
        # subdivision. Le prix unitaire est donc recalculé, sinon la colonne
        # Base multipliée par la quantité ne redonne pas le montant.
        if not base and line.quantity and abs(line.quantity - 1.0) > 0.001:
            base = line.total / line.quantity
        return {
            "name": line.name,
            # R14c : une quantité de 1 en face d'une cotisation n'apprend
            # rien au lecteur ; on ne l'affiche que lorsqu'elle compte.
            "quantity": line.quantity if abs(line.quantity - 1.0) > 0.001 else 0.0,
            "base": base,
            "rate": rate,
            "gain": 0.0 if is_employer else max(line.total, 0.0),
            "retenue": 0.0 if is_employer else max(-line.total, 0.0),
            "employer_rate": employer_rate,
            "employer_amount": line.total if is_employer else 0.0,
        }

    def _bj_overtime_display(self, code):
        """Base et taux affichés pour une tranche d'heures supplémentaires.

        Base = prix d'une heure majorée, taux = majoration en pourcentage,
        conformément à la maquette (« 8,00 · 2 261,54 · 112,00 »).
        """
        self.ensure_one()
        wet_code = CODES_HEURES_SUP.get(code)
        if not wet_code:
            return None
        unit = self._bj_overtime_unit_rate(wet_code)
        line = self._bj_overtime_lines().filtered(lambda w: w.code == wet_code)[:1]
        rate = (line.work_entry_type_id.amount_rate * 100.0) if line else 0.0
        return unit, rate

    def _bj_sections(self, base_cot, its_base):
        """Les quatre blocs de la maquette, dans l'ordre."""
        self.ensure_one()
        company = self.company_id
        lines = self.line_ids.filtered(
            lambda l: l.appears_on_payslip and l.code not in CODES_TOTAUX and l.total
        ).sorted(lambda l: l.sequence)

        # Bases et taux affichés en face des cotisations et impôts.
        rates = {
            "CNSS_S": (base_cot, company.bj_cnss_employee_rate, 0.0),
            "CNSS_P": (base_cot, 0.0, company.bj_cnss_employer_rate),
            "CNSS_PENSION": (base_cot, 0.0, company.bj_cnss_pension_rate),
            "CNSS_PF": (base_cot, 0.0, company.bj_cnss_family_rate),
            "CNSS_ATMP": (base_cot, 0.0, company.bj_cnss_atmp_rate),
            # Article 193 : même assiette que l'ITS (voir _bj_vps_amount).
            "VPS": (its_base, 0.0, company.bj_vps_rate),
            "ITS": (its_base, 0.0, 0.0),
            # Base = la prime ; les deux taux se complètent à 100 %.
            "AMO_S": (self.bj_amo_premium,
                      100.0 - company.bj_amo_employer_rate, 0.0),
            "AMO_P": (self.bj_amo_premium, 0.0, company.bj_amo_employer_rate),
        }

        blocs = {"remuneration": [], "cnss": [], "amo": [], "impots": [], "retenues": []}
        for line in lines:
            code = line.code
            overtime = self._bj_overtime_display(code)
            if overtime:
                base, rate, employer_rate = overtime[0], overtime[1], 0.0
            else:
                base, rate, employer_rate = rates.get(code, (0.0, 0.0, 0.0))
            vals = self._bj_line_vals(line, base=base, rate=rate, employer_rate=employer_rate)
            if code in CODES_CNSS:
                blocs["cnss"].append(vals)
            elif code in CODES_AMO:
                blocs["amo"].append(vals)
            elif code in CODES_IMPOTS:
                blocs["impots"].append(vals)
            elif code in CODES_RETENUES_NETTES or line.category_id.code == "DEDNET":
                blocs["retenues"].append(vals)
            else:
                blocs["remuneration"].append(vals)
        return blocs

    @api.model
    def _bj_bloc_totals(self, lines):
        """Sous-totaux d'un bloc : le bulletin ferme chaque section par sa somme."""
        return {
            "gain": sum(l["gain"] for l in lines),
            "retenue": sum(l["retenue"] for l in lines),
            "employer_amount": sum(l["employer_amount"] for l in lines),
            "rate": sum(l["rate"] for l in lines),
            "employer_rate": sum(l["employer_rate"] for l in lines),
        }

    # ------------------------------------------------------------------
    # Décompte des heures
    # ------------------------------------------------------------------
    def _bj_hours(self):
        """Décompte des heures, cohérent avec le salaire de base.

        On part de l'horaire mensuel légal — 173,33 h, soit 40 h/semaine
        × 52/12 — et non des heures générées par le calendrier Odoo. Le
        salaire mensuel rémunère conventionnellement ces 173,33 h, et
        c'est ce nombre que porte la ligne « Salaire de Base ». Afficher
        ici les heures du calendrier (168 h pour un mois de 21 jours)
        mettait deux décomptes contradictoires sur le même bulletin.

        Les prestations ne servent donc qu'à ce qui s'écarte du mois
        normal : absences non rémunérées et heures supplémentaires.
        """
        self.ensure_one()
        absence = self._bj_absence_hours()
        # Les heures rémunérées suivent le prorata d'entrée ou de sortie ; la
        # référence contractuelle, elle, ne bouge pas. Les confondre faisait
        # afficher 173,33 h payées sur un demi-mois.
        reference = self._BJ_MONTHLY_HOURS
        payables = round(reference * self._bj_prorata(), 2)
        normal = max(0.0, payables - absence)
        overtime = [
            {"name": line.name, "hours": line.number_of_hours}
            for line in self._bj_overtime_lines() if line.number_of_hours
        ]
        overtime_hours = sum(o["hours"] for o in overtime)
        return {
            "reference": reference,
            "normal": normal,
            "overtime": overtime,
            "overtime_hours": overtime_hours,
            "absence": absence,
            "total_hours": normal + overtime_hours,
        }

    # ------------------------------------------------------------------
    # Cumuls annuels
    # ------------------------------------------------------------------
    def _bj_ytd_domain(self):
        self.ensure_one()
        first_day = date(self.date_to.year, 1, 1)
        return [
            ("employee_id", "=", self.employee_id.id),
            ("company_id", "=", self.company_id.id),
            ("date_from", ">=", first_day),
            ("date_to", "<=", self.date_to),
            ("state", "in", ("done", "paid")),
            ("credit_note", "=", False),
        ]

    def _bj_totals(self):
        """Les agrégats d'un bulletin, utilisés pour la période et le cumul."""
        self.ensure_one()
        gross = self._bj_amount("GROSS")
        cnss_s = abs(self._bj_amount("CNSS_S"))
        its = abs(self._bj_amount("ITS"))
        employer = sum(
            self.line_ids.filtered(lambda l: l.category_id.code == "COMP").mapped("total")
        )
        net = self._bj_amount("NET")
        # « Total des retenues salariales » = les seules retenues légales
        # (CNSS, ITS, SRTB). Les éléments en moins côté net — avance,
        # opposition — sont listés à part, sous ce total. Les compter ici
        # les faisait figurer deux fois sur le bulletin.
        retenues = abs(
            sum(
                self.line_ids.filtered(
                    lambda l: l.category_id.code == "DED" and l.total < 0
                ).mapped("total")
            )
        )
        return {
            "gross": gross,
            # Assiette réelle des cotisations : le brut moins la part
            # exonérée de l'indemnité de transport. Égale au brut tant que
            # le plafond d'exonération est laissé à zéro.
            "base_cot": self._bj_base_cotisable(),
            "net_imposable": self._bj_net_imposable() if gross else 0.0,
            "base_its": self._bj_its_base() if gross else 0.0,
            "cnss_s": cnss_s,
            "its": its,
            "retenues": retenues,
            # Net après retenues légales, avant les éléments en moins.
            "net_avant_retenues": gross - retenues,
            "employer": employer,
            "net": net,
            "cost": gross + employer,
            # Même définition que le décompte ci-dessus, sinon le cumul
            # annuel ne serait pas la somme des lignes imprimées.
            "hours": self._bj_hours()["total_hours"],
        }

    def _bj_ytd(self):
        """Cumuls du 1er janvier au date_to, bulletin courant inclus."""
        self.ensure_one()
        siblings = self.env["hr.payslip"].search(self._bj_ytd_domain())
        siblings |= self  # le bulletin en cours peut encore être en brouillon
        keys = (
            "gross", "base_cot", "net_imposable", "base_its", "cnss_s", "its",
            "retenues", "net_avant_retenues", "employer", "net", "cost", "hours",
        )
        cumul = dict.fromkeys(keys, 0.0)
        for slip in siblings:
            totals = slip._bj_totals()
            for key in keys:
                cumul[key] += totals[key]
        return cumul

    def _bj_its_base_label(self):
        """Explique en clair d'où sort la base de l'impôt.

        Depuis que le VPS partage cette base (article 193), le bulletin
        affiche deux assiettes distinctes : la base cotisable CNSS d'un côté,
        la base imposable de l'autre. La mention doit dire exactement ce qui
        a été retranché, sinon le lecteur ne peut pas refaire le calcul.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        morceaux = []
        if company.bj_its_deduct_cnss:
            morceaux.append(_("moins CNSS salariale"))
        if company.bj_its_allowance_rate:
            morceaux.append(_("moins abattement de %.2f %%")
                            % company.bj_its_allowance_rate)
        if not morceaux:
            return _("égale à la base cotisable")
        return "%s %s" % (_("base cotisable"), " et ".join(morceaux))

    # ------------------------------------------------------------------
    # Congés payés
    # ------------------------------------------------------------------
    def _bj_leaves(self):
        """Acquis / pris / solde en jours, sur le type de congé payé.

        Les quatre lignes imprimées doivent s'additionner sous les yeux du
        salarié. Les droits acquis étaient comptés depuis toujours et les
        congés pris depuis le 1er janvier : le solde d'un salarié de trois ans
        d'ancienneté intégrait trois années d'allocations mais une seule année
        de prises. Les deux membres couvrent desormais la même fenêtre — la
        totalité de la carrière, report à nouveau compris, puisque c'est ce
        solde-là que le salarié peut effectivement poser.
        """
        self.ensure_one()
        leave_type = self.company_id.bj_paid_leave_type_id
        if not leave_type or not self.employee_id:
            return {"acquis": 0.0, "pris": 0.0, "solde": 0.0,
                    "acquis_periode": 0.0, "sans_allocation": False,
                    "debut_allocation": False,
                    "indemnises": 0.0, "solde_apres": 0.0}

        base = [
            ("employee_id", "=", self.employee_id.id),
            ("holiday_status_id", "=", leave_type.id),
            ("state", "=", "validate"),
        ]
        allocations = self.env["hr.leave.allocation"].search(
            base + [("date_from", "<=", self.date_to)])
        # Un congé à cheval sur la fin du mois est déduit en entier dès qu'il
        # est validé : c'est déjà du solde engagé, et le masquer laisserait
        # croire à un droit encore disponible.
        leaves = self.env["hr.leave"].search(
            base + [("request_date_from", "<=", self.date_to)])
        acquis = sum(allocations.mapped("number_of_days"))
        pris = sum(leaves.mapped("number_of_days"))
        # Date a laquelle commence la couverture du compteur. Une allocation
        # qui demarre apres l'embauche laisse un trou que le nombre de jours
        # ne trahit pas : le solde parait plausible et l'indemnite sort
        # minoree. On remonte donc la date pour pouvoir la confronter a la
        # periode de reference.
        debuts = [a for a in allocations.mapped("date_from") if a]
        return {
            "acquis": acquis,
            "pris": pris,
            "solde": acquis - pris,
            "debut_allocation": min(debuts) if debuts else False,
            # Droits ouverts au titre du mois : 2 jours ouvrables (24 j/an),
            # proratisés comme le salaire sur un mois incomplet.
            "acquis_periode": self._bj_round_days(
                self.company_id.bj_leave_days_per_month * self._bj_prorata()),
            # Le cumul et le solde viennent des allocations enregistrées dans
            # Odoo. Sans allocation, ils restent à zéro alors que le droit du
            # mois s'affiche : ce n'est pas une contradiction, mais il faut le
            # dire sur le document.
            "sans_allocation": not allocations,
        }

    def _bj_conges_decompte(self):
        """Le compteur, augmenté de ce que CE bulletin règle.

        Ces deux lignes ne peuvent pas vivre dans _bj_leaves() : les jours
        indemnisés se déduisent de la valeur du jour, que
        _bj_conges_reference() calcule — et cette méthode appelle elle-même
        _bj_leaves(). Les y placer bouclait indéfiniment. Le décompte
        imprimé est donc assemblé ici, au-dessus des deux.
        """
        self.ensure_one()
        conges = dict(self._bj_leaves())
        indemnises = (self._bj_conges_indemnises()
                      if hasattr(self, '_bj_conges_indemnises') else 0.0)
        conges['indemnises'] = indemnises
        conges['solde_apres'] = (conges.get('solde') or 0.0) - indemnises
        return conges

    @api.model
    def _bj_round_days(self, jours):
        """Jours de congés au demi-jour, usage de place."""
        return round((jours or 0.0) * 2.0) / 2.0

    # ------------------------------------------------------------------
    # Point d'entrée unique du template
    # ------------------------------------------------------------------
    @api.model
    def _bj_fmt(self, amount, digits=0):
        """Formatage 1 234 567 (espace comme séparateur, virgule décimale)."""
        return "{:,.{d}f}".format(amount or 0.0, d=digits).replace(",", " ").replace(".", ",")

    def _bj_report_data(self):
        self.ensure_one()
        totals = self._bj_totals()
        # L'assiette imprimée est celle que la règle ITS a réellement
        # utilisée, abattement forfaitaire compris : base et retenue ne
        # peuvent plus se contredire sur le document.
        its_base = totals["base_its"]
        sections = self._bj_sections(totals["base_cot"], its_base)
        return {
            "totals": totals,
            "sections": sections,
            "sections_totals": {
                bloc: self._bj_bloc_totals(lines)
                for bloc, lines in sections.items()
            },
            "its_base": its_base,
            "prorata": self.bj_prorata_label,
            # « Payé le » n'a de sens qu'une fois le bulletin réglé : un
            # rattrapage en brouillon ne doit pas s'annoncer payé.
            "is_paid": self.state == 'paid',
            "paid_date": self.paid_date if self.state == 'paid' else False,
            "hours": self._bj_hours(),
            "ytd": self._bj_ytd(),
            "its_base_label": self._bj_its_base_label(),
            "leaves": self._bj_conges_decompte(),
            "reference": self._bj_reference(),
            "employee_label": self._bj_employee_label(),
            "seniority": self._bj_seniority_label(),
            "agreement": self._bj_collective_agreement(),
            "payment_mode": self._bj_payment_mode_label(),
            "version": self._bj_version_info(),
            "address": self._bj_employee_address(),
        }
