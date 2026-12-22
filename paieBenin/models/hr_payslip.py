from dateutil.relativedelta import relativedelta

from markupsafe import Markup, escape

from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_round
import logging
import re

_logger = logging.getLogger(__name__)


# Les champs de paie posés sur la fiche salarié sont des données privées.
# Sans cette restriction, ils comptent parmi les champs « privés » de
# hr.employee absents de hr.employee.public : un utilisateur sans droit RH qui
# lit un employé sans préciser de champs — le chargement du point de vente le
# fait — reçoit « ces champs ne sont pas disponibles pour les profils publics
# des employés » et l'écran s'arrête là. La restriction les écarte de cette
# lecture au lieu de la faire échouer. Les deux groupes sont cités pour qu'un
# gestionnaire de paie y accède même si sa base n'implique pas le groupe RH.
_BJ_HR_FIELD_GROUPS = "hr.group_hr_user,hr_payroll.group_hr_payroll_user"


class HrJob(models.Model):
    _inherit = 'hr.job'

    currency_id = fields.Many2one('res.currency', related='company_id.currency_id', readonly=True)
    prime_transport = fields.Monetary(string="Prime de Transport", help="Transport par défaut")
    prime_logement = fields.Monetary(string="Prime de Logement", help="Logement par défaut")
    prime_rendement = fields.Monetary(string="Prime de Rendement", help="Rendement par défaut")
    prime_anciennete = fields.Monetary(string="Prime d'Ancienneté", help="Ancienneté par défaut")

