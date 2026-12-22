# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import api, fields, models

# Données de rémunération : réservées aux RH.
#
# Le groupe doit figurer sur le CHAMP, pas seulement sur la vue qui l'affiche.
# Odoo scinde la fiche employé en `hr.employee` et `hr.employee.public`, et ce
# n'est pas la liste des champs demandés qu'il contrôle mais celle du lot
# PRÉCHARGÉ par l'ORM : lire un simple `user_id` suffit à embarquer tout ce qui
# touche au salaire et à faire échouer la lecture pour un utilisateur non-RH.
_HR = 'hr.group_hr_user'


class HrEmployee(models.Model):
    """La grille salariale, lisible depuis la fiche employé.

    Elle vit sur le contrat — c'est lui qui a une date, et un changement de
    grille est un changement de contrat. En Odoo 19, le contrat est la
    version de la fiche (hr.version), dont la fiche employé hérite : ces
    champs sont donc des relais vers la version affichée, écrivables, comme
    le salaire et les dates du contrat dans Odoo lui-même.
    """

    _inherit = 'hr.employee'

    # La position se choisit en deux temps — la classe, puis l'échelon — et
    # c'est elle qui fixe le salaire de base. La case en découle ; on la
    # laisse visible et saisissable parce qu'une reprise de données l'apporte
    # parfois directement.
    grille_categorie_id = fields.Many2one(
        related='version_id.grille_categorie_id', inherited=True,
        readonly=False, groups=_HR, string="Classe")
    grille_echelon_id = fields.Many2one(
        related='version_id.grille_echelon_id', inherited=True,
        readonly=False, groups=_HR, string="Échelon")

    grille_salaire = fields.Many2one(
        related='version_id.grille_salaire', inherited=True,
        readonly=False, groups=_HR,
        string="Case de la grille",
        help="Case au croisement de la classe et de l'échelon. Son montant "
             "devient le salaire de base.")

    # Niveau technique : la grille de Vital Finance n'a pas d'échelles, une
    # est créée par classe pour porter le rattachement. Conservé parce que le
    # modèle s'en sert, masqué parce qu'il n'apprend rien.
    grille_echelle_id = fields.Many2one(
        related='grille_salaire.echelle_id', readonly=True, groups=_HR,
        string="Échelle")
    grille_indice = fields.Integer(
        related='grille_salaire.indice', readonly=True, groups=_HR,
        string="Indice")
    grille_montant = fields.Float(
        related='grille_salaire.montant', readonly=True, groups=_HR,
        string="Montant de la case", digits='Payroll')

    # Depuis que la case fixe le salaire, l'écart vaut normalement zéro. Il ne
    # devient non nul que si quelqu'un a réécrit le salaire à la main après
    # coup, ou si le barème a été revalorisé sans que la case soit reprise.
    # C'est donc devenu un signal, et non plus le cas courant — raison de plus
    # pour qu'il reste affiché.
    grille_ecart = fields.Float(
        string="Écart au barème", compute='_compute_grille_ecart',
        groups=_HR, digits='Payroll',
        help="Différence entre le salaire de base et le montant de la case. "
             "Il devrait être nul : s'il ne l'est pas, le salaire a été "
             "modifié après le choix de la case.")

    # ------------------------------------------------------------------
    # Aide à la saisie : on montre, on ne décide pas
    # ------------------------------------------------------------------
    # Retrouver la case d'après le seul montant serait faux. Sur les 132
    # salaires du fichier de reprise, AUCUN ne tombe sur une case : la grille
    # va par paliers, les salaires sont négociés. Et surtout la catégorie
    # décrit le POSTE, pas la paie — deux salariés au même salaire peuvent
    # relèver de catégories différentes.
    #
    # On affiche donc les cases voisines, avec leur écart, et la RH choisit.
    # Le montant oriente le regard ; il ne remplit rien.
    grille_suggestion = fields.Html(
        string="Cases proches de ce salaire",
        compute='_compute_grille_suggestion', groups=_HR, sanitize=False)

    @api.depends('version_id.wage', 'grille_salaire')
    def _compute_grille_suggestion(self):
        Grille = self.env['salary_grid.grille_salaire']
        for employee in self:
            salaire = employee.wage or 0.0
            if employee.grille_salaire or salaire <= 0:
                employee.grille_suggestion = False
                continue

            # On prend le montant voisin, PUIS toutes les cases qui le
            # portent : 38 montants de la grille sont partagés par plusieurs
            # cases, et n'en montrer qu'une masquerait justement l'ambiguïté
            # qu'on veut faire voir.
            cases = Grille.browse()
            bas = Grille.search([('montant', '<=', salaire)],
                                order='montant desc', limit=1)
            if bas:
                cases |= Grille.search([('montant', '=', bas.montant)])
            haut = Grille.search([('montant', '>', salaire)],
                                 order='montant asc', limit=1)
            if haut:
                cases |= Grille.search([('montant', '=', haut.montant)])
            if not cases:
                employee.grille_suggestion = False
                continue

            lignes = []
            for case in cases.sorted('montant'):
                ecart = salaire - (case.montant or 0.0)
                signe = "au-dessus" if ecart > 0 else "en dessous"
                lignes.append(
                    "<tr>"
                    "<td class='fw-bold'>%s</td>"
                    "<td>%s</td>"
                    "<td>%s</td>"
                    "<td class='text-end'>%s</td>"
                    "<td class='text-end text-muted'>%s de %s</td>"
                    "</tr>" % (
                        case.code or "",
                        case.categ_id.display_name or "",
                        case.ech_id.name or "",
                        "{:,.0f}".format(case.montant or 0.0).replace(",", " "),
                        signe,
                        "{:,.0f}".format(abs(ecart)).replace(",", " ")))

            return_html = (
                "<div class='table-responsive'>"
                "<table class='table table-sm mb-1'>"
                "<thead><tr>"
                "<th>Case</th><th>Catégorie</th><th>Échelon</th>"
                "<th class='text-end'>Montant</th>"
                "<th class='text-end'>Ce salaire est…</th>"
                "</tr></thead><tbody>%s</tbody></table>"
                "<small class='text-muted'>La catégorie décrit le poste, pas "
                "la paie : ces cases sont proposées d'après le montant seul, "
                "à confirmer par la fonction occupée.</small></div>"
                % "".join(lignes))
            employee.grille_suggestion = Markup(return_html)

    @api.depends('version_id.wage', 'grille_salaire', 'grille_salaire.montant')
    def _compute_grille_ecart(self):
        for employee in self:
            if employee.grille_salaire:
                employee.grille_ecart = (employee.wage or 0.0) - (
                    employee.grille_salaire.montant or 0.0)
            else:
                employee.grille_ecart = 0.0
