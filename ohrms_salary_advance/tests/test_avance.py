# -*- coding: utf-8 -*-
"""Avances sur salaire : echeancier libre et fenetre de demande."""
import datetime as dt

from odoo import fields
from odoo.addons.paieBenin.tests.common import BeninPayrollCommon
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestAvanceSurSalaire(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee = cls.env['hr.employee'].create({
            'name': "Salarie avance",
            'company_id': cls.env.company.id,
        })

    def _avance(self, montant=500000.0, mois=6, **valeurs):
        vals = {
            'employee_id': self.employee.id,
            'advance': montant,
            'nb_mensualites': mois,
            'company_id': self.env.company.id,
        }
        vals.update(valeurs)
        return self.env['salary.advance'].create(vals)

    def _echeances(self, avance, montants, depart=None):
        """Remplace l'echeancier par des montants choisis a la main."""
        depart = depart or dt.date(2026, 10, 1)
        avance.line_ids = [(5, 0, 0)] + [
            (0, 0, {'date': depart + dt.timedelta(days=31 * i),
                    'amount': m})
            for i, m in enumerate(montants)]
        return avance

    # ------------------------------------------------------------------
    # La saisie manuelle des montants
    # ------------------------------------------------------------------
    def test_une_avance_se_rembourse_en_montants_inegaux(self):
        """500 000 en 300 000 puis 200 000."""
        avance = self._avance(500000.0, 2)
        self._echeances(avance, [300000.0, 200000.0])
        self.assertAlmostEqual(avance.montant_planifie, 500000.0, places=2)
        avance._check_schedule()          # ne doit pas lever

    def test_un_echeancier_qui_ne_solde_pas_est_refuse(self):
        avance = self._avance(500000.0, 2)
        self._echeances(avance, [300000.0, 150000.0])
        with self.assertRaises(UserError):
            avance._check_schedule()

    def test_le_nombre_de_mensualites_suit_l_echeancier(self):
        """Ajouter une echeance a la main ne doit plus etre refuse."""
        avance = self._avance(500000.0, 6)
        self._echeances(avance, [200000.0, 200000.0, 100000.0])
        avance._check_schedule()
        self.assertEqual(avance.nb_mensualites, 3)

    def test_le_decoupage_egal_est_reconnu_comme_tel(self):
        avance = self._avance(500000.0, 2)
        self._echeances(avance, [250000.0, 250000.0])
        self.assertTrue(avance._echeancier_est_egal())

    def test_un_decoupage_inegal_est_reconnu_comme_manuel(self):
        avance = self._avance(500000.0, 2)
        self._echeances(avance, [300000.0, 200000.0])
        self.assertFalse(avance._echeancier_est_egal())

    def test_regenerer_reprend_le_decoupage_egal(self):
        avance = self._avance(500000.0, 2)
        self._echeances(avance, [300000.0, 200000.0])
        avance.date_premiere_echeance = dt.date(2026, 10, 1)
        avance.action_generate_schedule()
        self.assertFalse(avance.echeancier_personnalise)
        self.assertEqual(len(avance.line_ids), 2)
        for ligne in avance.line_ids:
            self.assertAlmostEqual(ligne.amount, 250000.0, places=2)

    def test_une_echeance_nulle_est_refusee(self):
        from odoo.exceptions import ValidationError
        avance = self._avance(500000.0, 2)
        with self.assertRaises(ValidationError):
            self._echeances(avance, [500000.0, 0.0])

    # ------------------------------------------------------------------
    # La fenetre du 1er au 10
    # ------------------------------------------------------------------
    def test_une_date_hors_fenetre_est_refusee(self):
        aujourdhui = fields.Date.context_today(self.employee)
        avance = self._avance(date=aujourdhui.replace(day=25))
        self._echeances(avance, [500000.0])
        with self.assertRaises(UserError):
            avance._check_request_window()

    def test_une_date_dans_la_fenetre_passe(self):
        """Encore faut-il que le jour de soumission y soit aussi."""
        aujourdhui = fields.Date.context_today(self.employee)
        avance = self._avance(date=aujourdhui.replace(day=3))
        if aujourdhui.day > 10:
            with self.assertRaises(UserError):
                avance._check_request_window()
        else:
            avance._check_request_window()

    def test_le_jour_de_soumission_compte_aussi(self):
        """Taper le 5 et soumettre le 25 ne doit plus passer."""
        avance = self._avance(date=dt.date(2026, 3, 5))
        fige = self.env['salary.advance'].with_context(
            tz='UTC').browse(avance.id)
        aujourdhui = fields.Date.context_today(self.employee)
        if aujourdhui.day > 10:
            with self.assertRaises(UserError):
                fige._check_request_window()
        else:
            fige._check_request_window()

    # ------------------------------------------------------------------
    # La derniere echeance absorbe le reste
    # ------------------------------------------------------------------
    def test_la_derniere_echeance_prend_le_reste(self):
        """Le cas de la capture : 100 000 saisi sur une avance de 200 000."""
        avance = self._avance(200000.0, 3)
        self._echeances(avance, [100000.0, 66667.0, 66666.0])
        avance._reporter_le_reste()
        montants = avance.line_ids.sorted('date').mapped('amount')
        self.assertAlmostEqual(sum(montants), 200000.0, places=2)
        self.assertAlmostEqual(montants[0], 100000.0, places=2)
        self.assertAlmostEqual(montants[-1], 33333.0, places=2)

    def test_deux_saisies_successives_se_soldent(self):
        """On fixe de haut en bas, celle du bas suit."""
        avance = self._avance(200000.0, 3)
        self._echeances(avance, [100000.0, 66667.0, 66666.0])
        avance._reporter_le_reste()
        lignes = avance.line_ids.sorted('date')
        lignes[1].amount = 50000.0
        avance._reporter_le_reste()
        montants = avance.line_ids.sorted('date').mapped('amount')
        self.assertEqual([round(m) for m in montants], [100000, 50000, 50000])

    def test_un_echeancier_deja_egal_n_est_pas_touche(self):
        avance = self._avance(300000.0, 3)
        self._echeances(avance, [100000.0, 100000.0, 100000.0])
        avance._reporter_le_reste()
        self.assertEqual(
            [round(m) for m in avance.line_ids.sorted('date').mapped('amount')],
            [100000, 100000, 100000])

    def test_un_depassement_ne_force_pas_un_montant_negatif(self):
        """Mieux vaut un ecart visible qu'une echeance impossible."""
        avance = self._avance(200000.0, 3)
        self._echeances(avance, [150000.0, 60000.0, 66666.0])
        avance._reporter_le_reste()
        derniere = avance.line_ids.sorted('date')[-1]
        self.assertGreater(derniere.amount, 0.0)
        self.assertNotEqual(avance.ecart_echeancier, 0.0,
                            "L'ecart doit rester visible.")

    def test_l_ecart_se_lit_avant_la_soumission(self):
        avance = self._avance(200000.0, 2)
        self._echeances(avance, [100000.0, 100000.0])
        self.assertAlmostEqual(avance.ecart_echeancier, 0.0, places=2)
        avance.line_ids.sorted('date')[0].amount = 120000.0
        avance.invalidate_recordset(['ecart_echeancier'])
        self.assertAlmostEqual(avance.ecart_echeancier, -20000.0, places=2)


@tagged('post_install', '-at_install')
class TestPlafondDeLAvance(TransactionCase):
    """Le plafond vaut le tiers du BRUT, et non du salaire de base.

    Le module n'appliquait aucun tiers : il acceptait toute avance
    inferieure au salaire de base, soit trois fois ce que la regle autorise.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee = cls.env['hr.employee'].create({
            'name': "Salarie plafond",
            'company_id': cls.env.company.id,
        })
        # Odoo 19 : le salaire vit sur la version de la fiche, sous contrat
        # dès qu'elle a une date de début de contrat.
        cls.employee.version_id.write({
            'wage': 600000.0,
            'contract_date_start': '2025-01-01',
            'structure_type_id': cls.env.ref('paieBenin.structure_type_benin').id,
        })

    def _avance(self, montant, **valeurs):
        vals = {
            'employee_id': self.employee.id,
            'advance': montant,
            'nb_mensualites': 2,
            'company_id': self.env.company.id,
        }
        vals.update(valeurs)
        return self.env['salary.advance'].create(vals)

    def test_le_plafond_vaut_le_tiers_du_brut(self):
        avance = self._avance(100000.0)
        self.assertAlmostEqual(avance.salaire_brut, 600000.0, places=2)
        self.assertAlmostEqual(avance.plafond_avance, 200000.0, places=2)

    def test_le_brut_englobe_les_primes_et_non_la_seule_base(self):
        """Une prime de transport releve le plafond : c'est le brut qui compte."""
        self.employee.prime_transport = 30000.0
        avance = self._avance(100000.0)
        self.assertAlmostEqual(avance.salaire_brut, 630000.0, places=2)
        self.assertAlmostEqual(avance.plafond_avance, 210000.0, places=2)

    def test_une_avance_au_dessus_du_tiers_est_refusee(self):
        avance = self._avance(250000.0)
        with self.assertRaises(UserError):
            avance._check_plafond()

    def test_une_avance_egale_au_tiers_passe(self):
        avance = self._avance(200000.0)
        avance._check_plafond()           # ne doit pas lever

    def test_l_autorisation_de_depassement_leve_le_plafond(self):
        avance = self._avance(500000.0, exceed_condition=True)
        avance._check_plafond()           # ne doit pas lever

    def test_sans_brut_connu_le_plafond_ne_bloque_rien(self):
        """Salarie sans contrat : le controle du contrat se fait ailleurs."""
        sans_contrat = self.env['hr.employee'].create({
            'name': "Sans contrat", 'company_id': self.env.company.id})
        avance = self._avance(400000.0, employee_id=sans_contrat.id)
        avance.salaire_brut = 0.0
        avance._check_plafond()           # ne doit pas lever


@tagged('post_install', '-at_install')
class TestReportSurLesBulletins(BeninPayrollCommon):
    """Une avance approuvee doit entrer dans un bulletin DEJA cree.

    `avance_salaire` est calcule et stocke, mais ses dependances ne peuvent
    pas designer les avances : le calcul les CHERCHE, il ne les suit pas.
    Sans report explicite, approuver une avance ne touchait aucun bulletin
    existant — il restait a zero et le mois se payait sans la retenue.
    """

    def _avance_approuvee(self, montant, echeance, employee=None):
        """Avance a l'etat approuve, seul etat que le bulletin regarde.

        L'etat est pose directement : le circuit complet — fenetre du 1er au
        10, comptes, ecriture comptable — fait l'objet des tests ci-dessus.
        """
        avance = self.env['salary.advance'].create({
            'employee_id': (employee or self.employee).id,
            'advance': montant,
            'nb_mensualites': 1,
            'company_id': self.company.id,
            'date': dt.date(2026, 1, 5),
        })
        avance.line_ids = [(0, 0, {'date': echeance, 'amount': montant})]
        avance.state = 'approve'
        return avance

    def test_une_avance_entre_dans_un_bulletin_deja_cree(self):
        slip = self._new_payslip()                 # janvier 2026, brouillon
        self.assertAlmostEqual(slip.avance_salaire, 0.0, places=2)

        self._avance_approuvee(30000.0, dt.date(2026, 1, 15))

        self.assertAlmostEqual(
            slip.avance_salaire, 30000.0, places=2,
            msg="L'avance approuvee n'est pas entree dans le bulletin.")

    def test_une_echeance_hors_periode_ne_retient_rien(self):
        """L'echeance de fevrier ne touche pas le bulletin de janvier."""
        slip = self._new_payslip()
        self._avance_approuvee(30000.0, dt.date(2026, 2, 15))
        self.assertAlmostEqual(slip.avance_salaire, 0.0, places=2)

    def test_une_demande_en_brouillon_n_efface_pas_une_saisie_manuelle(self):
        """Un mois anterieur a la mise en service se saisit a la main.

        Une demande qui n'est pas approuvee n'entre dans aucun bulletin :
        elle ne doit surtout pas declencher un recalcul qui remettrait la
        saisie a zero.
        """
        slip = self._new_payslip()
        slip.avance_salaire = 50000.0

        self.env['salary.advance'].create({
            'employee_id': self.employee.id,
            'advance': 30000.0,
            'nb_mensualites': 1,
            'company_id': self.company.id,
            'date': dt.date(2026, 1, 5),
        })                                   # reste en brouillon

        self.assertAlmostEqual(
            slip.avance_salaire, 50000.0, places=2,
            msg="Une demande en brouillon a efface une avance saisie a la main.")

    def test_supprimer_l_avance_retire_la_retenue(self):
        """Le bulletin doit revenir a son etat d'avant."""
        slip = self._new_payslip()
        avance = self._avance_approuvee(30000.0, dt.date(2026, 1, 15))
        self.assertAlmostEqual(slip.avance_salaire, 30000.0, places=2)

        avance.unlink()

        self.assertAlmostEqual(slip.avance_salaire, 0.0, places=2)

    def test_un_bulletin_valide_n_est_pas_reecrit(self):
        """Un bulletin valide est un engagement : il ne se reecrit pas."""
        slip = self._new_payslip()
        # Calculé avant validation, comme tout bulletin réel : sinon le calcul
        # différé d'Odoo s'exécuterait après l'avance et la compterait.
        slip.flush_recordset(['avance_salaire'])
        slip.write({'state': 'validated'})     # Odoo 19 : « done » devient « validated »

        self._avance_approuvee(30000.0, dt.date(2026, 1, 15))

        self.assertAlmostEqual(
            slip.avance_salaire, 0.0, places=2,
            msg="Un bulletin deja valide a ete reecrit dans le dos de la paie.")

    def test_une_reprise_est_ignoree_par_le_report(self):
        """Une reprise porte ses montants dans ses lignes : on n'y touche pas."""
        lot = self.env['hr.payslip.run'].create({
            'name': 'Reprise janvier 2026',
            'date_start': '2026-01-01',
            'date_end': '2026-01-31',
            'company_id': self.company.id,
            'bj_historique': True,
        })
        reprise = self._new_payslip(payslip_run_id=lot.id)
        self.assertTrue(reprise.bj_historique)

        a_rafraichir = self.env['salary.advance']._bj_bulletins_a_rafraichir(
            self.employee)

        self.assertNotIn(reprise, a_rafraichir)

    def test_un_salarie_sans_bulletin_ne_fait_rien_echouer(self):
        """Le report ne doit jamais faire echouer l'avance elle-meme."""
        seul = self.env['hr.employee'].create({
            'name': "Sans bulletin", 'company_id': self.company.id})
        avance = self._avance_approuvee(10000.0, dt.date(2026, 1, 15),
                                        employee=seul)
        self.assertEqual(avance.state, 'approve')
