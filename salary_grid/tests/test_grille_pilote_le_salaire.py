# -*- coding: utf-8 -*-
"""La grille fixe le salaire de base : classe + échelon donnent le montant.

Ce fichier remplace test_grille_non_prioritaire.py, qui vérifiait exactement
l'inverse. Ce n'est pas une correction de bogue mais un changement de règle :
la grille précédente — celle de la fonction publique — ne correspondait à
aucun salaire réel, et le salaire convenu faisait foi. La grille de Vital
Finance EST le barème appliqué ; le salaire en découle.
"""
from odoo.tests import TransactionCase, tagged


def _salarie_sous_contrat(env, nom):
    """Un salarié et son contrat en cours.

    Odoo 19 : le salaire et la position dans la grille vivent sur la version
    de la fiche (hr.version) ; le contrat en cours est celle qui a une date
    de début de contrat.
    """
    salarie = env['hr.employee'].create({'name': nom})
    salarie.version_id.write({
        'contract_date_start': '2025-01-01',
        'wage': 0.0,
    })
    return salarie


@tagged('post_install', '-at_install')
class TestGrillePiloteLeSalaire(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.categorie = cls.env['salary_grid.categorie_salariale'].create({
            'name': "Classe test", 'code': 'TST', 'num_ordre': 1,
        })
        cls.echelle = cls.env['salary_grid.echelle_salariale'].create({
            'name': "Classe test", 'code': 'TST', 'num_ordre': 1,
            'categorie_id': cls.categorie.id,
        })
        cls.echelon1 = cls.env['salary_grid.echelon_salariale'].create({
            'name': "Echelon 1", 'code': 'T1', 'num_ordre': 1,
        })
        cls.echelon2 = cls.env['salary_grid.echelon_salariale'].create({
            'name': "Echelon 2", 'code': 'T2', 'num_ordre': 2,
        })
        cls.case1 = cls.env['salary_grid.grille_salaire'].create({
            'name': "Classe test echelon 1", 'code': 'TST-1', 'num_ordre': 21,
            'ech_id': cls.echelon1.id, 'echelle_id': cls.echelle.id,
            'montant': 40000.0,
        })
        cls.case2 = cls.env['salary_grid.grille_salaire'].create({
            'name': "Classe test echelon 2", 'code': 'TST-2', 'num_ordre': 22,
            'ech_id': cls.echelon2.id, 'echelle_id': cls.echelle.id,
            'montant': 42000.0,
        })

    def _salarie(self):
        return _salarie_sous_contrat(self.env, "Salarie grille")

    # ------------------------------------------------------------------
    # Le point qui compte : la case fait le salaire
    # ------------------------------------------------------------------
    def test_la_case_fixe_le_salaire(self):
        salarie = self._salarie()
        salarie.version_id.grille_salaire = self.case1
        salarie.invalidate_recordset()
        self.assertAlmostEqual(salarie.version_id.wage, 40000.0, places=2)

    def test_la_case_ecrase_un_salaire_deja_saisi(self):
        """C'est l'inversion demandée : le barème l'emporte."""
        salarie = self._salarie()
        salarie.version_id.wage = 300000.0
        salarie.version_id.grille_salaire = self.case1
        salarie.invalidate_recordset()
        self.assertAlmostEqual(salarie.version_id.wage, 40000.0, places=2)

    def test_changer_d_echelon_change_le_salaire(self):
        salarie = self._salarie()
        salarie.version_id.grille_salaire = self.case1
        salarie.version_id.grille_salaire = self.case2
        salarie.invalidate_recordset()
        self.assertAlmostEqual(salarie.version_id.wage, 42000.0, places=2)

    # ------------------------------------------------------------------
    # La position se choisit en deux temps
    # ------------------------------------------------------------------
    def test_classe_et_echelon_retrouvent_la_case(self):
        salarie = self._salarie()
        salarie.version_id.write({
            'grille_categorie_id': self.categorie.id,
            'grille_echelon_id': self.echelon2.id,
        })
        salarie.invalidate_recordset()
        self.assertEqual(salarie.version_id.grille_salaire, self.case2)
        self.assertAlmostEqual(salarie.version_id.wage, 42000.0, places=2)

    def test_la_case_renseigne_en_retour_la_classe_et_l_echelon(self):
        """Une reprise de données qui n'apporte que la case reste cohérente."""
        salarie = self._salarie()
        salarie.version_id.grille_salaire = self.case2
        salarie.invalidate_recordset()
        self.assertEqual(salarie.version_id.grille_categorie_id, self.categorie)
        self.assertEqual(salarie.version_id.grille_echelon_id, self.echelon2)

    def test_une_position_sans_case_ne_touche_a_rien(self):
        """Classe seule, sans échelon : rien à résoudre, rien à écrire."""
        salarie = self._salarie()
        salarie.version_id.wage = 123456.0
        salarie.version_id.grille_categorie_id = self.categorie
        salarie.invalidate_recordset()
        self.assertFalse(salarie.version_id.grille_salaire)
        self.assertAlmostEqual(salarie.version_id.wage, 123456.0, places=2)

    # ------------------------------------------------------------------
    # L'exception : une écriture qui affirme les deux
    # ------------------------------------------------------------------
    def test_un_salaire_explicite_dans_la_meme_ecriture_est_respecte(self):
        """Le cas de l'import : le fichier porte la case ET le salaire.

        Il affirme les deux ; on ne lui substitue pas le barème en silence.
        L'écart au barème rendra la divergence visible.
        """
        salarie = self._salarie()
        salarie.version_id.write({
            'wage': 499154.0,
            'grille_salaire': self.case1.id,
        })
        salarie.invalidate_recordset()
        self.assertAlmostEqual(salarie.version_id.wage, 499154.0, places=2)

    # ------------------------------------------------------------------
    # L'écart, devenu un signal
    # ------------------------------------------------------------------
    def test_l_ecart_est_nul_quand_la_case_a_fixe_le_salaire(self):
        salarie = self._salarie()
        salarie.version_id.grille_salaire = self.case1
        salarie.invalidate_recordset()
        self.assertAlmostEqual(salarie.grille_ecart, 0.0, places=2)

    def test_l_ecart_apparait_si_le_salaire_est_reecrit_apres_coup(self):
        salarie = self._salarie()
        salarie.version_id.grille_salaire = self.case1
        salarie.version_id.wage = 55000.0
        salarie.invalidate_recordset()
        self.assertAlmostEqual(salarie.grille_ecart, 15000.0, places=2)

    def test_sans_case_l_ecart_est_nul(self):
        salarie = self._salarie()
        salarie.version_id.wage = 300000.0
        salarie.invalidate_recordset()
        self.assertAlmostEqual(salarie.grille_ecart, 0.0, places=2)

    # ------------------------------------------------------------------
    # Le barème bouge : les salaires suivent
    # ------------------------------------------------------------------
    def test_revaloriser_une_case_revalorise_les_salaires(self):
        salarie = self._salarie()
        salarie.version_id.grille_salaire = self.case1
        self.case1.montant = 44000.0
        salarie.invalidate_recordset()
        self.assertAlmostEqual(salarie.version_id.wage, 44000.0, places=2)


@tagged('post_install', '-at_install')
class TestSuggestionDeCase(TransactionCase):
    """Les cases voisines du salaire, montrees sans rien decider.

    La suggestion garde son utilite : elle sert aux salaries qu'on reprend
    sans position connue, pour situer leur salaire dans le nouveau bareme.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # La grille livrée compte cent cases : leurs montants s'intercalent
        # entre ceux du test, et la suggestion proposait les siennes. Le test
        # porte sur la mécanique, pas sur le barème livré.
        # Une base qui a déjà des contrats rattachés à la grille livrée
        # refuserait la suppression : on les détache d'abord (le test est
        # annulé à la fin, rien n'est perdu).
        cls.env['hr.version'].with_context(active_test=False).search(
            [('grille_salaire', '!=', False)]).write({'grille_salaire': False})
        cls.env['salary_grid.grille_salaire'].search([]).unlink()
        cls.categorie = cls.env['salary_grid.categorie_salariale'].create({
            'name': "Categorie S", 'code': 'S', 'num_ordre': 1,
            'fonction': "Suggestion",
        })
        cls.echelle = cls.env['salary_grid.echelle_salariale'].create({
            'name': "Echelle S", 'code': 'ECH-S', 'num_ordre': 1,
            'categorie_id': cls.categorie.id,
        })
        cls.echelle2 = cls.env['salary_grid.echelle_salariale'].create({
            'name': "Echelle S2", 'code': 'ECH-S2', 'num_ordre': 2,
            'categorie_id': cls.categorie.id,
        })
        cls.cases = cls.env['salary_grid.grille_salaire']
        for i, (code, ech, montant) in enumerate([
                ('S1', cls.echelle, 100000.0),
                ('S2', cls.echelle, 200000.0),
                ('S3', cls.echelle, 300000.0)], start=1):
            cls.cases |= cls.env['salary_grid.grille_salaire'].create({
                'name': code, 'code': code, 'num_ordre': i,
                'echelle_id': ech.id, 'montant': montant, 'indice': 100 * i,
            })

    def _salarie(self, salaire):
        salarie = _salarie_sous_contrat(self.env, "Suggestion test")
        salarie.version_id.wage = salaire
        salarie.invalidate_recordset()
        return salarie

    def test_sans_grille_les_cases_voisines_sont_proposees(self):
        salarie = self._salarie(250000.0)
        self.assertTrue(salarie.grille_suggestion)
        self.assertIn("S2", salarie.grille_suggestion)
        self.assertIn("S3", salarie.grille_suggestion)

    def test_avec_une_grille_plus_rien_n_est_propose(self):
        """La suggestion ne sert qu'a choisir : le choix fait, elle disparait."""
        salarie = self._salarie(250000.0)
        salarie.version_id.grille_salaire = self.cases[0]
        salarie.invalidate_recordset()
        self.assertFalse(salarie.grille_suggestion)

    def test_sans_salaire_rien_n_est_propose(self):
        salarie = self._salarie(0.0)
        self.assertFalse(salarie.grille_suggestion)

    def test_la_suggestion_n_ecrit_jamais_la_grille(self):
        """Le point qui compte : montrer n'est pas decider."""
        salarie = self._salarie(250000.0)
        self.assertTrue(salarie.grille_suggestion)
        salarie.invalidate_recordset()
        self.assertFalse(salarie.grille_salaire,
                         "La suggestion ne doit rien renseigner.")
        self.assertAlmostEqual(salarie.version_id.wage, 250000.0, places=2)

    def test_l_ambiguite_est_montree_et_non_masquee(self):
        """Deux cases au meme montant doivent apparaitre toutes les deux."""
        jumelle = self.env['salary_grid.grille_salaire'].create({
            'name': 'S2bis', 'code': 'S2BIS', 'num_ordre': 9,
            'echelle_id': self.echelle2.id, 'montant': 200000.0,
            'indice': 250,
        })
        salarie = self._salarie(250000.0)
        self.assertIn("S2BIS", salarie.grille_suggestion)
        self.assertIn(jumelle.code, salarie.grille_suggestion)

    def test_un_salaire_au_dessus_de_la_grille_propose_le_dernier_echelon(self):
        salarie = self._salarie(900000.0)
        self.assertIn("S3", salarie.grille_suggestion)