class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    salaire_base_categoriel = fields.Monetary(string="Salaire de Base Catégoriel",
        help="Salaire de base de la grille pour la catégorie. Laisser à 0 = on utilise le "
             "salaire contractuel comme base.",
        groups=_BJ_HR_FIELD_GROUPS)
    sursalaire = fields.Monetary(string="Sursalaire",
        help="Montant ajouté au salaire de base catégoriel (ajustement). "
             "Base imposable = Salaire de base catégoriel + Sursalaire.",
        groups=_BJ_HR_FIELD_GROUPS)
    # ------------------------------------------------------------------
    # Identification imprimée sur le bulletin.
    # Matricule, n° CNSS, emploi et adresse existent en standard Odoo
    # (registration_number, ssnid, job_title, private_*) : ils sont
    # simplement remontés sur cet onglet pour être saisissables au même
    # endroit. Seuls la civilité et la qualification manquaient.
    # ------------------------------------------------------------------
    bj_civility = fields.Selection(
        [('m', "M."), ('mme', "Mme"), ('mlle', "Mlle")],
        string="Civilité",
        help="Préfixe le nom du salarié sur le bulletin : « M. Koffi ADJOVI ».",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_13m_eligible = fields.Boolean(
        string="Droit au 13ème mois", default=True,
        groups=_BJ_HR_FIELD_GROUPS,
        help="Décochée, le bulletin du mois ne porte pas la ligne de "
             "treizième mois — la paie du mois, elle, reste due. Le droit se "
             "décide sur le contrat ou la convention collective, pas sur la "
             "présence : un salarié présent toute l'année n'y a pas "
             "forcément droit.")
    bj_qualification = fields.Char(
        string="Qualification",
        help="Classification conventionnelle, imprimée sur le bulletin. "
             "Exemple : « Agent de maîtrise — catégorie E, échelon 2 ».",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_ifu = fields.Char(
        string="N° IFU",
        help="Identifiant fiscal unique du salarié : treize chiffres, sans "
             "espace. Imprimé sur le bulletin et exigé par la déclaration "
             "DGI-CNSS : un lot dont un salarié n'en a pas ne peut pas être "
             "déclaré.",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_amo_premium = fields.Monetary(
        string="Prime d'assurance maladie (mensuelle)",
        help="Décret n° 2025-672 : montant mensuel de la prime d'assurance "
             "maladie obligatoire applicable au salarié. L'employeur en prend "
             "en charge le taux fixé dans les paramètres de la paie (80 % au "
             "minimum) ; le solde est retenu sur le salaire. Laissé à 0, "
             "aucune ligne n'est calculée.",
        groups=_BJ_HR_FIELD_GROUPS)

    _BJ_IFU_PATTERN = re.compile(r'^\d{13}$')

    @api.constrains('bj_ifu')
    def _check_bj_ifu(self):
        for employee in self:
            if employee.bj_ifu and not self._BJ_IFU_PATTERN.match(employee.bj_ifu):
                raise ValidationError(_(
                    "N° IFU de %(nom)s invalide : « %(ifu)s ». L'IFU compte "
                    "exactement treize chiffres, sans espace ni séparateur.",
                    nom=employee.name, ifu=employee.bj_ifu))

    @api.constrains('bj_amo_premium')
    def _check_bj_amo_premium(self):
        for employee in self:
            if employee.bj_amo_premium < 0:
                raise ValidationError(_(
                    "La prime d'assurance maladie de %s ne peut pas être "
                    "négative.") % employee.name)

    bj_vps_exempt_until = fields.Date(
        string="Exonération de VPS jusqu'au",
        help="Article 192 du CGI : les rémunérations versées au titre du "
             "premier emploi d'un salarié de nationalité béninoise sont "
             "affranchies du versement patronal pendant deux ans à compter "
             "de l'embauche, à condition qu'il soit déclaré à la CNSS.\n"
             "Renseignez la date d'embauche + 2 ans. Laissé vide, le VPS "
             "s'applique normalement.",
        groups=_BJ_HR_FIELD_GROUPS)
    prime_transport = fields.Monetary(string="Prime de Transport",
        groups=_BJ_HR_FIELD_GROUPS)
    prime_logement = fields.Monetary(string="Indemnité de Logement",
        groups=_BJ_HR_FIELD_GROUPS)
    prime_rendement = fields.Monetary(string="Prime de Rendement",
        groups=_BJ_HR_FIELD_GROUPS)
    prime_anciennete = fields.Monetary(string="Prime d'Ancienneté",
        groups=_BJ_HR_FIELD_GROUPS)
    prime_responsabilite = fields.Monetary(string="Prime de Responsabilité",
        help="Prime de responsabilité selon la catégorie (modifiable globalement ou individuellement)",
        groups=_BJ_HR_FIELD_GROUPS)
    prime_caisse = fields.Monetary(string="Prime de Caisse",
        help="Prime de caisse (agents manipulant des espèces).",
        groups=_BJ_HR_FIELD_GROUPS)
    prime_emulation = fields.Monetary(string="Prime d'Émulation",
        help="Prime d'émulation récurrente de l'employé. Reprise automatiquement sur "
             "chaque bulletin ; laisser à 0 pour n'accorder qu'une prime ponctuelle "
             "saisie directement sur le bulletin.",
        groups=_BJ_HR_FIELD_GROUPS)
    prime_speciale = fields.Monetary(string="Prime Spéciale",
        help="Prime spéciale récurrente de l'employé. Reprise automatiquement sur chaque "
             "bulletin ; laisser à 0 pour ne garder que la saisie ponctuelle en "
             "« Autres entrées » du bulletin.",
        groups=_BJ_HR_FIELD_GROUPS)
    primes_diverses = fields.Monetary(string="Primes Diverses",
        help="Primes diverses récurrentes de l'employé. Reprises automatiquement sur chaque "
             "bulletin ; laisser à 0 pour ne garder que la saisie ponctuelle en "
             "« Autres entrées » du bulletin.",
        groups=_BJ_HR_FIELD_GROUPS)

    # ------------------------------------------------------------------
    # Avantages en nature évalués forfaitairement — CGI 2025, article 123-3
    #
    # Cocher un avantage suffit : le montant vient du barème de la société,
    # selon la catégorie du salarié. Le champ « valeur réelle » du même
    # poste est alors ignoré, pour qu'un avantage ne soit jamais compté
    # deux fois.
    # ------------------------------------------------------------------
    bj_avantage_categorie = fields.Selection(
        [('cadre', "Dirigeants et cadres supérieurs"),
         ('employe', "Employés"),
         ('maison', "Personnel de maison")],
        string="Catégorie pour les forfaits", default='employe', required=True,
        help="Détermine la colonne du barème de l'article 123-3. Pour le "
             "personnel de maison, l'article 123-4 divise les tarifs par deux.",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_av_logement = fields.Boolean(string="Forfait — Logement",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_av_domesticite = fields.Boolean(
        string="Forfait — Domesticité",
        help="L'article 123-3 subordonne ce forfait au versement des "
             "cotisations sociales sur le salaire du domestique et aux "
             "retenues fiscales à la source.",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_av_electricite = fields.Boolean(string="Forfait — Électricité",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_av_eau = fields.Boolean(string="Forfait — Eau",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_av_telephone = fields.Boolean(string="Forfait — Téléphone",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_av_nourriture = fields.Boolean(string="Forfait — Nourriture",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_av_vehicule4 = fields.Boolean(string="Forfait — Véhicule à 4 roues",
        groups=_BJ_HR_FIELD_GROUPS)
    bj_av_vehicule2 = fields.Boolean(string="Forfait — Véhicule à 2 roues",
        groups=_BJ_HR_FIELD_GROUPS)

    # Avantages en nature (gérés sur la fiche employé, repris sur le bulletin)
    avantage_logement = fields.Monetary(string="Avantage Logement",
        groups=_BJ_HR_FIELD_GROUPS)
    avantage_repas = fields.Monetary(string="Avantage Repas",
        groups=_BJ_HR_FIELD_GROUPS)
    avantage_vehicule = fields.Monetary(string="Avantage Véhicule",
        groups=_BJ_HR_FIELD_GROUPS)
    avantage_moto = fields.Monetary(string="Avantage Moto de Fonction", help="Forfait mensuel (ex: 10 000 F CFA)",
        groups=_BJ_HR_FIELD_GROUPS)
    avantage_voiture = fields.Monetary(string="Avantage Voiture de Fonction", help="Forfait mensuel (ex: 30 000 F CFA)",
        groups=_BJ_HR_FIELD_GROUPS)

    @api.onchange('job_id')
    def _onchange_job_id_primes(self):
        """ Récupère les primes par défaut dès que le poste est sélectionné ou modifié """
        for employee in self:
            if employee.job_id:
                employee.prime_transport = employee.job_id.prime_transport
                employee.prime_logement = employee.job_id.prime_logement
                employee.prime_rendement = employee.job_id.prime_rendement
                employee.prime_anciennete = employee.job_id.prime_anciennete
    # ------------------------------------------------------------------
    # Certificat de travail
    # ------------------------------------------------------------------
    def _bj_adresse_privee(self):
        """Lignes de l'adresse personnelle du salarié.

        Jamais l'adresse professionnelle en repli : c'est celle du siège,
        et l'imprimer sous le nom du salarié serait un faux. Odoo a déplacé
        ces champs selon les versions, d'où les deux tentatives.
        """
        self.ensure_one()

        def lignes(rue, rue2, code, ville, pays):
            sortie = [rue, rue2]
            derniere = " ".join(x for x in (code, ville) if x)
            if pays:
                derniere = ("%s \u2014 %s" % (derniere, pays)
                            if derniere else pays)
            sortie.append(derniere)
            return [x.strip() for x in sortie if x and x.strip()]

        if 'private_street' in self._fields:
            trouve = lignes(
                self.private_street, self.private_street2,
                self.private_zip, self.private_city,
                self.private_country_id.name
                if self.private_country_id else '')
            if trouve:
                return trouve
        # address_home_id seulement : work_contact_id est le contact
        # PROFESSIONNEL, donc le siège. L'utiliser en repli reviendrait à
        # imprimer l'adresse de l'employeur sous le nom du salarié.
        partenaire = getattr(self, 'address_home_id', False)
        if partenaire:
            return lignes(partenaire.street, partenaire.street2,
                          partenaire.zip, partenaire.city,
                          partenaire.country_id.name
                          if partenaire.country_id else '')
        return []

    def _bj_certificat_reference(self, sortie=False):
        """Référence propre au certificat : « CT-003-20261031 ».

        Chacun des trois états porte désormais sa propre référence. Sans
        elle, deux certificats délivrés au même salarié ne se distinguaient
        que par leur contenu.

        ELLE SE RÈGLE SUR LA SORTIE, et non sur le jour de l'impression :
        une référence qui change chaque jour ne permettrait pas de rééditer
        le même document pour le vérifier. À défaut de date de sortie — un
        salarié toujours en poste — la date du jour sert de repère, et la
        référence suit alors l'édition, ce qui est exact : le certificat
        atteste une situation à cette date.
        """
        self.ensure_one()
        repere = sortie or fields.Date.context_today(self)
        return "CT-%s-%s" % (self.registration_number or self.id,
                             repere.strftime('%Y%m%d'))

    def _bj_certificat_data(self):
        """Elements du certificat de travail, et eux seuls.

        Le certificat mentionne l'identite, les dates d'entree et de sortie,
        la nature et les dates des emplois successivement occupes, et la
        categorie professionnelle. Rien d'autre : la loi interdit toute
        appreciation sur la maniere de servir, donc ni motif de depart, ni
        salaire, ni commentaire -- et aucun champ ne permet d'en ajouter.

        Les emplois successifs se lisent des versions de contrat. Une version
        sans date de fin s'arrete la veille de la suivante ; la derniere
        s'arrete a la fin du contrat, si elle est posee.
        """
        self.ensure_one()
        emplois = []
        entree = sortie = False
        if 'hr.version' in self.env:
            versions = self.env['hr.version'].search(
                [('employee_id', '=', self.id)], order='date_version asc')
            for index, version in enumerate(versions):
                debut = version.contract_date_start or version.date_version
                fin = version.contract_date_end
                if not fin and index + 1 < len(versions):
                    suivante = versions[index + 1]
                    repere = (suivante.contract_date_start
                              or suivante.date_version)
                    if repere:
                        fin = repere - relativedelta(days=1)
                emplois.append({
                    'poste': (version.job_id.name or version.job_title
                              or _("Non precise")),
                    'debut': debut,
                    'fin': fin,
                })
            debuts = [e['debut'] for e in emplois if e['debut']]
            entree = min(debuts) if debuts else False
            sortie = versions[-1].contract_date_end if versions else False
        return {
            'emplois': emplois,
            'entree': entree,
            'sortie': sortie,
            # LA CATÉGORIE VIENT DE LA CLASSIFICATION DU SALARIÉ, et d'aucun
            # objet de paie. Le certificat atteste une catégorie
            # professionnelle au sens de la convention collective : la
            # structure de paie, le type de structure et le poste ne la
            # déterminent pas, et aucun ne sert ici de repli. Non
            # renseignée, la mention ne s'imprime pas — un certificat qui
            # atteste une catégorie inventée est pire qu'un certificat qui
            # se taît.
            'categorie': (self.bj_qualification or '').strip(),
            'adresse': self._bj_adresse_privee(),
            'reference': self._bj_certificat_reference(sortie),
            'matricule': self.registration_number or '',
            # Libelle et non cle : le certificat imprime « Mme », pas « mme ».
            'civilite': dict(
                self._fields['bj_civility'].selection
            ).get(self.bj_civility, ''),
            'feminin': self.bj_civility in ('mme', 'mlle'),
        }


    def action_bj_print_certificat(self):
        """Imprime le certificat de travail.

        config=False, pour la meme raison que le bulletin : le document
        dessine son propre en-tete et ne depend pas du modele de document de
        la societe. Sans ce reglage, Odoo intercale l'assistant « Configurer
        l'agencement de votre document » et ne fait que retarder l'impression.
        """
        self.ensure_one()
        action = self.env.ref('paieBenin.action_report_certificat_travail_bj',
                              raise_if_not_found=False)
        if not action:
            raise UserError(_(
                "Le rapport « Certificat de travail » est introuvable : "
                "mettez le module a jour."))
        return action.report_action(self, config=False)


class HrDepartureReason(models.Model):
    _inherit = 'hr.departure.reason'

    # Odoo ne livre que trois motifs, en anglais et sans code exploitable.
    # On n'ajoute pas de champ parallele -- qui creerait deux verites -- mais
    # un code technique stable sur le modele d'Odoo, auquel les regles
    # d'indemnites s'accrocheront. Le libelle reste traduisible et modifiable
    # sans rien casser.
    bj_code = fields.Selection(
        [('licenciement_personnel', "Licenciement pour motif personnel"),
         ('licenciement_economique', "Licenciement pour motif economique"),
         ('faute_lourde', "Licenciement pour faute lourde"),
         ('demission', "Demission"),
         ('fin_cdd', "Fin de contrat a duree determinee"),
         ('commun_accord', "Rupture d'un commun accord"),
         ('retraite', "Depart a la retraite"),
         ('deces', "Deces"),
         ('fin_essai', "Fin de periode d'essai"),
         ('mutation_groupe', "Mutation intra-groupe")],
        string="Motif (regles beninoises)",
        help="Code technique sur lequel s'appuient les regles d'indemnites "
             "de rupture. Le libelle du motif reste libre ; c'est ce code qui "
             "determine les droits, et non le texte affiche.")


class HrPayslip(models.Model):
    _inherit = 'hr.payslip'

    # Champs du bulletin repris à l'identique de la fiche employé lors de la
    # création. Une seule liste, utilisée par create() comme par l'onchange :
    # les deux chemins ne peuvent plus diverger.
    _BJ_EMPLOYEE_FIELDS = (
        'prime_transport', 'prime_logement', 'prime_rendement',
        'prime_anciennete', 'prime_responsabilite', 'prime_caisse',
        'avantage_logement', 'avantage_repas', 'avantage_vehicule',
        'avantage_moto', 'avantage_voiture',
        'prime_speciale', 'primes_diverses',
        'bj_amo_premium',
    )

    @api.model_create_multi
    def create(self, vals_list):
        employee_ids = [v['employee_id'] for v in vals_list if v.get('employee_id')]
        employees = self.env['hr.employee'].browse(employee_ids)
        by_id = {emp.id: emp for emp in employees}
        for vals in vals_list:
            employee = by_id.get(vals.get('employee_id'))
            if not employee:
                continue
            for fname in self._BJ_EMPLOYEE_FIELDS:
                if fname not in vals:
                    vals[fname] = employee[fname]
            # La prime d'émulation cumule la part récurrente de l'employé et
            # l'attribution ponctuelle éventuellement déjà saisie.
            if 'prime_emulation' not in vals:
                vals['prime_emulation'] = employee.prime_emulation
            else:
                vals['prime_emulation'] = (vals['prime_emulation'] or 0.0) + employee.prime_emulation
        return super().create(vals_list)

    @api.onchange('employee_id', 'struct_id')
    def _onchange_employee_bj_primes(self):
        """Reprend les primes de la fiche employé à la sélection de l'employé."""
        for slip in self:
            employee = slip.employee_id
            if not employee:
                continue
            for fname in self._BJ_EMPLOYEE_FIELDS:
                slip[fname] = employee[fname]
            slip.prime_emulation = employee.prime_emulation

    # Champs techniques (Pattern V0)
    country_code = fields.Char(related='struct_id.country_id.code', string="Code Pays")
    is_benin_structure = fields.Boolean(compute="_compute_is_benin_structure", store=True)

    @api.depends('struct_id')
    def _compute_is_benin_structure(self):
        """Reconnaît la structure de paie béninoise par son identifiant technique.

        La détection reposait auparavant sur la présence de la chaîne « Bénin »
        dans le libellé de la structure. Renommer la structure — même sans
        changer sa nature — suffisait alors à annuler tout l'impôt des
        bulletins, sans le moindre message. L'identifiant XML, lui, ne change
        pas quand on renomme.
        """
        benin_struct = self.env.ref(
            'paieBenin.hr_payroll_structure_benin', raise_if_not_found=False)
        for slip in self:
            sudo_slip = slip.sudo()
            struct = sudo_slip.struct_id
            slip.is_benin_structure = bool(
                (benin_struct and struct == benin_struct)
                or sudo_slip.country_code == 'BJ'
            )

    # ------------------------------------------------------------------
    # Primes, indemnités et avantages du bulletin.
    #
    # Ces champs sont alimentés depuis la fiche employé à la création du
    # bulletin, puis font foi : ce sont EUX que lisent les règles de salaire
    # et le calcul de l'ITS.
    #
    # Auparavant les règles et l'assiette lisaient directement la fiche
    # employé. Corriger une prime sur le bulletin changeait l'affichage sans
    # rien changer au calcul, et modifier la fiche employé recalculait
    # rétroactivement des bulletins déjà émis. Les deux comportements étaient
    # faux ; ils viennent de la même cause.
    # ------------------------------------------------------------------
    prime_transport = fields.Monetary(string="Prime de Transport")
    prime_logement = fields.Monetary(string="Prime de Logement")
    prime_rendement = fields.Monetary(string="Prime de Rendement")
    prime_anciennete = fields.Monetary(string="Prime d'Ancienneté")
    prime_responsabilite = fields.Monetary(string="Prime de Responsabilité")
    prime_caisse = fields.Monetary(string="Prime de Caisse")

    # Avantages en nature
    avantage_logement = fields.Monetary(string="Avantage Logement")
    avantage_repas = fields.Monetary(string="Avantage Repas")
    avantage_vehicule = fields.Monetary(string="Avantage Véhicule")
    avantage_moto = fields.Monetary(string="Avantage Moto de Fonction")
    avantage_voiture = fields.Monetary(string="Avantage Voiture de Fonction")

    # Primes variables
    prime_emulation = fields.Monetary(string="Prime d'Émulation",
        help="Part récurrente reprise de la fiche employé, complétée le cas "
             "échéant par une attribution ponctuelle sur ce bulletin.")
    prime_speciale = fields.Monetary(string="Prime Spéciale")
    primes_diverses = fields.Monetary(string="Primes Diverses")

    # Déductions (éléments en moins)
    # ------------------------------------------------------------------
    # Rémunérations exceptionnelles — CGI 2025, article 126
    #
    # Elles entrent dans le brut comme n'importe quelle prime, mais leur
    # imposition suit une règle propre : voir _bj_its_article_126().
    # ------------------------------------------------------------------
    # Suivi : sur un solde de tout compte, ces montants sont preremplis
    # puis repris a la main. Qui a change quoi, et quand, doit rester lisible
    # sur le bulletin -- c'est la piece qui justifiera le reçu signé.
    bj_indemnite_fin_carriere = fields.Monetary(
        string="Indemnité de fin de carrière", tracking=True,
        help="Article 126-2 a. Bénéficie de l'abattement de 25 % dans le "
             "calcul de l'impôt atténué.")
    bj_prime_depart_volontaire = fields.Monetary(
        string="Prime de départ volontaire", tracking=True,
        help="Article 126-2 a. Bénéficie de l'abattement de 25 % dans le "
             "calcul de l'impôt atténué.")
    bj_indemnite_preavis = fields.Monetary(
        string="Indemnité de préavis", tracking=True,
        help="Article 126-2 b, versée dans le cadre d'une rupture de contrat.")
    bj_indemnite_conges_rupture = fields.Monetary(
        string="Indemnité de congés payés (rupture)", tracking=True,
        help="Article 126-2 b, versée dans le cadre d'une rupture de contrat.")

    avance_salaire = fields.Monetary(string="Avance sur Salaire")
    bj_amo_premium = fields.Monetary(
        string="Prime d'assurance maladie",
        help="Reprise de la fiche employé à la création du bulletin. "
             "Modifiable ici pour un mois particulier.")
    bj_cnss_worked_days = fields.Float(
        string="Jours travaillés (CNSS)", compute='_compute_bj_cnss_days',
        help="Jours de travail effectif de la période, hors absences et "
             "heures supplémentaires.")
    bj_cnss_assimilated_days = fields.Float(
        string="Jours assimilés (CNSS)", compute='_compute_bj_cnss_days',
        help="Jours d'absence dont le type de prestation est coché « Assimilé "
             "à du travail effectif (CNSS) » : congés payés, par exemple.")
    opposition_saisie = fields.Monetary(
        string="Opposition / Saisie-arrêt",
        help="Somme retenue sur le net au titre d'une opposition ou d'une "
             "saisie-arrêt notifiée à l'employeur.")

    # Heures Supplémentaires (Montant fixe saisi manuellement)
    montant_heures_sup = fields.Monetary(
        string="Heures Supplémentaires (Montant)",
        help="Montant des heures supplémentaires à intégrer manuellement au bulletin"
    )

    # ------------------------------------------------------------------
    # Helpers robustes Odoo 19 (hr.version) avec repli contrat / employé
    # ------------------------------------------------------------------
    def _bj_wage(self):
        """ Salaire de base mensuel, tolérant aux différents modèles Odoo. """
        self.ensure_one()
        for fname in ('version_id', 'contract_id'):
            if fname in self._fields:
                rec = self[fname]
                if rec and getattr(rec, 'wage', 0.0):
                    return rec.wage
        emp = self.employee_id
        return emp.wage if emp and 'wage' in emp._fields else 0.0

    # ------------------------------------------------------------------
    # Suivi du net à payer par salarié
    #
    # Le compte 422000 enregistre au crédit le net de chaque bulletin et au
    # débit les règlements. Sur deux salariés, le solde suffit. Sur trente-
    # neuf, un solde nul peut resulter d'un salaire impayé compensé par un
    # trop-versé sur un autre : le solde ne le dit pas. Seul le tiers porté
    # par la ligne permet de répondre à « qui n'a pas été payé ».
    #
    # Odoo alimente le tiers d'une ligne de paie depuis le champ Partenaire
    # de la règle salariale — un tiers FIXE, qui convient à la CNSS ou au
    # Trésor, jamais à l'employé, qui change a chaque bulletin. D'où ce
    # complément, posé après la validation.
    # ------------------------------------------------------------------
    def _bj_employee_partner(self):
        """Le contact du salarié, tel qu'Odoo le rattache à sa fiche."""
        self.ensure_one()
        employee = self.employee_id
        for champ in ('work_contact_id', 'address_home_id', 'private_address_id'):
            if champ in employee._fields and employee[champ]:
                return employee[champ]
        return self.env['res.partner']

    def _bj_stamp_net_partner(self):
        """Pose le salarié en tiers sur la ligne du net à payer.

        Le crochet est posé sur la validation, et non dans la fabrication des
        lignes : cette dernière passe par une méthode interne d'Odoo dont le
        nom a changé d'une version a l'autre. La validation, elle, est le
        chemin par lequel l'écriture naît — quelle que soit la version.

        L'opération est sans effet au second passage : on ne réécrit que les
        lignes dont le tiers diffère déjà.
        """
        for slip in self:
            if not slip.is_benin_structure or 'move_id' not in slip._fields:
                continue
            move = slip.move_id
            if not move:
                continue
            compte = (slip.company_id or self.env.company)._bj_net_payable_account()
            partner = slip._bj_employee_partner()
            if not compte or not partner:
                continue
            lignes = move.line_ids.filtered(
                lambda l: l.account_id == compte and l.partner_id != partner)
            if not lignes:
                continue
            try:
                lignes.write({'partner_id': partner.id})
            except Exception as error:
                # Une pièce déjà comptabilisée se laisse rarement modifier.
                # On ne fait pas échouer la paie pour autant : le tiers se
                # pose alors à la main, et le journal garde la trace.
                _logger.warning(
                    "Bulletin %s : tiers du net à payer non posé sur "
                    "l'écriture %s (%s).", slip.id, move.id, error)

    def action_validate(self):
        self._bj_check_solde_verifie()
        self._bj_check_exceptional_tax_is_fresh()
        res = super().action_validate()
        self._bj_stamp_net_partner()
        return res

    def action_payslip_done(self):
        self._bj_check_solde_verifie()
        self._bj_check_exceptional_tax_is_fresh()
        res = super().action_payslip_done()
        self._bj_stamp_net_partner()
        return res

    def _bj_has_contract(self):
        """ True si une version/contrat avec salaire est rattachée. """
        self.ensure_one()
        return self._bj_wage() > 0.0

    # Codes de prestation considérés comme absence NON rémunérée (déduite au prorata).
    # LEAVE90 = "Non payé" standard Odoo ; BJ_ABS = congé sans solde du module.
    # (LEAVE100 est un congé PAYÉ : il ne doit PAS être déduit.)
    _BJ_UNPAID_CODES = ('BJ_ABS', 'ABS', 'LEAVE90', 'UNPAID')

    def _bj_absence_days(self):
        """ Nombre de jours d'absence non rémunérée sur la période. """
        self.ensure_one()
        wd = self.worked_days_line_ids.filtered(lambda w: w.code in self._BJ_UNPAID_CODES)
        days = sum(wd.mapped('number_of_days'))
        if not days:
            hours = sum(wd.mapped('number_of_hours'))
            days = hours / 8.0 if hours else 0.0
        return days

    # Horaire mensuel légal au Bénin (40 h/semaine) pour le taux horaire.
    _BJ_MONTHLY_HOURS = 173.33

    # ------------------------------------------------------------------
    # Prorata d'entrée et de sortie
    #
    # Le prorata n'est pas un champ calculé : il est ÉCRIT sur le bulletin au
    # moment du calcul de la feuille, puis plus jamais touché. Un bulletin
    # validé garde donc le sien, quelles que soient les mises à jour du
    # module ou les changements de réglage — c'est la seule façon qu'un
    # bulletin payé ne bouge pas d'un franc.
    # ------------------------------------------------------------------
    bj_prorata_ratio = fields.Float(
        string="Prorata appliqué", default=1.0, digits=(12, 6),
        readonly=True, copy=False,
        help="1 pour un mois complet. 0,548387 pour un salarié embauché le "
             "15 mars, soit 17 jours sur 31.")
    bj_prorata_days = fields.Float(
        string="Jours payés", readonly=True, copy=False)
    bj_prorata_ref_days = fields.Float(
        string="Jours du mois", readonly=True, copy=False)
    bj_prorata_date_from = fields.Date(
        string="Payé du", readonly=True, copy=False,
        help="Premier jour réellement rémunéré : la date d'embauche quand "
             "elle tombe en cours de mois, sinon le premier jour de la période.")
    bj_prorata_date_to = fields.Date(
        string="Payé au", readonly=True, copy=False)
    bj_prorata_label = fields.Char(
        string="Détail du prorata", compute='_compute_bj_prorata_label')

    @api.depends('bj_prorata_ratio', 'bj_prorata_days', 'bj_prorata_ref_days',
                 'bj_prorata_date_from', 'bj_prorata_date_to')
    def _compute_bj_prorata_label(self):
        for slip in self:
            if (slip.bj_prorata_ratio or 1.0) >= 1.0 or not slip.bj_prorata_ref_days:
                slip.bj_prorata_label = False
                continue
            # La période affichée est celle réellement rémunérée — du jour
            # d'embauche, inclus, au dernier jour payé — et non la période du
            # bulletin, qui peut couvrir tout le mois.
            libelle = _(
                "prorata %(jours)s j / %(mois)s",
                jours=int(round(slip.bj_prorata_days)),
                mois=int(round(slip.bj_prorata_ref_days)))
            if slip.bj_prorata_date_from and slip.bj_prorata_date_to:
                libelle = "%s, du %s au %s" % (
                    libelle,
                    slip.bj_prorata_date_from.strftime('%d/%m'),
                    slip.bj_prorata_date_to.strftime('%d/%m'))
            slip.bj_prorata_label = libelle

    def _bj_contract_bounds(self):
        """Début et fin du contrat, tolérants aux modèles d'Odoo.

        En 19.0 les contrats sont devenus des versions ; selon les bases, la
        date utile s'appelle `contract_date_start`, `date_start` ou
        `date_version`. On prend la première renseignée, et à défaut la
        première date de contrat de la fiche employé.
        """
        self.ensure_one()
        debut = fin = False
        rec = False
        for fname in ('version_id', 'contract_id'):
            if fname in self._fields and self[fname]:
                rec = self[fname]
                break
        if rec:
            for fname in ('contract_date_start', 'date_start', 'date_version'):
                if fname in rec._fields and rec[fname]:
                    debut = rec[fname]
                    break
            for fname in ('contract_date_end', 'date_end'):
                if fname in rec._fields and rec[fname]:
                    fin = rec[fname]
                    break
        if not debut:
            employee = self.employee_id
            for fname in ('first_contract_date', 'contract_date_start'):
                if fname in employee._fields and employee[fname]:
                    debut = employee[fname]
                    break
        return debut, fin

    def _bj_prorata_values(self):
        """(ratio, jours payés, jours de référence) du bulletin.

        Le prorata se déduit de l'intersection entre la période du bulletin
        et les dates du contrat — et non de la seule période du bulletin. Un
        bulletin qui couvre tout le mois pour un salarié embauché le 15 doit
        être proratisé lui aussi.
        """
        self.ensure_one()
        entier = (1.0, 0.0, 0.0, self.date_from, self.date_to)
        if not self.is_benin_structure or not self.date_from or not self.date_to:
            return (1.0, 0.0, 0.0, False, False)
        debut_contrat, fin_contrat = self._bj_contract_bounds()
        debut = max(self.date_from, debut_contrat) if debut_contrat else self.date_from
        fin = min(self.date_to, fin_contrat) if fin_contrat else self.date_to
        if fin < debut:
            return (0.0, 0.0, 0.0, debut, fin)

        company = self.company_id or self.env.company
        premier_du_mois = self.date_from.replace(day=1)
        dernier_du_mois = (self.date_to.replace(day=1)
                           + relativedelta(months=1, days=-1))
        jours_du_mois = (dernier_du_mois - premier_du_mois).days + 1
        jours_payes = (fin - debut).days + 1

        # Mois entier : on ne proratise pas, et surtout on n'introduit pas
        # d'arrondi là où le salaire est dû en totalité.
        if debut <= premier_du_mois and fin >= dernier_du_mois:
            return entier

        if company.bj_prorata_basis == 'thirty':
            reference = 30.0
            jours_payes = min(jours_payes, 30.0)
        else:
            reference = float(jours_du_mois)
        ratio = max(0.0, min(1.0, jours_payes / reference)) if reference else 1.0
        return (ratio, float(jours_payes), reference, debut, fin)

    # Un bulletin définitif ne se reproratise pas : son prorata est son
    # histoire.
    _BJ_PRORATA_STATES = ('draft', 'verify')

    def _bj_refresh_prorata(self):
        for slip in self.filtered(lambda s: s.state in s._BJ_PRORATA_STATES):
            ratio, jours, reference, debut, fin = slip._bj_prorata_values()
            slip.bj_prorata_ratio = ratio
            slip.bj_prorata_days = jours
            slip.bj_prorata_ref_days = reference
            slip.bj_prorata_date_from = debut or False
            slip.bj_prorata_date_to = fin or False
        return True

    def compute_sheet(self):
        # Avant le calcul des lignes : elles en dépendent toutes.
        self._bj_refresh_prorata()
        self._bj_invalidate_exceptional_tax()
        # La fin de contrat vit sur la version, dont on ne peut pas citer les
        # champs en dependance : leurs noms varient selon les bases, et une
        # dependance sur un champ inexistant empeche le module de se charger.
        self.env.add_to_compute(self._fields['bj_is_solde_tout_compte'], self)
        self.env.add_to_compute(self._fields['bj_solde_date_fin'], self)
        self._bj_prefill_conges()
        self._bj_fige_13m()
        resultat = super().compute_sheet()
        # Apres le calcul : la decomposition doit decrire les lignes qui
        # viennent d'etre produites, pas celles d'avant.
        self._bj_fige_its_126()
        return resultat

    def _bj_invalidate_exceptional_tax(self):
        """Redemande le calcul de l'impôt des rémunérations exceptionnelles.

        L'article 126 fait dépendre cet impôt d'AUTRES bulletins : la paie
        ordinaire du même mois et les douze bulletins précédents. Odoo ne
        peut pas en faire des dépendances — on ne déclare pas de dépendance
        sur des enregistrements voisins. Sans cette invalidation explicite,
        recalculer un bulletin reproduit la valeur d'hier : c'est ainsi qu'un
        ITS est resté à zéro après la suppression des bulletins en doublon
        qui l'avaient annulé.
        """
        exceptionnels = self.filtered(
            lambda s: s.is_benin_structure and s._bj_is_exceptional())
        if exceptionnels:
            self.env.add_to_compute(
                self._fields['its_tax_amount'], exceptionnels)
        return True

    def _bj_check_exceptional_tax_is_fresh(self):
        """Refuse de valider une rémunération exceptionnelle au calcul périmé.

        Dernier filet : un bulletin calculé hier, puis validé aujourd'hui
        après qu'un autre bulletin du même salarié a changé, porterait un
        impôt que le module ne reproduit plus. Mieux vaut un refus explicite
        qu'une déclaration fondée sur un montant que personne ne retrouve.
        """
        for slip in self:
            # Sans ligne, il n'y a rien de périmé a comparer : un bulletin
            # jamais calculé ne doit pas être refuse au nom de l'article 126.
            if not (slip.is_benin_structure and slip._bj_is_exceptional()
                    and slip.line_ids):
                continue
            porte = sum(abs(line.total) for line in slip.line_ids
                        if line.code == 'ITS')
            slip._bj_invalidate_exceptional_tax()
            attendu = slip.its_tax_amount
            if abs(porte - attendu) >= 1.0:
                raise ValidationError(_(
                    "Bulletin %(nom)s : l'ITS porté par la ligne "
                    "(%(porte)s) ne correspond plus au calcul de l'article "
                    "126 (%(attendu)s). Un autre bulletin de ce salarié a "
                    "changé depuis le dernier calcul. Recalculez le "
                    "bulletin avant de le valider.",
                    nom=slip.display_name,
                    porte=int(round(porte)), attendu=int(round(attendu))))
        return True

    # ------------------------------------------------------------------
    # Montants effectivement payés, prorata compris
    # ------------------------------------------------------------------
    def _bj_prorata(self):
        self.ensure_one()
        return self.bj_prorata_ratio if self.bj_prorata_ratio else 1.0

    # ------------------------------------------------------------------
    # Treizième mois — gratification annuelle, article 126-2 c
    #
    # La case du lot ajoute une LIGNE au bulletin du mois : la règle dédiée
    # PRIME_13M, qui porte la charge au 661200. Le bulletin porte ici le
    # prorata et, au besoin, le montant imposé. Le salarié reçoit un seul
    # document, qui dit à la fois son salaire et sa gratification.
    # ------------------------------------------------------------------
    bj_13m_months = fields.Float(
        string="Mois de présence (13ème mois)", default=0.0,
        help="Nombre de mois de présence sur l'année civile, qui proratise "
             "la gratification : montant = salaire mensuel × mois ÷ 12. "
             "Laissé à 0, le module le calcule depuis la date d'embauche, "
             "les mois incomplets comptés en trentièmes.")
    bj_13m_amount = fields.Monetary(
        string="Treizième mois (montant forcé)", default=0.0,
        help="Montant SAISI à la main, pour forcer le calcul. Renseigné, il "
             "prime sur le prorata. Laissé à 0 — le cas normal — le montant "
             "est calculé et se lit dans « montant retenu » ci-dessous.")
    # Champs de RESULTAT. L'annexe DGI-CNSS et le recu pour solde de tout
    # compte lisent des champs, pas des lignes de calcul : tant que la
    # gratification n'existait que sous forme de ligne, elle ne les
    # atteignait pas. Le champ de saisie ci-dessus ne pouvait pas en tenir
    # lieu -- il vaut zero des que personne ne force rien.
    bj_13m_montant = fields.Monetary(
        string="Treizième mois (montant retenu)", readonly=True, copy=False,
        help="Gratification effectivement portée par ce bulletin, figée au "
             "calcul. C'est ce montant que lisent l'annexe et le reçu.")
    bj_13m_mois_retenus = fields.Float(
        string="Treizième mois (mois retenus)", readonly=True, copy=False,
        help="Mois de présence retenus pour le prorata, figés au calcul.")

    # Decomposition de l'impot attenue de l'article 126-3. Le bulletin
    # n'affiche qu'une ligne « ITS » : ni le salaire moyen qui l'a produit,
    # ni le reglage applique. Or la lecture du « salaire moyen des douze
    # derniers mois » fait l'objet d'un rescrit aupres de la DGI, et si la
    # reponse impose l'autre lecture il faudra chiffrer une regularisation
    # bulletin par bulletin. La decomposition se fige donc au calcul.
    bj_its_126_moyen = fields.Monetary(
        string="Article 126 — salaire moyen retenu", readonly=True,
        copy=False)
    bj_its_126_total = fields.Monetary(
        string="Article 126 — total des rémunérations du mois",
        readonly=True, copy=False)
    bj_its_126_impot = fields.Monetary(
        string="Article 126 — impôt atténué", readonly=True, copy=False)
    bj_its_126_detail = fields.Text(
        string="Article 126 — décomposition", readonly=True, copy=False,
        help="Comment l'impôt du mois a été obtenu, et sous quel réglage. "
             "Conservé pour documenter la décision et chiffrer, le cas "
             "échéant, une régularisation.")

    def _bj_is_13th_month(self):
        """True si le bulletin appartient à un lot de 13ème ou 14ème mois."""
        self.ensure_one()
        run = self.payslip_run_id
        return bool(run and (run.is_13th_month or run.is_14th_month))

    def _bj_13m_months_presence(self):
        """Mois de présence sur l'année civile du bulletin.

        Un mois incomplet — entrée ou sortie en cours de mois — vaut la
        fraction que lui donne la convention de prorata de la société, celle
        qui a servi au bulletin de ce mois-là. C'est ce qui garantit que la
        gratification vaut exactement un douzième de la rémunération de
        l'année : une salariée embauchée le 15 mars et payée 350 000 F a
        perçu 2 641 935 F sur l'année, et sa gratification ressort à
        220 161 F, soit ce total divisé par douze.

        Introduire ici les trentièmes alors que le bulletin de mars suit les
        jours calendaires ferait cohabiter deux règles dans le même module,
        et la gratification cesserait de se rapprocher de la paie.
        """
        self.ensure_one()
        if not self.date_to:
            return 12.0
        debut_annee = self.date_to.replace(month=1, day=1)
        debut_contrat, fin_contrat = self._bj_contract_bounds()
        debut = max(debut_annee, debut_contrat) if debut_contrat else debut_annee
        fin = min(self.date_to, fin_contrat) if fin_contrat else self.date_to
        if fin < debut:
            return 0.0
        company = self.company_id or self.env.company
        mois = 0.0
        curseur = debut.replace(day=1)
        while curseur <= fin:
            dernier = curseur + relativedelta(months=1, days=-1)
            depuis = max(debut, curseur)
            jusqua = min(fin, dernier)
            jours = (jusqua - depuis).days + 1
            jours_du_mois = (dernier - curseur).days + 1
            if jours >= jours_du_mois:
                mois += 1.0
            elif company.bj_prorata_basis == 'thirty':
                mois += min(jours, 30.0) / 30.0
            else:
                mois += jours / float(jours_du_mois)
            curseur += relativedelta(months=1)
        # Six decimales et non quatre : l'arrondi des mois se propage au
        # montant. A quatre decimales, Lola ressortait a 220 162 F au lieu de
        # 220 161 F, le douzieme exact de sa remuneration de l'annee — et
        # c'est ce douzieme que le comptable recalcule pour controler.
        return min(12.0, round(mois, 6))

    # Primes contractuelles permanentes : celles que le salarié perçoit
    # chaque mois au titre de son contrat. Les primes variables — émulation,
    # spéciale, diverses — et les indemnités de rupture n'en sont pas, et la
    # gratification ne se calcule jamais sur elle-même.
    # Prime du bulletin -> reglage de societe qui decide si elle entre
    # dans l'assiette de la gratification.
    _BJ_13M_PRIMES = (
        ('prime_anciennete', 'bj_13m_prime_anciennete'),
        ('prime_responsabilite', 'bj_13m_prime_responsabilite'),
        ('prime_caisse', 'bj_13m_prime_caisse'),
        ('prime_logement', 'bj_13m_prime_logement'),
        ('prime_transport', 'bj_13m_prime_transport'),
        ('prime_rendement', 'bj_13m_prime_rendement'),
    )

    def _bj_13m_assiette(self):
        """Assiette mensuelle de la gratification.

        « Salaire mensuel » se lit de deux façons, et l'écart n'est pas
        mince : salaire de base seul, ou salaire de base augmenté de telle
        ou telle prime permanente. Chaque prime répond à une question de
        contrat distincte — une indemnité qui rembourse un frais ne rémunère
        pas le travail, une prime variable ne doit pas faire dépendre la
        gratification d'un seul mois — et la réponse peut différer d'une
        société à l'autre. Le choix se fait donc prime par prime, dans les
        paramètres, et non dans une convention cachée ici.

        Jamais dans l'assiette, dans les deux cas : les avantages en nature,
        les primes variables du mois, les indemnités de rupture et la
        gratification elle-même — l'y faire entrer rendrait le calcul
        circulaire.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        assiette = self._bj_base_salary()
        for prime, reglage in self._BJ_13M_PRIMES:
            if company[reglage]:
                assiette += self[prime] or 0.0
        return assiette

    def _bj_fige_13m(self):
        """Inscrit sur le bulletin la gratification qu'il porte.

        La ligne PRIME_13M dit le montant, mais une ligne ne se declare pas :
        l'annexe DGI-CNSS et le recu pour solde de tout compte lisent des
        CHAMPS. Le calcul les pose donc, et les retire quand la gratification
        n'est plus due -- une date de fin de contrat corrigee, un droit
        decoche -- pour qu'ils ne survivent jamais a leur ligne.
        """
        for slip in self:
            if slip.state not in ('draft', 'verify'):
                continue
            montant = slip._bj_13m_value()
            slip.bj_13m_montant = montant
            slip.bj_13m_mois_retenus = (
                (slip.bj_13m_months or slip._bj_13m_months_presence())
                if montant else 0.0)
        return True

    def _bj_13m_label(self):
        """Libellé de la ligne de gratification, prorata compris."""
        self.ensure_one()
        if self.bj_13m_amount:
            return _("Treizième mois")
        mois = self.bj_13m_months or self._bj_13m_months_presence()
        if mois and mois < 12.0:
            entier = int(mois)
            affiche = str(entier) if abs(mois - entier) < 0.01 else (
                ("%.2f" % mois).rstrip('0').rstrip('.'))
            return _("Treizième mois (%(mois)s mois sur 12)", mois=affiche)
        return _("Treizième mois")

    def _bj_13m_du(self):
        """Ce bulletin doit-il porter la gratification ?

        Deux déclenchements, de natures différentes, et il faut les tenir
        séparés.

        Le versement COLLECTIF — le treizième mois de décembre, versé à tout
        le monde en même temps — se commande en cochant la case du lot.

        Le DÉPART — un salarié qui s'en va emporte le prorata de l'année
        courante sur son solde de tout compte — se déclenche tout seul, à la
        date de fin de contrat, et ne regarde que le partant.

        Les avoir confondus obligeait, pour servir un départ, à cocher la
        case du lot : la gratification tombait alors sur tous les bulletins
        du mois, et il fallait décocher le droit des collègues pour les en
        priver. Le traitement du départ d'un salarié ne doit modifier ni la
        nature ni le calcul du bulletin d'un autre.

        Le droit reste un droit : décoché sur la fiche, il n'y a pas de
        gratification, ni au départ ni en décembre — mais la paie du mois
        est due dans les deux cas.
        """
        self.ensure_one()
        if not (self._bj_is_13th_month() or self.bj_is_solde_tout_compte):
            return False
        employe = self.employee_id
        if 'bj_13m_eligible' in employe._fields and not employe.bj_13m_eligible:
            return False
        return True

    def _bj_13m_value(self):
        """Montant de la gratification : saisie manuelle, sinon prorata."""
        self.ensure_one()
        if not self._bj_13m_du():
            return 0.0
        if self.bj_13m_amount:
            return self._bj_round(self.bj_13m_amount)
        mois = self.bj_13m_months or self._bj_13m_months_presence()
        ratio = max(0.0, min(1.0, mois / 12.0)) if mois else 1.0
        return self._bj_round(self._bj_13m_assiette() * ratio)

    # ------------------------------------------------------------------
    # Solde de tout compte
    #
    # Un depart est une operation rare : celui qui etablit le bulletin ne l'a
    # souvent pas fait depuis des mois. Le bulletin se qualifie donc tout
    # seul, et montre ce qui reste a verifier plutot que d'attendre qu'on y
    # pense. Il ne se valide pas pour autant, et n'archive personne : ces
    # deux operations restent des gestes separes et volontaires.
    # ------------------------------------------------------------------
    bj_is_solde_tout_compte = fields.Boolean(
        string="Solde de tout compte", store=True,
        compute='_compute_bj_solde_tout_compte',
        help="Posé automatiquement dès que la fin effective du contrat tombe "
             "dans la période du bulletin. Ni case à cocher sur le lot, ni "
             "lot distinct : c'est la date de fin qui décide.")
    bj_solde_date_fin = fields.Date(
        string="Fin de contrat", store=True,
        compute='_compute_bj_solde_tout_compte')
    bj_solde_verifie = fields.Boolean(
        string="Éléments de départ vérifiés", tracking=True, copy=False,
        help="À cocher après avoir examiné chaque rubrique de la liste. Tant "
             "qu'elle ne l'est pas, le bulletin ne peut pas être validé : une "
             "rubrique à zéro n'est pas une absence de droit, c'est une "
             "rubrique que personne n'a encore regardée.\n"
             "CETTE CASE EST LE SEUL VERROU. Les écarts signalés plus haut — "
             "compteur de congés incomplet, mois sans bulletin, motif de "
             "rupture absent — sont chiffrés et affichés, mais ils "
             "n'empêchent pas de cocher. La cocher malgré eux est une "
             "décision, et elle est tracée : c'est votre contrôle qui tient "
             "lieu de garde-fou, non le logiciel.")
    bj_solde_checklist = fields.Html(
        string="Éléments du départ", compute='_compute_bj_solde_checklist')
    # Dernier montant que le module a lui-meme inscrit dans l'indemnite de
    # conges. Tant que le champ vaut encore ce chiffre, personne ne l'a
    # repris : le prereemplissage peut donc suivre un compteur corrige. Des
    # qu'il en differe, c'est une saisie, et on n'y touche plus.
    bj_conges_prerempli = fields.Monetary(
        string="Indemnité de congés préremplie", copy=False, readonly=True)

    @api.depends('date_from', 'date_to', 'employee_id', 'version_id',
                 'is_benin_structure')
    def _compute_bj_solde_tout_compte(self):
        for slip in self:
            fin = False
            if slip.is_benin_structure and slip.date_from and slip.date_to:
                _debut, fin_contrat = slip._bj_contract_bounds()
                if fin_contrat and slip.date_from <= fin_contrat <= slip.date_to:
                    fin = fin_contrat
            slip.bj_solde_date_fin = fin
            slip.bj_is_solde_tout_compte = bool(fin)

    # Rubriques du depart : champ du bulletin, libelle, et ce qu'il faut dire
    # quand le montant est a zero.
    _BJ_SOLDE_RUBRIQUES = (
        ('bj_indemnite_conges_rupture',
         "Indemnité compensatrice de congés acquis et non pris",
         "Code du travail : douzième des rémunérations des douze mois "
         "précédents, hors primes de rendement et remboursements de frais."),
        ('bj_indemnite_preavis', "Indemnité de préavis",
         "Due ou non selon le motif de la rupture."),
        ('bj_indemnite_fin_carriere',
         "Indemnité de licenciement ou de fin de carrière",
         "Due ou non selon le motif et l'ancienneté."),
        ('bj_prime_depart_volontaire', "Prime de départ volontaire",
         "Applicable à un départ négocié."),
    )

    def _compute_bj_solde_checklist(self):
        """Liste de ce qui reste a examiner avant de valider un depart.

        Elle existe pour une raison precise, et le cahier des charges la dit :
        une valeur a zero ne doit pas s'assimiler a une absence de droit.
        Tant que les regles par motif de rupture ne sont pas arretees, aucun
        montant n'est prerempli -- c'est exactement le moment ou un oubli
        passe inapercu.
        """
        for slip in self:
            if not slip.bj_is_solde_tout_compte:
                slip.bj_solde_checklist = False
                continue
            lignes = []
            a_examiner = 0
            for champ, libelle, motif in slip._BJ_SOLDE_RUBRIQUES:
                montant = slip[champ] or 0.0
                # Dire « à examiner » indique qu'il faut regarder, pas ce
                # qu'on doit y trouver. Là où la règle est connue, on affiche
                # le montant attendu et de quoi le refaire à la main.
                repere = slip._bj_solde_repere(champ)
                if montant:
                    lignes.append(
                        '<li><b>%s</b> : %s%s</li>'
                        % (escape(libelle), slip._bj_format_montant(montant),
                           repere))
                else:
                    a_examiner += 1
                    lignes.append(
                        '<li class="text-warning"><b>%s</b> — à examiner. '
                        '<span class="text-muted">%s</span>%s</li>'
                        % (escape(libelle), escape(motif), repere))

            # Sans motif de rupture, aucune des trois indemnites restantes
            # ne peut etre chiffree : c'est donc un point a examiner, au meme
            # titre qu'un montant absent.
            motif = slip.employee_id.departure_reason_id
            if not motif:
                a_examiner += 1
                lignes.append(
                    '<li class="text-warning"><b>Motif de la rupture</b> — '
                    'non renseigné. <span class="text-muted">Les indemnités '
                    'de préavis et de licenciement en dépendent : il se '
                    'saisit sur la fiche du salarié.</span></li>')
            else:
                lignes.append(
                    '<li><b>Motif de la rupture</b> — %s%s</li>'
                    % (escape(motif.display_name),
                       '' if getattr(motif, 'bj_code', False) else Markup(
                           ' <span class="text-warning">(sans code béninois : '
                           'les règles ne pourront pas s\'y rattacher)</span>')))

            # Le compteur de congés apparaît toujours, et jamais sous la
            # forme d'un solde nul silencieux : c'est lui qui chiffrera
            # l'indemnité, et l'automatisation doit faciliter son
            # contrôle, pas le supprimer. Trois cas, trois messages.
            societe = slip.company_id or slip.env.company
            conges = slip._bj_leaves() if hasattr(slip, '_bj_leaves') else {}
            if not societe.bj_paid_leave_type_id:
                a_examiner += 1
                lignes.append(
                    '<li class="text-danger"><b>Compteur de congés</b> — '
                    'aucun type de congé payé n\'est désigné dans les '
                    'paramètres de la société : le compteur ne peut pas être '
                    'lu. Ce n\'est pas un solde nul.</li>')
            elif conges.get('sans_allocation'):
                a_examiner += 1
                lignes.append(
                    '<li class="text-danger"><b>Compteur de congés</b> — '
                    'aucune allocation enregistrée pour ce salarié. '
                    'Ce n\'est pas un solde nul : le compteur est à '
                    'reprendre avant de chiffrer l\'indemnité.</li>')
            else:
                # Le solde enregistre repond-il de la periode ? Deux
                # questions distinctes : la couverture commence-t-elle a
                # temps, et les jours correspondent-ils aux droits que la
                # periode ouvre. Une allocation qui demarre cinq mois apres
                # l'embauche peut porter un nombre de jours plausible --
                # c'est ainsi qu'un jour manquait, soit 14 583 F.
                alertes = slip._bj_conges_alertes(conges)
                detail = (
                    '<b>Compteur de congés</b> — %s j acquis, %s j pris, '
                    'solde <b>%s j</b>.'
                    % (slip._bj_fmt_jours(conges.get('acquis')),
                       slip._bj_fmt_jours(conges.get('pris')),
                       slip._bj_fmt_jours(conges.get('solde'))))
                if alertes:
                    a_examiner += 1
                    lignes.append(
                        '<li class="text-danger">%s<div class="small mt-1">'
                        '%s</div></li>'
                        % (detail, '<br/>'.join(escape(a) for a in alertes)))
                else:
                    lignes.append(
                        '<li>%s <span class="text-muted">À confronter au '
                        'compteur validé avant de chiffrer l\'indemnité.'
                        '</span></li>' % detail)

            entete = _(
                "Fin de contrat le %(date)s. Le salaire de la période est "
                "proratisé automatiquement ; les rubriques ci-dessous ne le "
                "sont pas.",
                date=slip.bj_solde_date_fin.strftime('%d/%m/%Y')
                if slip.bj_solde_date_fin else '')
            if a_examiner:
                # Dire ce que la case fait, et ce qu'elle ne fait pas. Nous
                # avions decrit ces alertes comme bloquantes ; elles ne le
                # sont pas, et le cabinet l'a constate en cochant. Un seul
                # verrou existe, et c'est l'operateur qui le leve.
                pied = _(
                    "%(nombre)s rubrique(s) à examiner. Un montant à zéro "
                    "n'est pas une absence de droit : c'est une rubrique que "
                    "personne n'a encore regardée. Ces constats n'empêchent "
                    "pas de cocher « Éléments de départ vérifiés » : cocher "
                    "malgré eux est une décision, qui reste tracée sur le "
                    "bulletin.", nombre=a_examiner)
                classe = 'alert alert-warning'
            else:
                pied = _("Toutes les rubriques portent un montant.")
                classe = 'alert alert-info'
            slip.bj_solde_checklist = Markup(
                '<div class="%s" role="alert">%s<ul class="mb-0 mt-2">%s</ul>'
                '<div class="mt-2">%s</div></div>'
            ) % (classe, escape(entete), Markup(''.join(lignes)), escape(pied))

    # Article 165 : « une allocation au moins égale au douzième des salaires
    # et indemnités perçus au cours des douze mois précédant le départ en
    # congé », avec des exclusions expresses. Les deux que le cabinet a
    # nommées : les primes de rendement et les remboursements de frais.
    _BJ_CONGES_EXCLUS = ('OTHER_ALW', 'TRANSPORT')
    # Ne sont pas des rémunérations perçues par le salarié : les sous-totaux,
    # qui compteraient deux fois, et les charges patronales.
    _BJ_CONGES_HORS_BASE = (
        'GROSS', 'NET', 'TOTAL_AI', 'BASE_COTISABLE',
        'CNSS_P', 'CNSS_PENSION', 'CNSS_PF', 'CNSS_ATMP', 'AMO_P', 'VPS',
        # Les indemnités de rupture ne sont pas des salaires perçus au cours
        # des douze mois : elles SONT le paiement du départ. Les écarter règle
        # la circularité à sa source — l'indemnité de congés se nourrirait
        # sinon d'elle-même — et permet au bulletin du mois de sortie
        # d'entrer dans la base, ce que le texte impose.
        'IND_CARRIERE', 'PRIME_DEPART', 'IND_PREAVIS', 'IND_CONGES_RUPT',
        # La gratification non plus n'est pas un salaire perçu au cours des
        # douze mois : l'y laisser nourrirait l'indemnité d'un douzième
        # d'elle-même, sur le bulletin du départ comme sur celui de décembre.
        'PRIME_13M',
    )

    def _bj_conges_mois_courant(self):
        """Contribution du bulletin en cours à l'assiette de l'article 165.

        Le mois de sortie compte dans la période de référence — le texte
        l'impose — mais l'assiette se lit sur les LIGNES des bulletins, et
        celles du mois en cours n'existent pas encore au moment où l'on
        prérenseigne l'indemnité. Le mois comptait donc pour zéro, et un
        départ d'octobre donnait 240 000 / 12 au lieu de 360 000 / 12 : deux
        mois de salaire au lieu de trois.

        On reconstruit sa contribution à partir des mêmes éléments que les
        lignes, et avec les mêmes exclusions : ni les indemnités de rupture,
        qui SONT le paiement du départ, ni la gratification. Renvoie le
        couple (retenu, écarté), pour que le détail affiché reste exact.
        """
        self.ensure_one()
        brut = max(0.0, self._bj_base_salary_paye() - self._bj_absence_amount())
        brut += self._bj_primes_fixes_payees()
        brut += self._bj_total_avantages()
        brut += (self._bj_prime_emulation()
                 + self._bj_primes_diverses()
                 + self._bj_prime_speciale())
        brut += self._bj_montant_heures_sup() + self._bj_overtime_amount()
        # Les mêmes rubriques que _BJ_CONGES_EXCLUS : le remboursement d'un
        # frais de transport et la prime de rendement, variable par nature.
        ecarte = (self._bj_prime_payee('prime_transport')
                  + self._bj_prime_payee('prime_rendement'))
        return (max(0.0, brut - ecarte), ecarte)

    def _bj_prefill_conges(self):
        """Inscrit l'indemnite de conges tant que personne ne l'a touchee.

        Le cahier des charges demande des montants « preremplis et modifiables
        avec tracabilite ». Le prereemplissage s'arrete des qu'un montant a ete
        saisi ou que les elements du depart ont ete confirmes : on ne reecrit
        jamais par-dessus une decision humaine. Le champ etant sous suivi,
        toute reprise reste lisible dans le fil du bulletin.

        Les trois autres rubriques restent a zero : leurs regles dependent du
        motif de rupture, et les prereemplir reviendrait a inventer un droit.
        """
        for slip in self:
            if slip.state not in ('draft', 'verify'):
                continue
            # Une date de debauchage saisie par erreur accrochait au bulletin
            # une indemnite qu'aucun recalcul n'effacait : l'indicateur
            # repassait a faux, les 151 109 F restaient, et le brut avec eux.
            # Le module retire ce qu'il a pose -- et seulement cela : un
            # montant repris a la main reste une decision humaine.
            if not slip.bj_is_solde_tout_compte:
                if slip.bj_conges_prerempli:
                    pose = slip.bj_conges_prerempli
                    if abs((slip.bj_indemnite_conges_rupture or 0.0)
                           - pose) <= 0.5:
                        slip.bj_indemnite_conges_rupture = 0.0
                    slip.bj_conges_prerempli = 0.0
                continue
            if slip.bj_solde_verifie:
                continue
            # Un montant present qui ne vient pas de nous est une saisie : on
            # s'arrete. S'il vient de nous, il peut suivre un compteur ou une
            # remuneration corriges depuis.
            saisi = slip.bj_indemnite_conges_rupture
            if saisi and abs(saisi - (slip.bj_conges_prerempli or 0.0)) > 0.5:
                continue
            reference = slip._bj_conges_reference() or {}
            montant = reference.get('montant') or 0.0
            if montant > 0 and abs(montant - saisi) > 0.5:
                slip.bj_indemnite_conges_rupture = montant
                slip.bj_conges_prerempli = montant
        return True

    def _bj_conges_alertes(self, conges=None):
        """Ce qui empêche de tenir le solde enregistré pour acquis.

        Le montant de l'indemnité repose sur ce solde. Trois choses doivent
        donc se vérifier, et se dire quand elles ne tiennent pas : que la
        couverture du compteur commence au plus tard avec la période de
        référence, que les jours enregistrés correspondent aux droits que
        cette période ouvre, et qu'il reste un solde à indemniser.

        Renvoie une liste de phrases, vide quand tout concorde. Chacune
        ajoute une rubrique à examiner : le bulletin ne se valide pas tant
        qu'on ne les a pas regardées.
        """
        self.ensure_one()
        if conges is None:
            conges = self._bj_leaves() if hasattr(self, '_bj_leaves') else {}
        reference = self._bj_conges_reference() or {}
        if not reference:
            return []
        alertes = []
        debut_alloc = conges.get('debut_allocation')
        debut_ref = reference.get('debut')
        if debut_alloc and debut_ref and debut_alloc > debut_ref:
            alertes.append(
                "La couverture du compteur commence le %s, alors que la "
                "période de référence s'ouvre le %s : les droits des mois "
                "antérieurs peuvent manquer au solde."
                % (debut_alloc.strftime('%d/%m/%Y'),
                   debut_ref.strftime('%d/%m/%Y')))
        droits = reference.get('jours_periode') or 0.0
        solde = conges.get('solde') or 0.0
        pris = conges.get('pris') or 0.0
        if droits and abs(solde + pris - droits) >= 0.5:
            alertes.append(
                "La période ouvre %s j de droits ; le compteur en porte %s "
                "(%s j de solde et %s j pris), soit un écart de %s j — "
                "%s d'indemnité."
                % (self._bj_fmt_jours(droits),
                   self._bj_fmt_jours(solde + pris),
                   self._bj_fmt_jours(solde), self._bj_fmt_jours(pris),
                   self._bj_fmt_jours(abs(droits - solde - pris)),
                   self._bj_format_montant(
                       abs(droits - solde - pris)
                       * (reference.get('valeur_jour') or 0.0))))
        if not solde:
            alertes.append(
                "Le solde est nul : aucune indemnité ne sera préremplie. "
                "Si des congés restent dus, le compteur est à reprendre.")
        return alertes

    def _bj_conges_reference(self):
        """Indemnité compensatrice de congés, au sens de l'article 165.

        Calculée sur l'historique réel — ce qui a été perçu — et non sur une
        assiette théorique : c'est ce que dit le texte, et c'est ce qui se
        retrouve pièce en main. Le détail renvoyé permet de refaire le calcul
        sans le module : période de référence, bulletins retenus, rémunération
        prise en compte, montant écarté, droits acquis et jours déjà pris.

        Ce montant ne s'écrit pas dans le bulletin. Tant que la liste des
        rubriques incluses n'est pas arrêtée et que les compteurs ne sont pas
        vérifiés, c'est un repère et non une décision.
        """
        self.ensure_one()
        societe = self.company_id or self.env.company
        fin = self.bj_solde_date_fin or self.date_to
        if not (fin and self.employee_id):
            return {}
        # La periode de reference se construit sur le CONTRAT : la
        # remuneration percue est un fait, pas un etat de workflow. Douze mois
        # au plus, et jamais avant l'embauche.
        fenetre = fin - relativedelta(months=12) + relativedelta(days=1)
        debut_contrat, _fin_contrat = self._bj_contract_bounds()
        debut = max(fenetre, debut_contrat) if debut_contrat else fenetre
        if debut > fin:
            return {}
        mois_presence = self._bj_mois_de_presence(debut, fin)

        trouves = self.search([
            ('employee_id', '=', self.employee_id.id),
            ('company_id', '=', self.company_id.id),
            ('date_to', '>=', debut),
            ('date_to', '<=', fin),
            ('state', '!=', 'cancel'),
        ], order='id desc')
        # Un mois compte une fois. Deux bulletins sur la meme periode -- un
        # essai reste a cote du vrai, un recalcul abandonne -- compteraient la
        # remuneration deux fois et gonfleraient l'allocation. Le valide prime
        # sur le brouillon, comme pour le bulletin ordinaire de l'article 126.
        par_periode = {}
        for bulletin in trouves:
            cle = (bulletin.date_from, bulletin.date_to)
            retenu_avant = par_periode.get(cle)
            if retenu_avant is None:
                par_periode[cle] = bulletin
            elif (bulletin.state in ('done', 'paid')
                  and retenu_avant.state not in ('done', 'paid')):
                par_periode[cle] = bulletin
        bulletins = self.browse([b.id for b in par_periode.values()])
        doublons = len(trouves) - len(bulletins)
        retenu = ecarte = 0.0
        for bulletin in bulletins:
            # Le bulletin en cours n'a pas encore ses lignes tant qu'il n'est
            # pas calculé. Les lire donnerait zéro et amputerait l'assiette
            # du mois de sortie — celui-là meme qui ouvre le droit. On
            # reconstruit sa contribution ; les autres se lisent sur leurs
            # lignes, qui sont de l'histoire.
            if bulletin == self and not bulletin.line_ids:
                mois_retenu, mois_ecarte = self._bj_conges_mois_courant()
                retenu += mois_retenu
                ecarte += mois_ecarte
                continue
            for ligne in bulletin.line_ids:
                if ligne.total <= 0 or ligne.code in self._BJ_CONGES_HORS_BASE:
                    continue
                if ligne.code in self._BJ_CONGES_EXCLUS:
                    ecarte += ligne.total
                else:
                    retenu += ligne.total

        # Un mois de presence sans bulletin est une remuneration absente de
        # la base. L'ecart se mesure en MOIS -- un demi-mois absent doit se
        # voir, meme quand l'arrondi du nombre de bulletins tombe juste.
        couverts = sum(
            self._bj_mois_de_presence(max(debut, b.date_from),
                                      min(fin, b.date_to))
            for b in bulletins if b.date_from and b.date_to)
        manquants = max(0.0, round(mois_presence - couverts, 2))
        # Le signaler ne suffisait pas : le montant diminue etait prerempli
        # quand meme. Deux bulletins absents sur la periode d'une salariee
        # entree le 15 mars ramenaient l'assiette de 2 641 935 a 1 941 935 --
        # les 700 000 F de juin et juillet -- et son indemnite perdait un
        # quart. Le treizieme mois, lui, compte les MOIS de presence : meme
        # periode, deux chiffres. On valorise donc le mois absent au salaire
        # contractuel, ce qui realigne les deux assiettes.
        complement = 0.0
        if manquants > 0.0 and societe.bj_conges_mois_sans_bulletin == 'contrat':
            complement = self._bj_round(manquants * self._bj_base_salary())
            retenu += complement

        conges = self._bj_leaves() if hasattr(self, '_bj_leaves') else {}
        solde = conges.get('solde') or 0.0
        # Jours ouverts au titre de la periode observee. Le douzieme de la
        # remuneration de cette periode est l'allocation de CES jours : en
        # deduire la valeur du jour, qui ne depend pas de la duree observee,
        # puis l'appliquer au solde reel -- report des annees anterieures
        # compris, qui doit lui aussi etre indemnise.
        jours_periode = (societe.bj_leave_days_per_month or 0.0) * mois_presence
        valeur_jour = (retenu / 12.0 / jours_periode) if jours_periode else 0.0
        montant = valeur_jour * solde
        return {
            'debut': debut,
            'fin': fin,
            'bulletins': len(bulletins),
            'doublons': doublons,
            'mois_presence': mois_presence,
            'manquants': manquants,
            'complement': complement,
            'retenu': retenu,
            'ecarte': ecarte,
            'valeur_jour': valeur_jour,
            'jours_periode': jours_periode,
            'acquis': conges.get('acquis') or 0.0,
            'pris': conges.get('pris') or 0.0,
            'solde': solde,
            'montant': self._bj_round(montant),
        }

    def _bj_mois_de_presence(self, debut, fin):
        """Mois de presence entre deux dates, mois incomplets en fraction.

        Meme convention que le prorata de la societe, pour qu'un depart et un
        treizieme mois ne comptent pas les jours de deux facons differentes.
        """
        self.ensure_one()
        societe = self.company_id or self.env.company
        if not (debut and fin) or fin < debut:
            return 0.0
        mois = 0.0
        curseur = debut.replace(day=1)
        while curseur <= fin:
            dernier = curseur + relativedelta(months=1, days=-1)
            depuis = max(debut, curseur)
            jusqua = min(fin, dernier)
            jours = (jusqua - depuis).days + 1
            jours_du_mois = (dernier - curseur).days + 1
            if jours >= jours_du_mois:
                mois += 1.0
            elif societe.bj_prorata_basis == 'thirty':
                mois += min(jours, 30.0) / 30.0
            else:
                mois += jours / float(jours_du_mois)
            curseur += relativedelta(months=1)
        return round(mois, 6)

    def _bj_anciennete(self):
        """Ancienneté à la fin du contrat, en années et mois révolus.

        Elle ne chiffre aucune indemnité à elle seule — les règles par motif
        restent à arrêter — mais aucune ne se chiffre sans elle. C'est aussi
        celle qu'imprime l'en-tête du bulletin : un seul calcul, sinon le
        même document annonce deux anciennetés pour un même salarié.

        LA DATE DE DÉBUT EST CELLE DE L'EMBAUCHE, et non celle de la version
        de contrat en cours. _bj_contract_bounds() interroge la version
        d'abord et retomberait sur sa date de création : à la première
        modification de contrat, l'ancienneté repartirait de zéro — et avec
        elle le préavis et l'indemnité de licenciement. On reprend donc la
        recherche de l'en-tête, qui préfère la date d'embauche.
        """
        self.ensure_one()
        debut = False
        if hasattr(self, '_bj_version_info'):
            debut = (self._bj_version_info() or {}).get('date_start')
        if not debut:
            debut, _fin = self._bj_contract_bounds()
        fin = self.bj_solde_date_fin or self.date_to
        if not (debut and fin) or fin < debut:
            return {}
        # La date de fin est INCLUSE : un contrat du 01/08 au 31/10 dure
        # trois mois, pas deux. On raisonne donc sur le lendemain de la
        # sortie. Sans cela, l'anciennete etait amputee d'un mois pour tout
        # contrat finissant un dernier jour de mois -- et le meme ecran
        # annoncait « 3 mois de presence » juste au-dessus.
        lendemain = fin + relativedelta(days=1)
        mois = ((lendemain.year - debut.year) * 12
                + (lendemain.month - debut.month))
        if lendemain.day < debut.day:
            mois -= 1
        return {'debut': debut, 'fin': fin,
                'annees': max(0, mois) // 12, 'mois': max(0, mois) % 12}

    def _bj_conges_indemnises(self):
        """Jours de congés que CE bulletin indemnise.

        Le décompte des congés affichait « solde disponible 6 j » sur un
        bulletin qui indemnisait précisément ces six jours : le document
        laissait croire qu'ils restaient à prendre, alors qu'ils venaient
        d'être payés.

        Les jours se déduisent du montant réellement porté sur le bulletin,
        divisé par la valeur du jour — et non du compteur. C'est le montant
        qui a été payé : c'est lui qui fait foi, y compris lorsque
        l'indemnité a été corrigée à la main.
        """
        self.ensure_one()
        montant = sum(self.line_ids.filtered(
            lambda l: l.code == 'IND_CONGES_RUPT').mapped('total'))
        if montant <= 0:
            return 0.0
        reference = self._bj_conges_reference() or {}
        valeur = reference.get('valeur_jour') or 0.0
        if valeur <= 0:
            return 0.0
        return round(montant / valeur, 2)

    @staticmethod
    def _bj_fmt_jours(valeur):
        """Jours sans décimale inutile : « 4 » et non « 4,0 »."""
        valeur = valeur or 0.0
        return ('%.2f' % valeur).rstrip('0').rstrip('.').replace('.', ',')

    def _bj_solde_repere(self, champ):
        """Ce que l'on sait dire du montant attendu, rubrique par rubrique.

        Renvoie un fragment HTML déjà échappé, vide lorsqu'on ne sait rien
        d'utile. Mieux vaut ne rien afficher qu'afficher un chiffre dont la
        règle n'est pas arrêtée.
        """
        self.ensure_one()
        if champ == 'bj_indemnite_conges_rupture':
            ref = self._bj_conges_reference()
            if not ref or not ref.get('bulletins'):
                return Markup(
                    '<div class="text-muted small mt-1">Aucun bulletin validé '
                    'sur les douze mois précédents : l\'allocation de '
                    'l\'article 165 ne peut pas être calculée.</div>')
            # Dire ce qu'on a fait du mois absent, et non plus seulement
            # qu'il manque : le comptable doit pouvoir refaire le chiffre.
            if ref['manquants'] <= 0.05:
                manquants_txt = ''
            elif ref.get('complement'):
                manquants_txt = (
                    ' — %s mois de présence sans bulletin, valorisé(s) au '
                    'salaire contractuel pour %s'
                    % (self._bj_fmt_jours(ref['manquants']),
                       self._bj_format_montant(ref['complement'])))
            else:
                manquants_txt = (
                    ' — ATTENTION : %s mois de présence sans bulletin, la '
                    'rémunération correspondante manque à la base'
                    % self._bj_fmt_jours(ref['manquants']))
            return Markup(
                '<div class="small mt-1">Repère de calcul : <b>%(montant)s</b>'
                '<br/>'
                'période de référence du %(debut)s au %(fin)s, '
                '%(mois)s mois de présence, %(bulletins)s bulletin(s)'
                '%(doublons)s%(manquants)s<br/>'
                'rémunération retenue %(retenu)s%(ecarte)s<br/>'
                'soit %(valeur)s par jour de congé ; '
                '%(acquis)s j acquis, %(pris)s j pris, solde %(solde)s j.'
                '<br/><i>À confirmer : la liste des rubriques incluses et '
                'l\'état des compteurs restent à valider.</i></div>'
            ) % {
                'montant': self._bj_format_montant(ref['montant']),
                'debut': ref['debut'].strftime('%d/%m/%Y'),
                'fin': ref['fin'].strftime('%d/%m/%Y'),
                'mois': self._bj_fmt_jours(ref['mois_presence']),
                'bulletins': ref['bulletins'],
                'doublons': (
                    ' — %s bulletin(s) en double sur une même période, '
                    'écarté(s) du calcul : le dossier est à nettoyer'
                    % ref['doublons']) if ref.get('doublons') else '',
                'manquants': manquants_txt,
                'retenu': self._bj_format_montant(ref['retenu']),
                'ecarte': (' (dont %s écartés au titre du rendement et des '
                           'remboursements de frais)'
                           % self._bj_format_montant(ref['ecarte']))
                          if ref['ecarte'] else '',
                'valeur': self._bj_format_montant(ref['valeur_jour']),
                'acquis': self._bj_fmt_jours(ref['acquis']),
                'pris': self._bj_fmt_jours(ref['pris']),
                'solde': self._bj_fmt_jours(ref['solde']),
            }
        if champ in ('bj_indemnite_preavis', 'bj_indemnite_fin_carriere'):
            anc = self._bj_anciennete()
            if not anc:
                return Markup('')
            return Markup(
                '<div class="text-muted small mt-1">Ancienneté au %(fin)s : '
                '<b>%(annees)s an(s) et %(mois)s mois</b>, depuis le '
                '%(debut)s. Dernier salaire de base : %(salaire)s.</div>'
            ) % {
                'fin': anc['fin'].strftime('%d/%m/%Y'),
                'annees': anc['annees'],
                'mois': anc['mois'],
                'debut': anc['debut'].strftime('%d/%m/%Y'),
                'salaire': self._bj_format_montant(self._bj_base_salary()),
            }
        return Markup('')

    def _bj_format_montant(self, montant):
        devise = (self.company_id or self.env.company).currency_id
        return "%s %s" % ('{:,.0f}'.format(montant).replace(',', ' '),
                           devise.symbol or devise.name or '')

    def _bj_check_solde_verifie(self):
        """Refuse de valider un depart dont les rubriques n'ont pas ete vues.

        Le cahier des charges demande que ces rubriques « fassent l'objet
        d'une confirmation avant validation ». Etablir le bulletin reste
        libre : c'est la validation seule qui exige le regard.
        """
        for slip in self:
            if slip.bj_is_solde_tout_compte and not slip.bj_solde_verifie:
                raise ValidationError(_(
                    "Bulletin %(nom)s : c'est un solde de tout compte, le "
                    "contrat se termine le %(date)s. Examinez les éléments du "
                    "départ, puis cochez « Éléments de départ vérifiés » avant "
                    "de valider. Une rubrique à zéro n'est pas une absence de "
                    "droit.",
                    nom=slip.display_name,
                    date=slip.bj_solde_date_fin.strftime('%d/%m/%Y')
                    if slip.bj_solde_date_fin else ''))
        return True

    # ------------------------------------------------------------------
    # Reçu pour solde de tout compte
    #
    # Les montants du reçu doivent concorder au franc avec ceux du bulletin.
    # La seule maniere de le garantir est de ne rien recalculer : on relit les
    # lignes deja calculees. Sont ecartees les lignes qui ne sont pas des
    # sommes dues au salarie -- les sous-totaux, qui compteraient deux fois,
    # et les charges patronales, que le salarie ne percoit pas.
    # ------------------------------------------------------------------
    _BJ_RECU_EXCLUS = (
        'GROSS', 'NET', 'TOTAL_AI', 'BASE_COTISABLE',
        'CNSS_P', 'CNSS_PENSION', 'CNSS_PF', 'CNSS_ATMP', 'AMO_P', 'VPS',
    )

    def _bj_recu_data(self):
        """Detail des sommes et net du reçu, relus du bulletin."""
        self.ensure_one()
        gains, retenues = [], []
        for line in self.line_ids.sorted(lambda l: l.sequence):
            if not line.total or line.code in self._BJ_RECU_EXCLUS:
                continue
            cible = gains if line.total > 0 else retenues
            cible.append({'libelle': line.name, 'montant': abs(line.total)})
        net = sum(self.line_ids.filtered(
            lambda l: l.code == 'NET').mapped('total'))
        total_gains = sum(g['montant'] for g in gains)
        total_retenues = sum(r['montant'] for r in retenues)
        return {
            'gains': gains,
            'retenues': retenues,
            'total_gains': total_gains,
            'total_retenues': total_retenues,
            'net': net,
            # L'ecart doit etre nul. S'il ne l'est pas, le document le dit
            # plutot que de le masquer : un reçu qui ne tombe pas juste est
            # une piece qu'on ne fait pas signer.
            'ecart': total_gains - total_retenues - net,
            # Un reçu ne constate pas un paiement qui n'a pas eu lieu.
            'regle': self.state == 'paid',
            'provisoire': self.state in ('draft', 'verify'),
            # TROIS DATES, ET NON UNE. Le reçu reprenait la fin de période
            # comme date de règlement : la fin du contrat se présentait donc
            # comme le jour du paiement, alors que le bulletin portait une
            # date de règlement postérieure. Un reçu pour solde de tout
            # compte se signe à une troisième date, la seule qui vaille
            # quittance : elle reste à compléter à la main.
            # Reference propre au recu : celle du bulletin, prefixee, pour
            # que les trois etats se citent sans se confondre.
            'reference': 'STC-%s' % self._bj_reference(),
            'periode_du': self.date_from,
            'periode_au': self.date_to,
            'date_reglement': self.paid_date if self.state == 'paid' else False,
            'mode_reglement': (self._bj_payment_mode_label()
                               if hasattr(self, '_bj_payment_mode_label')
                               else ''),
        }

    def action_bj_print_recu_solde(self):
        """Imprime le reçu pour solde de tout compte, en deux exemplaires.

        Bouton dedie pour la raison qui a deja impose celui du bulletin : ce
        formulaire n'affiche aucune section « Imprimer », et le rapport y
        serait inatteignable.
        """
        self.ensure_one()
        action = self.env.ref('paieBenin.action_report_recu_solde_bj',
                              raise_if_not_found=False)
        if not action:
            raise UserError(_(
                "Le rapport « Reçu pour solde de tout compte » est "
                "introuvable : mettez le module a jour."))
        return action.report_action(self, config=False)

    def _bj_round(self, montant):
        """Arrondi à l'unité monétaire de la société — le franc CFA.

        Le prorata produit des centimes : 350 000 × 17/31 = 191 935,48. Les
        arrondir ici, à la source, est la seule façon que la ligne de
        salaire, le brut, les assiettes de cotisation, le net et l'écriture
        comptable affichent le même nombre.
        """
        self.ensure_one()
        currency = (self.company_id or self.env.company).currency_id
        return currency.round(montant) if currency else round(montant)

    def _bj_base_categoriel_paye(self):
        self.ensure_one()
        return self._bj_round(self._bj_base_categoriel() * self._bj_prorata())

    def _bj_sursalaire_paye(self):
        self.ensure_one()
        return self._bj_round(self._bj_sursalaire() * self._bj_prorata())

    def _bj_base_salary_paye(self):
        """Salaire de base réellement dû sur la période."""
        self.ensure_one()
        return self._bj_base_categoriel_paye() + self._bj_sursalaire_paye()

    def _bj_prime_payee(self, fname):
        """Prime fixe, proratisée si la société l'a décidé."""
        self.ensure_one()
        company = self.company_id or self.env.company
        montant = self[fname] or 0.0
        if not company.bj_prorata_primes:
            return montant
        return self._bj_round(montant * self._bj_prorata())

    def _bj_primes_fixes_payees(self):
        self.ensure_one()
        return sum(self._bj_prime_payee(fname) for fname in (
            'prime_transport', 'prime_logement', 'prime_rendement',
            'prime_anciennete', 'prime_responsabilite', 'prime_caisse'))

    def _bj_prorata_rule_label(self, libelle):
        """Libellé de ligne qui porte le prorata, ou rien s'il n'y en a pas."""
        self.ensure_one()
        if self._bj_prorata() >= 1.0 or not self.bj_prorata_ref_days:
            return False
        return "%s — %s" % (libelle, self.bj_prorata_label)

    def _bj_hourly_rate(self):
        """ Taux horaire de base = salaire de base (catégoriel + sursalaire) / 173,33. """
        self.ensure_one()
        return self._bj_base_salary() / self._BJ_MONTHLY_HOURS

    def _bj_absence_hours(self):
        """ Heures d'absence non rémunérée sur la période (congés sans solde).

        Plafonnées à l'horaire mensuel. Un mois compte 21, 22 ou 23 jours
        ouvrables selon le calendrier, soit jusqu'à 184 heures, alors que le
        salaire mensuel en rémunère conventionnellement 173,33. Sans ce
        plafond, un mois entièrement absent déduisait plus que le salaire.
        """
        self.ensure_one()
        wd = self.worked_days_line_ids.filtered(lambda w: w.code in self._BJ_UNPAID_CODES)
        hours = sum(wd.mapped('number_of_hours'))
        if not hours:
            hours = sum(wd.mapped('number_of_days')) * 8.0
        return min(hours, self._BJ_MONTHLY_HOURS)

    def _bj_absence_amount(self):
        """ Montant déduit pour absences = taux horaire (salaire/173,33) × heures d'absence. """
        self.ensure_one()
        return self._bj_hourly_rate() * self._bj_absence_hours()

    def _bj_base_categoriel(self):
        """ Salaire de base catégoriel (grille). Repli sur le salaire contractuel si non défini. """
        self.ensure_one()
        base = self.employee_id.salaire_base_categoriel or 0.0
        return base if base > 0 else self._bj_wage()

    def _bj_sursalaire(self):
        """ Sursalaire = montant indépendant ajouté à la base (ajustement du net).
            Ignoré si aucune base catégorielle n'est définie (repli salaire contractuel). """
        self.ensure_one()
        if (self.employee_id.salaire_base_categoriel or 0.0) <= 0:
            return 0.0
        return self.employee_id.sursalaire or 0.0

    def _bj_base_salary(self):
        """ Salaire de base imposable = base catégorielle + sursalaire. """
        self.ensure_one()
        return self._bj_base_categoriel() + self._bj_sursalaire()

    def _bj_worked_days(self):
        """ Jours réellement travaillés sur la période (défaut 30). """
        self.ensure_one()
        wd = self.worked_days_line_ids.filtered(
            lambda w: w.code in ('BJ_WORK100', 'WORK100'))
        return sum(wd.mapped('number_of_days')) if wd else 30.0

    def _bj_input(self, code):
        """ Somme des 'Autres entrées' natives pour un code donné (ex: prime spéciale). """
        self.ensure_one()
        if 'input_line_ids' not in self._fields:
            return 0.0
        return sum(self.input_line_ids.filtered(lambda i: i.code == code).mapped('amount'))

    # ------------------------------------------------------------------
    # Avantages en nature : forfaits de l'article 123-3, puis valeurs réelles
    # ------------------------------------------------------------------
    # Les postes du barème qui recouvrent un champ « valeur réelle » : quand
    # le forfait est coché, c'est lui qui compte et le champ est ignoré.
    _BJ_FORFAIT_OVERRIDES = {
        'logement': 'avantage_logement',
        'nourriture': 'avantage_repas',
        'vehicule4': 'avantage_voiture',
        'vehicule2': 'avantage_moto',
    }

    def _bj_forfaits_coches(self):
        """Codes des forfaits cochés sur la fiche du salarié."""
        self.ensure_one()
        employee = self.employee_id
        codes = []
        for code, _label in self.env['bj.avantage.forfait']._fields['code'].selection:
            fname = 'bj_av_%s' % code
            if fname in employee._fields and employee[fname]:
                codes.append(code)
        return codes

    def _bj_avantages_forfaitaires(self):
        """Total des avantages évalués au forfait — article 123-3 et 123-4."""
        self.ensure_one()
        codes = self._bj_forfaits_coches()
        if not codes:
            return 0.0
        company = self.company_id or self.env.company
        categorie = self.employee_id.bj_avantage_categorie or 'employe'
        base = self._bj_base_salary()
        forfaits = company.bj_avantage_forfait_ids.filtered(lambda f: f.code in codes)
        return sum(f._bj_amount(base, categorie) for f in forfaits)

    def _bj_avantages_reels(self):
        """Avantages retenus pour leur valeur réelle — article 123-2.

        Un poste dont le forfait est coché sort du décompte : le barème a
        déjà fixé sa valeur.
        """
        self.ensure_one()
        coches = set(self._bj_forfaits_coches())
        ignores = {self._BJ_FORFAIT_OVERRIDES[c]
                   for c in coches if c in self._BJ_FORFAIT_OVERRIDES}
        total = 0.0
        for fname in ('avantage_logement', 'avantage_repas', 'avantage_vehicule',
                      'avantage_moto', 'avantage_voiture'):
            if fname not in ignores:
                total += self[fname] or 0.0
        return total

    def _bj_total_avantages(self):
        """ Total des avantages en nature du bulletin.
            Intégrés au brut imposable puis déduits du net. """
        self.ensure_one()
        return self._bj_avantages_forfaitaires() + self._bj_avantages_reels()

    # ------------------------------------------------------------------
    # Primes : SOURCE UNIQUE partagée par les règles de salaire ET l'assiette ITS.
    # Indispensable : le brut est construit par les règles, mais l'assiette ITS est
    # recalculée séparément. Sans helper commun, une prime pouvait entrer dans le
    # brut et la CNSS sans entrer dans l'impôt (ITS sous-évalué).
    #
    # Les primes variables CUMULENT la part portée par le bulletin et la saisie
    # ponctuelle en « Autres entrées ». L'ancienne écriture `A or B` rendait les
    # deux mutuellement exclusives : dès qu'une valeur récurrente existait, toute
    # attribution ponctuelle était ignorée sans avertissement.
    # ------------------------------------------------------------------
    def _bj_prime_emulation(self):
        """ Prime d'émulation portée par le bulletin. """
        self.ensure_one()
        return self.prime_emulation or 0.0

    def _bj_prime_speciale(self):
        """ Prime spéciale : montant du bulletin + saisie en « Autres entrées ». """
        self.ensure_one()
        return (self.prime_speciale or 0.0) + self._bj_input('PRIME_SPEC')

    def _bj_primes_diverses(self):
        """ Primes diverses : montant du bulletin + saisie en « Autres entrées ». """
        self.ensure_one()
        return (self.primes_diverses or 0.0) + self._bj_input('PRIME_DIV')

    def _bj_primes_fixes(self):
        """ Total des primes fixes du bulletin : mêmes montants que les règles
            TRANSPORT, INDEM_LOG, OTHER_ALW, PRIME_ANC, PRIME_RESP et PRIME_CAISSE. """
        self.ensure_one()
        return (self.prime_transport + self.prime_logement + self.prime_rendement
                + self.prime_anciennete + self.prime_responsabilite + self.prime_caisse)

    # Conservé pour compatibilité : des règles de salaire personnalisées créées
    # en base peuvent encore appeler l'ancien nom.
    def _bj_primes_fixes_employe(self):
        return self._bj_primes_fixes()

    # Un bulletin dans l'un de ces etats a ete remis au salarie, declare et
    # comptabilise. Ses montants sont de l'histoire : ils se conservent.
    _BJ_ETATS_FIGES = ('done', 'paid', 'validated')

    # Impôts (Expert Logic)
    its_tax_amount = fields.Monetary(
        string="ITS Calculé (Note 1403)",
        compute="_compute_its_tax_amount",
        store=True,
    )

    @api.depends(
        'is_benin_structure', 'company_id',
        # Absences : le prorata retire les heures non rémunérées de l'assiette.
        # Sans cette dépendance, saisir une absence ne recalculait pas l'impôt.
        'worked_days_line_ids.number_of_days', 'worked_days_line_ids.number_of_hours',
        'worked_days_line_ids.code',
        # Heures supplémentaires : les prestations et la majoration portée par
        # leur type entrent dans l'assiette au même titre qu'une prime.
        'worked_days_line_ids.work_entry_type_id',
        'worked_days_line_ids.work_entry_type_id.amount_rate',
        'worked_days_line_ids.work_entry_type_id.is_extra_hours',
        'company_id.bj_overtime_base',
        # Salaire : la base catégorielle retombe sur le salaire contractuel
        # lorsqu'elle n'est pas renseignée. Sans ces dépendances, augmenter un
        # salaire ne recalculait pas l'impôt.
        #
        # `version_id` et non `contract_id` : en Odoo 19 hr.contract a fusionné
        # dans hr.version. Un @api.depends sur un champ inexistant empêche le
        # module de se charger — on ne peut donc pas citer les deux « au cas
        # où ». Le repli défensif de _bj_wage() couvre la lecture ; ici, seule
        # la version existe.
        'employee_id.salaire_base_categoriel', 'employee_id.sursalaire',
        'version_id.wage',
        # Éléments variables portés par le bulletin.
        'montant_heures_sup', 'input_line_ids.amount', 'input_line_ids.code',
        'prime_transport', 'prime_logement', 'prime_rendement', 'prime_anciennete',
        'prime_responsabilite', 'prime_caisse', 'prime_emulation',
        'prime_speciale', 'primes_diverses',
        'avantage_logement', 'avantage_repas', 'avantage_vehicule',
        'avantage_moto', 'avantage_voiture',
        # Forfaits de l'article 123-3.
        'employee_id.bj_avantage_categorie',
        'company_id.bj_avantage_forfait_ids.amount_cadre',
        'company_id.bj_avantage_forfait_ids.amount_employe',
        'company_id.bj_avantage_forfait_ids.percent_rate',
        # Paramétrage société.
        'company_id.bj_cnss_employee_rate', 'company_id.bj_cnss_ceiling',
        'company_id.bj_transport_exempt_ceiling',
        'company_id.bj_its_deduct_cnss',
        # Rémunérations exceptionnelles — article 126.
        'bj_indemnite_fin_carriere', 'bj_prime_depart_volontaire',
        'bj_indemnite_preavis', 'bj_indemnite_conges_rupture',
        'payslip_run_id.is_13th_month', 'payslip_run_id.is_14th_month',
        'bj_13m_months', 'bj_13m_amount',
        'company_id.bj_its_allowance_rate', 
        'company_id.bj_its_bracket_ids.upper_bound',
        'company_id.bj_its_bracket_ids.rate',
    )
    def _compute_its_tax_amount(self):
        """Assiette ITS = (Brut imposable − CNSS salariale) × (1 − abattement).

        NOTE : `line_ids` ne figure volontairement PAS dans les dépendances.
        La règle de salaire ITS lit `payslip.its_tax_amount` pour produire sa
        ligne ; dépendre des lignes créait un cycle « les lignes dépendent de
        l'impôt qui dépend des lignes », dont l'ordre de résolution n'est pas
        garanti — la valeur stockée pouvait diverger de la ligne imprimée.
        Aucune ligne du bulletin n'intervient dans ce calcul.
        """
        for slip in self:
            if not slip.is_benin_structure:
                slip.its_tax_amount = 0.0
                continue

            # Un bulletin valide porte une paie versee, declaree et
            # comptabilisee : le champ y suit la LIGNE fiscale du bulletin et
            # ne se recalcule pas avec les parametres du jour. Sans cela, un
            # reglage modifie apres coup reecrit silencieusement une paie
            # historique -- c'est ce qui a majore de 2 826 F les deux
            # bulletins d'aout apres une mise a jour.
            #
            # Le champ VALANT la ligne, aucune discordance n'est possible
            # entre ce que le bulletin montre au salarie et ce qu'un export
            # declare. Une regularisation reste possible, mais par un
            # bulletin de rappel : operation distincte et tracable.
            if slip.state in slip._BJ_ETATS_FIGES:
                slip.its_tax_amount = sum(
                    abs(ligne.total) for ligne in slip.line_ids
                    if ligne.code == 'ITS')
                continue

            company = slip.company_id or self.env.company

            # 1. Brut imposable — même définition, au franc près, que celle
            #    servie aux règles de cotisation. La formule était auparavant
            #    recopiée ici : les deux exemplaires pouvaient diverger, et un
            #    montant entrer dans la CNSS sans entrer dans l'impôt.
            base_cotisable = slip._bj_base_cotisable()

            # 2. Assiette nette imposable
            net_imposable = slip._bj_its_base(base_cotisable)

            # 3. Barème progressif, au franc.
            #    L'arrondi à la dizaine appliqué jusqu'ici ne repose sur
            #    aucun texte : le CGI n'en prévoit pas. Il écartait l'impôt
            #    de quelques francs du barème (5 570 au lieu de 5 568 sur
            #    115 680) sans que rien ne le justifie sur le bulletin.
            #    Les rémunérations exceptionnelles suivent l'article 126 :
            #    impôt du salaire moyen, proratisé — et non le barème
            #    appliqué au mois gonflé, qui les frapperait au taux marginal.
            raw_its = None
            if slip._bj_is_exceptional():
                raw_its = slip._bj_its_article_126()
            if raw_its is None:
                raw_its = company._bj_compute_its(net_imposable)
            slip.its_tax_amount = float_round(raw_its, precision_rounding=1)

    # ------------------------------------------------------------------
    # Rémunérations exceptionnelles : atténuation de l'article 126
    # ------------------------------------------------------------------
    _BJ_EXCEPTIONAL_ABATEMENT = 0.25   # article 126-3 b, sur le 2-a

    def _bj_exceptionnel_a(self):
        """Indemnités du 2-a : fin de carrière et départ volontaire."""
        self.ensure_one()
        return ((self.bj_indemnite_fin_carriere or 0.0)
                + (self.bj_prime_depart_volontaire or 0.0))

    def _bj_exceptionnel_b(self):
        """Indemnités du 2-b : préavis et congés payés d'une rupture."""
        self.ensure_one()
        return ((self.bj_indemnite_preavis or 0.0)
                + (self.bj_indemnite_conges_rupture or 0.0))

    def _bj_indemnites_rupture(self):
        """Total des indemnités de rupture portées par le bulletin."""
        self.ensure_one()
        return self._bj_exceptionnel_a() + self._bj_exceptionnel_b()

    def _bj_is_exceptional(self):
        """True si le bulletin PORTE une rémunération exceptionnelle.

        Ce qui compte est ce que le bulletin paie, et non le réglage du lot
        auquel il appartient. Lire le lot faisait relever de l'article 126
        tout bulletin d'un lot coché, gratification ou non : une salariée
        sans gratification voyait son ITS passer de 43 000 à 40 667 F parce
        qu'un collègue partait, à données de paie identiques. Le traitement
        d'un salarié ne doit pas déplacer l'impôt d'un autre.
        """
        self.ensure_one()
        return bool(self._bj_indemnites_rupture() or self._bj_13m_value())

    def _bj_bulletin_ordinaire_du_mois(self):
        """Bulletin de paie normal du même salarié sur la même période.

        L'article 126-3 b rapporte l'impôt au « total des rémunérations
        perçues au cours du mois », rémunération mensuelle comprise. Quand le
        13ème mois fait l'objet d'un bulletin distinct, il faut donc aller
        chercher la paie normale du même mois.
        """
        self.ensure_one()
        if not (self.employee_id and self.date_from and self.date_to):
            return self.browse()
        others = self.search([
            ('employee_id', '=', self.employee_id.id),
            ('company_id', '=', self.company_id.id),
            ('date_from', '=', self.date_from),
            ('date_to', '=', self.date_to),
            ('id', '!=', self.id or 0),
            ('state', '!=', 'cancel'),
        ], order='id desc')
        ordinaires = others.filtered(lambda s: not s._bj_is_exceptional())
        if len(ordinaires) <= 1:
            return ordinaires
        # Plusieurs bulletins ordinaires sur le même mois : des doublons, un
        # recalcul abandonné, un essai resté en brouillon. Les additionner
        # gonfle le « total des rémunérations du mois » ET retranche plusieurs
        # fois l'impôt déjà retenu — jusqu'à annuler la retenue. Six bulletins
        # d'essai ont ainsi ramené un ITS à zéro sans que rien ne le signale.
        valides = ordinaires.filtered(lambda s: s.state in ('done', 'paid'))
        retenu = (valides or ordinaires)[0]
        _logger.warning(
            "Bulletin %s : %s bulletins ordinaires sur la même période pour "
            "%s. L'article 126 ne retient que le bulletin %s ; supprimez les "
            "doublons avant la déclaration.",
            self.id, len(ordinaires), self.employee_id.display_name, retenu.id)
        return retenu

    def _bj_remuneration_ordinaire(self):
        """La paie du mois, deduction faite de tout l'exceptionnel.

        Ni les indemnites de rupture, ni la gratification : ce qui reste est
        la remuneration que le salarie aurait percue un mois quelconque.
        """
        self.ensure_one()
        return max(0.0, self._bj_its_base()
                   - self._bj_indemnites_rupture()
                   - self._bj_13m_value())

    def _bj_salaire_moyen(self):
        """Salaire moyen servant à l'impôt atténué — article 126-3 a.

        « Il est calculé un impôt sur le salaire moyen des douze derniers
        mois. » Reste à dire ce qu'est ce salaire moyen, et les deux
        lectures ne donnent pas le même impôt.

        RÉMUNÉRATION ORDINAIRE DU MOIS, par défaut : la paie du bulletin,
        déduction faite de l'exceptionnel. L'impôt se calcule au barème sur
        cette part, et l'exceptionnel est imposé au taux moyen qui en
        résulte. Le calcul ne dépend que du bulletin qu'on a sous les yeux.

        MOYENNE DES DOUZE DERNIERS BULLETINS : la lettre du texte. Elle
        hérite en revanche de tout ce que l'historique porte de travers — un
        mois d'embauche partiel, un bulletin manquant, un bulletin calculé
        par une version fautive. Pour une salariée entrée le 15 mars avec
        deux bulletins absents, la moyenne tombait à 318 387 F et l'impôt à
        83 805 F au lieu de 88 613 F : 4 808 F non retenus, dont la société
        répond devant la DGI.

        Sans historique exploitable, les deux lectures se rejoignent sur la
        première : c'est le seul repli possible.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        if company.bj_its_126_assiette == 'mois':
            ordinaire = self._bj_remuneration_ordinaire()
            if ordinaire > 0:
                return ordinaire
        bases = []
        if self.employee_id and self.date_from:
            previous = self.search([
                ('employee_id', '=', self.employee_id.id),
                ('company_id', '=', self.company_id.id),
                ('date_to', '<', self.date_from),
                ('state', 'in', ('done', 'paid')),
            ], order='date_to desc', limit=12)
            bases = [slip._bj_its_base() for slip in previous]
        if not bases:
            # Le repli oubliait la gratification : il rendait « ordinaire »
            # un montant qui la contenait encore, et sous-estimait l'impôt
            # du premier treizième mois d'un salarié récemment embauché.
            return self._bj_remuneration_ordinaire()
        # Le diviseur est un arbitrage, pas une évidence. « Douze derniers
        # mois » se lit comme une période de référence — on divise alors par
        # les mois effectivement rémunérés — ou comme un diviseur fixe de
        # douze, qui pour un salarié récemment embauché abaisse la moyenne et
        # peut exonérer la gratification. Le réglage garde la question
        # ouverte jusqu'à la réponse de la DGI ; par défaut, les mois réels.
        if company.bj_its_126_divisor == 'twelve':
            return sum(bases) / 12.0
        return sum(bases) / len(bases)

    def _bj_its_article_126(self):
        """Impôt atténué des rémunérations exceptionnelles.

        « Il est calculé un impôt sur le salaire moyen des douze derniers
        mois [...] ; il est multiplié cet impôt moyen par le rapport entre
        le total des rémunérations perçues au cours du mois et le salaire
        moyen. » — article 126-3.

        Renvoie None quand l'atténuation ne peut pas s'appliquer, à charge
        pour l'appelant de retomber sur le barème direct.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        moyen = self._bj_salaire_moyen()
        if moyen <= 0:
            return None

        # Total du mois : ce bulletin, plus la paie normale si le 13ème mois
        # a fait l'objet d'un bulletin distinct. Les indemnités du 2-a y
        # entrent après leur abattement de 25 %.
        total_mois = self._bj_its_base()
        total_mois -= self._BJ_EXCEPTIONAL_ABATEMENT * self._bj_exceptionnel_a()
        ordinaires = self._bj_bulletin_ordinaire_du_mois()
        total_mois += sum(s._bj_its_base() for s in ordinaires)
        if total_mois <= 0:
            return 0.0

        impot = company._bj_compute_its(moyen) * (total_mois / moyen)
        # L'impôt déjà porté par la paie normale du mois ne se paie pas deux fois.
        impot -= sum(ordinaires.mapped('its_tax_amount'))
        return max(0.0, impot)

    def _bj_fige_its_126(self):
        """Inscrit sur le bulletin comment l'impôt du mois a été obtenu.

        Rien n'en gardait trace : la ligne « ITS » dit un montant, pas la
        méthode. La lecture du « salaire moyen des douze derniers mois »
        étant soumise à rescrit, il faut pouvoir, bulletin par bulletin,
        refaire le calcul et chiffrer l'écart avec l'autre lecture.
        """
        for slip in self:
            if slip.state not in ('draft', 'verify'):
                continue
            if not (slip.is_benin_structure and slip._bj_is_exceptional()):
                slip.bj_its_126_moyen = 0.0
                slip.bj_its_126_total = 0.0
                slip.bj_its_126_impot = 0.0
                slip.bj_its_126_detail = False
                continue
            societe = slip.company_id or slip.env.company
            moyen = slip._bj_salaire_moyen()
            impot = slip._bj_its_article_126()
            total = slip._bj_its_base()
            slip.bj_its_126_moyen = moyen
            slip.bj_its_126_total = total
            slip.bj_its_126_impot = impot or 0.0
            if not moyen or impot is None:
                slip.bj_its_126_detail = _(
                    "Article 126-3 : l'atténuation ne s'applique pas "
                    "(aucun salaire moyen exploitable). Barème direct.")
                continue
            impot_moyen = societe._bj_compute_its(moyen)
            libelles = dict(
                societe._fields['bj_its_126_assiette'].selection)
            slip.bj_its_126_detail = _(
                "Article 126-3 — rémunération exceptionnelle\n"
                "Assiette du salaire moyen : %(mode)s\n"
                "Salaire moyen retenu : %(moyen)s\n"
                "Impôt sur ce salaire moyen : %(impot_moyen)s "
                "(taux effectif %(taux)s %%)\n"
                "Total des rémunérations du mois : %(total)s\n"
                "Impôt du mois : %(impot_moyen)s × %(total)s ÷ %(moyen)s "
                "= %(impot)s",
                mode=libelles.get(societe.bj_its_126_assiette,
                                  societe.bj_its_126_assiette or ''),
                moyen=slip._bj_format_montant(moyen),
                impot_moyen=slip._bj_format_montant(impot_moyen),
                taux=('%.4f' % (impot_moyen / moyen * 100.0)).replace(
                    '.', ','),
                total=slip._bj_format_montant(total),
                impot=slip._bj_format_montant(impot))
        return True

    def _bj_its_base(self, assiette=None):
        """Assiette de l'ITS : (Base cotisable − CNSS salariale) × (1 − abattement).

        Extraite du calcul pour que le bulletin imprimé affiche exactement la
        base qui a produit l'impôt. Le rapport la recalculait de son côté sans
        l'abattement : la base imprimée et la retenue ne se correspondaient
        pas, et rien ne le signalait sur le document.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        if assiette is None:
            assiette = self._bj_base_cotisable()
        # R2 : la déduction de la CNSS salariale n'est pas prévue par le
        # texte ; elle relève d'un arbitrage, donc d'un réglage.
        cnss = self._bj_cnss_employee_amount(assiette) if company.bj_its_deduct_cnss else 0.0
        allowance = (company.bj_its_allowance_rate or 0.0) / 100.0
        return max(0.0, (assiette - cnss) * (1.0 - allowance))

    # ------------------------------------------------------------------
    # Redevance audiovisuelle SRTB — CGI 2025, article 125-2
    # ------------------------------------------------------------------
    _BJ_SRTB_MARCH = 3
    _BJ_SRTB_JUNE = 6

    def _bj_srtb_amount(self):
        """Redevance audiovisuelle due sur ce bulletin.

        Deux prélèvements par an et deux seulement : 1 000 F sur le salaire
        de mars, 3 000 F sur celui de juin. Le second ne frappe pas les
        salariés dont le revenu imposable reste dans la première tranche du
        barème — l'exonération porte sur juin uniquement, jamais sur mars.

        Le mois retenu est celui de `date_to` : c'est le mois que le bulletin
        solde. La gratification étant une ligne de ce bulletin, il n'y a
        qu'un bulletin par mois, donc qu'un seul prélèvement possible.
        """
        self.ensure_one()
        if not self.is_benin_structure or not self.date_to:
            return 0.0

        company = self.company_id or self.env.company
        month = self.date_to.month
        if month == self._BJ_SRTB_MARCH:
            return company.bj_srtb_march_amount or 0.0
        if month == self._BJ_SRTB_JUNE:
            first_bracket = company._bj_get_its_brackets()[0][0]
            if self._bj_its_base() <= first_bracket:
                return 0.0
            return company.bj_srtb_june_amount or 0.0
        return 0.0

    # ------------------------------------------------------------------
    # Base cotisable : brut moins les éléments exonérés
    # ------------------------------------------------------------------
    def _bj_transport_exonere(self):
        """Part exonérée de l'indemnité de transport.

        Plafonnée par la société. À 0 — le réglage livré — rien n'est
        exonéré et la base cotisable égale le brut, comme auparavant.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        ceiling = company.bj_transport_exempt_ceiling or 0.0
        if ceiling <= 0:
            return 0.0
        return min(self.prime_transport or 0.0, ceiling)

    def _bj_base_cotisable(self):
        """Assiette des cotisations et de l'impôt.

        Le brut affiché sur le bulletin reste complet — le salarié perçoit
        bien son indemnité de transport. Seule l'assiette en est diminuée,
        ce que la ligne « Base cotisable et imposable » rend visible.
        """
        self.ensure_one()
        return max(0.0, self._bj_brut_imposable() - self._bj_transport_exonere())

    def _bj_net_imposable(self, assiette=None):
        """Net imposable : base cotisable moins la CNSS salariale.

        R7 : à ne pas confondre avec la base de l'ITS. Les deux coïncident
        tant qu'aucun abattement n'est appliqué ; dès qu'il l'est, c'est le
        net imposable — et non la base de l'impôt — que reprend la
        déclaration annuelle des salaires.
        """
        self.ensure_one()
        if assiette is None:
            assiette = self._bj_base_cotisable()
        return max(0.0, assiette - self._bj_cnss_employee_amount(assiette))

    def _bj_cnss_employee_amount(self, assiette=None):
        """Cotisation CNSS salariale, plafond de la société appliqué s'il existe.

        Source unique partagée par la règle de salaire CNSS_S et par l'assiette
        ITS : les deux ne peuvent plus utiliser des taux différents.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        return self._bj_cnss_amount(
            company.bj_cnss_employee_rate, assiette=assiette)

    def _bj_cnss_amount(self, rate, assiette=None):
        """Cotisation CNSS d'une branche, au taux donné."""
        self.ensure_one()
        company = self.company_id or self.env.company
        if assiette is None:
            assiette = self._bj_base_cotisable()
        ceiling = company.bj_cnss_ceiling or 0.0
        base = min(assiette, ceiling) if ceiling > 0 else assiette
        return max(0.0, base) * (rate or 0.0) / 100.0

    def _bj_cnss_pension_amount(self, assiette=None):
        """Branche vieillesse, invalidité, décès — part patronale."""
        self.ensure_one()
        company = self.company_id or self.env.company
        return self._bj_cnss_amount(company.bj_cnss_pension_rate, assiette=assiette)

    def _bj_cnss_family_amount(self, assiette=None):
        """Prestations familiales — entièrement à la charge de l'employeur."""
        self.ensure_one()
        company = self.company_id or self.env.company
        return self._bj_cnss_amount(company.bj_cnss_family_rate, assiette=assiette)

    def _bj_cnss_atmp_amount(self, assiette=None):
        """Risques professionnels AT/MP — taux notifié selon l'activité."""
        self.ensure_one()
        company = self.company_id or self.env.company
        return self._bj_cnss_amount(company.bj_cnss_atmp_rate, assiette=assiette)

    def _bj_cnss_employer_amount(self, assiette=None):
        """Total des trois branches patronales."""
        self.ensure_one()
        return (self._bj_cnss_pension_amount(assiette)
                + self._bj_cnss_family_amount(assiette)
                + self._bj_cnss_atmp_amount(assiette))

    def _bj_vps_exempt(self):
        """True si le salarié est exonéré de VPS sur cette période.

        Article 192 : deux ans à compter de l'embauche pour un premier
        emploi. La date d'expiration est portée par la fiche employé.
        """
        self.ensure_one()
        until = self.employee_id.bj_vps_exempt_until
        return bool(until and self.date_to and self.date_to <= until)

    def _bj_vps_amount(self, assiette=None):
        """Versement Patronal Supplémentaire.

        Article 193 du CGI : la base d'imposition du versement patronal est
        identique à celle de l'impôt sur les traitements et salaires. Le VPS
        était calculé sur la base cotisable brute alors que l'ITS partait du
        brut diminué de la CNSS salariale : le bulletin affichait deux
        assiettes différentes pour deux prélèvements que le texte lie.

        En passant par _bj_its_base, l'alignement ne dépend plus de personne :
        le jour où la déduction de la CNSS (réglage bj_its_deduct_cnss) ou le
        taux d'abattement change, les deux bougent ensemble.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        if self._bj_vps_exempt():
            return 0.0
        base = self._bj_its_base(assiette)
        return max(0.0, base) * (company.bj_vps_rate or 0.0) / 100.0

    # ------------------------------------------------------------------
    # Assurance maladie obligatoire — décret n° 2025-672
    #
    # Ce n'est pas un pourcentage du salaire : une prime fixe par salarié,
    # dont l'employeur prend en charge au moins 80 %. La part patronale est
    # arrondie au franc ; la part salariale est le solde, pour que les deux
    # additionnées redonnent exactement la prime due à l'assureur (433300).
    # ------------------------------------------------------------------
    def _bj_amo_employer_amount(self):
        """Part patronale de la prime d'assurance maladie."""
        self.ensure_one()
        company = self.company_id or self.env.company
        premium = max(0.0, self.bj_amo_premium or 0.0)
        rate = company.bj_amo_employer_rate or 0.0
        return float_round(premium * rate / 100.0, precision_digits=0)

    def _bj_amo_employee_amount(self):
        """Part salariale : le solde de la prime, retenu sur le salaire."""
        self.ensure_one()
        premium = max(0.0, self.bj_amo_premium or 0.0)
        return max(0.0, premium - self._bj_amo_employer_amount())

    # ------------------------------------------------------------------
    # Jours déclarés à la CNSS
    #
    # Le type de prestation porte le traitement : une absence dont le type
    # est coché « assimilé » compte comme du travail effectif. Le type de
    # congé ne pointe que vers un type de prestation — c'est ce qui rend le
    # traitement univoque ; le contrôle du paramétrage signale les types de
    # prestation partagés par plusieurs types de congé.
    # ------------------------------------------------------------------
    @api.depends('worked_days_line_ids.number_of_days',
                 'worked_days_line_ids.work_entry_type_id')
    def _compute_bj_cnss_days(self):
        for slip in self:
            worked, assimilated = slip._bj_cnss_days()
            slip.bj_cnss_worked_days = worked
            slip.bj_cnss_assimilated_days = assimilated

    def _bj_cnss_days(self):
        """(jours travaillés, jours assimilés) de la période.

        Sans prestation, le mois est réputé complet : 30 jours, la base déjà
        retenue par _bj_worked_days.
        """
        self.ensure_one()
        lines = self.worked_days_line_ids
        if not lines:
            return 30.0, 0.0
        worked = assimilated = 0.0
        for line in lines:
            wtype = line.work_entry_type_id
            if wtype.is_extra_hours:
                continue
            if wtype.is_leave or line.code in self._BJ_UNPAID_CODES:
                if wtype.bj_cnss_assimile:
                    assimilated += line.number_of_days
                continue
            worked += line.number_of_days
        return worked, assimilated

    def _bj_brut_hors_heures_sup(self):
        """Brut imposable AVANT heures supplémentaires.

        Séparé du brut complet pour une raison précise : lorsque la société
        choisit le brut comme base du taux horaire, inclure les heures
        supplémentaires rendrait la définition circulaire — le taux
        dépendrait des heures qu'il sert justement à valoriser.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        base_wage = max(0.0, self._bj_base_salary_paye() - self._bj_absence_amount())
        primes_variables = (self._bj_prime_emulation()
                            + self._bj_primes_diverses()
                            + self._bj_prime_speciale()
                            + self._bj_indemnites_rupture())
        return (base_wage
                + self._bj_primes_fixes_payees()
                + self._bj_total_avantages()
                + primes_variables
                # La gratification s'ajoute à la paie du mois : elle entre
                # dans le brut, donc dans la CNSS et dans l'impôt, comme
                # toute autre rémunération. Nulle hors d'un lot coché.
                + self._bj_13m_value())

    def _bj_brut_imposable(self):
        """Brut imposable reconstitué à partir des seuls champs du bulletin.

        Utilisé par les règles de cotisation ET par l'assiette ITS, qui
        l'appellent tous deux : une prime ou une heure supplémentaire ne peut
        pas entrer dans l'un sans entrer dans l'autre.
        """
        self.ensure_one()
        return (self._bj_brut_hors_heures_sup()
                + self._bj_montant_heures_sup()
                + self._bj_overtime_amount())

    # ------------------------------------------------------------------
    # Heures supplémentaires
    #
    # Mécanique native Odoo : une prestation (`hr.work.entry`) dont le type
    # porte `is_extra_hours` alimente une ligne de jours travaillés sur le
    # bulletin. La majoration légale est le champ `amount_rate` du type —
    # 1,12 pour +12 %. Rien n'est écrit en dur ici : changer un taux se fait
    # depuis Paie > Configuration > Types de prestation.
    #
    # `montant_heures_sup` reste disponible en complément, pour un forfait
    # négocié qui ne se décompte pas en heures. Les deux s'additionnent.
    # ------------------------------------------------------------------
    def _bj_overtime_lines(self):
        """Lignes de prestation valorisées comme heures supplémentaires."""
        self.ensure_one()
        return self.worked_days_line_ids.filtered(
            lambda w: w.work_entry_type_id.is_extra_hours)

    def _bj_overtime_hourly_rate(self):
        """Taux horaire de référence des heures supplémentaires (avant majoration)."""
        self.ensure_one()
        company = self.company_id or self.env.company
        if company.bj_overtime_base == 'gross':
            base = self._bj_brut_hors_heures_sup()
        else:
            base = self._bj_base_salary()
        return max(0.0, base) / self._BJ_MONTHLY_HOURS

    def _bj_overtime_hours(self, code=None):
        """Nombre d'heures supplémentaires, toutes tranches ou une seule."""
        self.ensure_one()
        lines = self._bj_overtime_lines()
        if code:
            lines = lines.filtered(lambda w: w.code == code)
        return sum(lines.mapped('number_of_hours'))

    def _bj_overtime_unit_rate(self, code):
        """Prix d'une heure de la tranche : taux horaire × majoration du type.

        La majoration est lue sur le type de prestation réellement porté par
        la ligne, et non sur une constante : une entreprise qui ajuste son
        taux le voit s'appliquer sans modification de code.
        """
        self.ensure_one()
        line = self._bj_overtime_lines().filtered(lambda w: w.code == code)[:1]
        if not line:
            return 0.0
        return self._bj_overtime_hourly_rate() * (line.work_entry_type_id.amount_rate or 1.0)

    def _bj_montant_heures_sup(self):
        """Heures supplémentaires forfaitaires portées par le bulletin.

        Le bulletin de décembre porte désormais la gratification ET la paie
        du mois : les heures supplémentaires de décembre y sont dues comme
        celles de tout autre mois.
        """
        self.ensure_one()
        return self.montant_heures_sup or 0.0

    def _bj_overtime_amount(self, code=None):
        """Montant des heures supplémentaires issues des prestations."""
        self.ensure_one()
        hourly = self._bj_overtime_hourly_rate()
        total = 0.0
        for line in self._bj_overtime_lines():
            if code and line.code != code:
                continue
            total += line.number_of_hours * hourly * (line.work_entry_type_id.amount_rate or 1.0)
        return total

    # ------------------------------------------------------------------
    # Colonnes détaillées par rubrique (pour la vue liste des fiches de paie)
    # ------------------------------------------------------------------
    bj_l_basic = fields.Monetary(string="Salaire de Base (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_sursalaire = fields.Monetary(string="Sursalaire (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_abs = fields.Monetary(string="Absences (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_hs = fields.Monetary(string="Heures Supplémentaires (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_hs_12 = fields.Monetary(string="HS jour +12 % (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_hs_35 = fields.Monetary(string="HS jour +35 % (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_hs_nuit = fields.Monetary(string="HS de nuit +50 % (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_hs_ferie = fields.Monetary(string="HS dimanche/férié +100 % (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_transport = fields.Monetary(string="Prime de Transport (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_indem_log = fields.Monetary(string="Indemnité de Logement (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_other_alw = fields.Monetary(string="Prime de Rendement (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_prime_anc = fields.Monetary(string="Prime d'Ancienneté (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_prime_resp = fields.Monetary(string="Prime de Responsabilité (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_prime_caisse = fields.Monetary(string="Prime de Caisse (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_prime_emul = fields.Monetary(string="Prime d'Émulation (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_prime_div = fields.Monetary(string="Primes Diverses (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_prime_spec = fields.Monetary(string="Prime Spéciale (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_advantages = fields.Monetary(string="Avantages en Nature (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_gross = fields.Monetary(string="Salaire Brut (Imposable) (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_cnss_s = fields.Monetary(string="CNSS Salarié (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_cnss_p = fields.Monetary(string="CNSS Patronale (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_cnss_pension = fields.Monetary(string="CNSS Pension patronale (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_cnss_pf = fields.Monetary(string="CNSS Prestations familiales (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_cnss_atmp = fields.Monetary(string="CNSS Risques professionnels (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_vps = fields.Monetary(string="VPS (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_amo_s = fields.Monetary(string="Assurance maladie salariale (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_amo_p = fields.Monetary(string="Assurance maladie patronale (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_its = fields.Monetary(string="ITS (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_srtb = fields.Monetary(string="Redevance SRTB (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_total_ai = fields.Monetary(string="Total Après Impôt (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_avantage_deduc = fields.Monetary(string="Déduction Avantages (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_ind_carriere = fields.Monetary(string="Indemnité de fin de carrière (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_prime_depart = fields.Monetary(string="Prime de départ volontaire (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_ind_preavis = fields.Monetary(string="Indemnité de préavis (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_ind_conges = fields.Monetary(string="Indemnité de congés (rupture) (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_avance = fields.Monetary(string="Avance sur Salaire (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_opposition = fields.Monetary(string="Opposition / Saisie-arrêt (ligne bulletin)", compute="_compute_bj_line_amounts")
    bj_l_net = fields.Monetary(string="Net à Payer (ligne bulletin)", compute="_compute_bj_line_amounts")

    _BJ_LINE_FIELDS = {
        'BASIC': 'bj_l_basic', 'SURSALAIRE': 'bj_l_sursalaire', 'ABS': 'bj_l_abs', 'HS': 'bj_l_hs',
        'HS_12': 'bj_l_hs_12', 'HS_35': 'bj_l_hs_35',
        'HS_NUIT': 'bj_l_hs_nuit', 'HS_FERIE': 'bj_l_hs_ferie',
        'TRANSPORT': 'bj_l_transport', 'INDEM_LOG': 'bj_l_indem_log',
        'OTHER_ALW': 'bj_l_other_alw', 'PRIME_ANC': 'bj_l_prime_anc',
        'PRIME_RESP': 'bj_l_prime_resp', 'PRIME_CAISSE': 'bj_l_prime_caisse',
        'PRIME_EMUL': 'bj_l_prime_emul',
        
        'PRIME_DIV': 'bj_l_prime_div', 'PRIME_SPEC': 'bj_l_prime_spec',
        'IND_CARRIERE': 'bj_l_ind_carriere', 'PRIME_DEPART': 'bj_l_prime_depart',
        'IND_PREAVIS': 'bj_l_ind_preavis', 'IND_CONGES_RUPT': 'bj_l_ind_conges',
        'ADVANTAGES': 'bj_l_advantages', 'GROSS': 'bj_l_gross',
        'CNSS_S': 'bj_l_cnss_s', 'CNSS_P': 'bj_l_cnss_p',
        'CNSS_PENSION': 'bj_l_cnss_pension', 'CNSS_PF': 'bj_l_cnss_pf',
        'CNSS_ATMP': 'bj_l_cnss_atmp', 'VPS': 'bj_l_vps',
        'AMO_S': 'bj_l_amo_s', 'AMO_P': 'bj_l_amo_p',
        'ITS': 'bj_l_its', 'SRTB': 'bj_l_srtb', 'TOTAL_AI': 'bj_l_total_ai',
        'AVANTAGE_DEDUC': 'bj_l_avantage_deduc', 'AVANCE': 'bj_l_avance',
         'OPPOSITION': 'bj_l_opposition',
         'NET': 'bj_l_net',
    }

    @api.depends('line_ids.total', 'line_ids.code')
    def _compute_bj_line_amounts(self):
        for slip in self:
            totals = {}
            for line in slip.line_ids:
                totals[line.code] = totals.get(line.code, 0.0) + line.total
            for code, fname in self._BJ_LINE_FIELDS.items():
                slip[fname] = totals.get(code, 0.0)

    @api.model
    def _generate_benin_data_from_xml(self):
        """ Déclenché via XML après chargement des règles : nettoie les doublons et
            génère les congés natifs. Les règles sont définies dans le XML (source unique). """
        self._cleanup_benin_rules()
        from .data_injection import _generate_benin_leaves
        _generate_benin_leaves(self.env)
        return True

    @api.model
    def _cleanup_benin_rules(self):
        """ Sur la structure Bénin, ne garde actives que les règles du module
            (désactive les règles standard étrangères et les doublons de code). """
        struct = self.env.ref('paieBenin.hr_payroll_structure_benin', raise_if_not_found=False)
        if not struct:
            return
        module_rule_ids = set(self.env['ir.model.data'].sudo().search([
            ('module', '=', 'paieBenin'), ('model', '=', 'hr.salary.rule')]).mapped('res_id'))
        Rule = self.env['hr.salary.rule'].sudo().with_context(active_test=False)
        rules = Rule.search([('struct_id', '=', struct.id)])
        # Les règles du module se reconnaissent à leur enregistrement XML, et
        # non à une liste de codes tenue à la main. Cette liste a existé, et
        # elle a coûté une mise en production : la règle du treizième mois,
        # ajoutée au fichier de données sans y être inscrite, a été prise pour
        # une règle étrangère et éteinte à chaque chargement. Elle portait son
        # compte, la suite de tests était verte, le build est passé — et la
        # paie de décembre serait sortie sans gratification.
        our_codes = set(
            rules.filtered(lambda r: r.id in module_rule_ids).mapped('code'))
        if not our_codes:
            # Aucune règle du module identifiable : données pas encore
            # chargées, ou enregistrements perdus. Désactiver « tout ce qui
            # n'est pas à nous » sans savoir ce qui est à nous viderait la
            # structure de paie. On préfère ne rien faire.
            return
        # 1) Désactiver les règles étrangères (standard Odoo non utilisées ici)
        foreign = rules.filtered(lambda r: r.code not in our_codes and r.active)
        if foreign:
            foreign.write({'active': False})
        # 2) Pour nos codes, ne garder active que la règle du module
        for code in our_codes:
            same = rules.filtered(lambda r: r.code == code and r.active)
            if len(same) > 1:
                keep = same.filtered(lambda r: r.id in module_rule_ids)[:1] or same[:1]
                (same - keep).write({'active': False})

    def _calculate_its_from_amount(self, amount):
        """ Applique le barème progressif du Bénin à une assiette mensuelle.

        Le barème n'est plus écrit ici : il est stocké par société et modifiable
        depuis Configuration > Paie. Une évolution de la loi de finances se
        traduit désormais par une saisie, non par une modification de code.

        Méthode conservée car des règles de salaire personnalisées créées
        directement en base peuvent l'appeler.
        """
        self.ensure_one()
        company = self.company_id or self.env.company
        return company._bj_compute_its(amount)

