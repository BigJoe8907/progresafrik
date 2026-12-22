# -*- coding: utf-8 -*-
from odoo import _, api, fields, models

# Marque posée sur les écritures que ce module déclenche lui-même. Sans elle,
# répercuter le salaire d'une case rappellerait write(), qui répercuterait à
# nouveau : la garde arrête la chaîne au premier tour.
_REPERCUSSION = 'salary_grid_repercussion'

# Rémunération : réservée aux RH (voir hr_employee.py).
_HR = 'hr.group_hr_user'


class HrVersion(models.Model):
    """Extension du contrat pour intégrer la grille salariale.

    Odoo 19 : le module hr_contract n'existe plus. Le contrat est une
    « version » de la fiche employé (hr.version) : c'est elle qui porte le
    salaire (wage), les dates du contrat et, désormais, la position dans la
    grille. Une nouvelle version recopie la précédente, position comprise.

    C'EST LA GRILLE QUI FIXE LE SALAIRE DE BASE. On choisit une classe et un
    échelon, la case correspondante est retrouvée, et son montant devient le
    salaire de base du contrat.

    Le module faisait l'inverse jusqu'ici : la grille ne servait qu'à situer
    le poste et ne proposait son montant que sur un salaire vide. Ce choix
    tenait à la grille précédente — celle de la fonction publique — dont
    aucun des 132 salaires repris ne tombait sur une case. Avec la grille de
    Vital Finance, le barème EST la rémunération : le salaire en découle.
    """

    _inherit = 'hr.version'

    # ------------------------------------------------------------------
    # La position, telle qu'on la choisit
    # ------------------------------------------------------------------
    # Cent cases dans une seule liste déroulante, c'est une liste qu'on
    # parcourt. Deux listes — la classe, puis l'échelon — c'est la façon dont
    # le tableau est lu, et dont la position est annoncée à l'intéressé.
    grille_categorie_id = fields.Many2one(
        comodel_name='salary_grid.categorie_salariale',
        string="Classe", tracking=True, ondelete='restrict', groups=_HR,
        help="Classe de la grille : S1 à C4. Avec l'échelon, elle détermine "
             "le salaire de base.")
    grille_echelon_id = fields.Many2one(
        comodel_name='salary_grid.echelon_salariale',
        string="Échelon", tracking=True, ondelete='restrict', groups=_HR,
        help="Échelon dans la classe, de 1 à 10. Chaque échelon vaut le "
             "précédent majoré de 5 %.")

    grille_salaire = fields.Many2one(
        comodel_name='salary_grid.grille_salaire',
        string='Case de la grille',
        tracking=True,
        ondelete='restrict',
        groups=_HR,
        help="Case retrouvée à partir de la classe et de l'échelon. Son "
             "montant devient le salaire de base : le modifier à la main "
             "crée un écart au barème, qui s'affiche.")

    # ------------------------------------------------------------------
    # Résolution
    # ------------------------------------------------------------------
    def _grille_case_pour(self, categorie, echelon):
        """La case au croisement d'une classe et d'un échelon, s'il y en a une."""
        Case = self.env['salary_grid.grille_salaire']
        if not (categorie and echelon):
            return Case.browse()
        return Case.search([('categ_id', '=', categorie.id),
                            ('ech_id', '=', echelon.id)], limit=1)

    # ------------------------------------------------------------------
    # ONCHANGE — ce qui se passe à l'écran
    # ------------------------------------------------------------------
    @api.onchange('contract_type_id')
    def _onchange_type_id(self):
        """Filtre les cases selon le type de contrat sélectionné.

        Une case sans type de contrat reste proposée : c'est le cas de la
        grille officielle, livrée avant que le moindre type de contrat
        n'existe. La filtrer aurait rendu la grille invisible à l'écran tout
        en la laissant en base — le genre de disparition qu'on met une
        journée à comprendre.
        """
        domain = []
        if self.contract_type_id:
            grille_ids = self.contract_type_id.grilles_salaire.ids
            domain = ['|', ('types_contrat', '=', False), ('id', 'in', grille_ids)]
        return {'domain': {'grille_salaire': domain}}

    @api.onchange('grille_categorie_id', 'grille_echelon_id')
    def _onchange_grille_position(self):
        """Classe + échelon donnent la case, la case donne le salaire de base."""
        self.ensure_one()
        if not (self.grille_categorie_id and self.grille_echelon_id):
            return None
        case = self._grille_case_pour(self.grille_categorie_id,
                                      self.grille_echelon_id)
        if not case:
            # La case précédente n'est pas vidée en silence : le salaire
            # resterait celui d'une position qui ne serait plus affichée.
            return {'warning': {
                'title': _("Cette case n'existe pas"),
                'message': _(
                    "La grille ne comporte pas de case %(classe)s — échelon "
                    "%(echelon)s. Le salaire de base n'a pas été modifié.",
                    classe=(self.grille_categorie_id.code
                            or self.grille_categorie_id.name),
                    echelon=self.grille_echelon_id.name),
            }}
        self.grille_salaire = case
        self.wage = case.montant
        return None

    @api.onchange('grille_salaire')
    def _onchange_grille_salaire(self):
        """Le salaire de base suit la case, toujours.

        Il n'y a plus de « on ne remplit que si c'est vide » : choisir une
        case, c'est fixer le salaire. Un salarié payé hors barème se saisit
        sans case, ou garde sa case et voit l'écart s'afficher.
        """
        for record in self:
            case = record.grille_salaire
            if not case:
                continue
            record.grille_categorie_id = case.categ_id
            record.grille_echelon_id = case.ech_id
            record.wage = case.montant

    # ------------------------------------------------------------------
    # CRUD : le même enchaînement, hors écran
    # ------------------------------------------------------------------
    # Un import, une écriture par l'API ou une modification groupée ne
    # passent par aucun onchange. Sans cette reprise, la même saisie ne
    # produirait pas le même résultat selon qu'elle vient du formulaire ou
    # d'un fichier.
    def _grille_repercuter(self, vals):
        """Aligne case, position et salaire après une écriture."""
        if self.env.context.get(_REPERCUSSION):
            return
        pose_position = ('grille_categorie_id' in vals
                         or 'grille_echelon_id' in vals)
        pose_case = 'grille_salaire' in vals
        if not (pose_position or pose_case):
            return

        for record in self:
            maj = {}
            case = record.grille_salaire
            if pose_position and not pose_case:
                case = record._grille_case_pour(record.grille_categorie_id,
                                                record.grille_echelon_id)
                if case != record.grille_salaire:
                    maj['grille_salaire'] = case.id
            elif case:
                if record.grille_categorie_id != case.categ_id:
                    maj['grille_categorie_id'] = case.categ_id.id
                if record.grille_echelon_id != case.ech_id:
                    maj['grille_echelon_id'] = case.ech_id.id

            # Le salaire suit la case, sauf si l'écriture en porte un
            # explicitement. Une reprise de données qui apporte les deux
            # affirme les deux : on ne lui substitue pas le barème. Un salaire
            # à zéro n'affirme rien — c'est la valeur d'un contrat qu'on vient
            # d'ouvrir — et la case le fixe.
            if case and not vals.get('wage') and record.wage != case.montant:
                maj['wage'] = case.montant

            if maj:
                record.with_context(**{_REPERCUSSION: True}).write(maj)

    # ------------------------------------------------------------------
    # Renouvellement : la position suit le salarié d'une version à l'autre
    # ------------------------------------------------------------------
    # Une nouvelle version créée depuis la fiche (create_version) recopie la
    # précédente, position comprise. Une version créée autrement (import,
    # API) naîtrait sans position : la fiche employé afficherait une grille
    # vide, et la RH devrait tout ressaisir. Elle reprend donc la position de
    # la dernière version du salarié, tant qu'on ne lui en donne pas une autre.
    _GRILLE_CHAMPS = ('grille_categorie_id', 'grille_echelon_id', 'grille_salaire')

    @api.model
    def _grille_contrat_precedent(self, employee_id, sauf=None):
        """La dernière version du salarié qui porte une position, ou rien."""
        if not employee_id:
            return self.browse()
        domaine = [('employee_id', '=', employee_id),
                   ('grille_salaire', '!=', False)]
        if sauf:
            domaine.append(('id', 'not in', sauf))
        return self.search(domaine, order='date_version desc, id desc', limit=1)

    @api.onchange('employee_id')
    def _onchange_employee_grille(self):
        """À l'écran : le nouveau contrat montre aussitôt la position reprise."""
        for record in self:
            if record._origin.id or any(record[f] for f in self._GRILLE_CHAMPS):
                continue
            precedent = self._grille_contrat_precedent(record.employee_id.id)
            if not precedent:
                continue
            record.grille_categorie_id = precedent.grille_categorie_id
            record.grille_echelon_id = precedent.grille_echelon_id
            record.grille_salaire = precedent.grille_salaire
            if not record.wage:
                record.wage = precedent.grille_salaire.montant

    def _grille_reprendre_position(self, vals_list):
        """Hors écran : la même reprise, pour un import ou un appel d'API."""
        for vals in vals_list:
            if any(f in vals for f in self._GRILLE_CHAMPS):
                continue
            precedent = self._grille_contrat_precedent(vals.get('employee_id'))
            if not precedent:
                continue
            vals.update({
                'grille_categorie_id': precedent.grille_categorie_id.id,
                'grille_echelon_id': precedent.grille_echelon_id.id,
                'grille_salaire': precedent.grille_salaire.id,
            })
            # Un salaire saisi est un salaire renégocié : on le garde, et
            # l'écart au barème le montrera. Sans salaire, c'est le barème.
            if not vals.get('wage'):
                vals['wage'] = precedent.grille_salaire.montant
        return vals_list

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.context.get(_REPERCUSSION):
            vals_list = self._grille_reprendre_position(
                [dict(vals) for vals in vals_list])
        records = super().create(vals_list)
        for record, vals in zip(records, vals_list):
            record._grille_repercuter(vals)
        return records

    def write(self, vals):
        """La masse de la grille est un champ calculé et stocké : elle suit
        seule. Il ne reste ici qu'à réaligner case, position et salaire."""
        res = super().write(vals)
        self._grille_repercuter(vals)
        return res

    def unlink(self):
        """Recalcule la masse salariale des grilles après suppression de versions."""
        grilles = self.mapped('grille_salaire')
        res = super().unlink()
        # La masse est un champ computed/stored, le recalcul est automatique.
        # On force le recalcul explicitement pour les grilles concernées.
        grilles._compute_masse()
        return res
