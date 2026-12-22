# -*- coding: utf-8 -*-
"""Les champs de paie ne doivent jamais bloquer la lecture d'un employé.

Le piège que ces tests verrouillent : un champ de paie ajouté sur
``hr.employee`` sans restriction de groupe devient un champ « privé » absent
de ``hr.employee.public``. Dès lors, tout utilisateur sans droit RH qui lit un
employé sans préciser de champs — ce que fait le chargement du point de vente
— reçoit « ces champs ne sont pas disponibles pour les profils publics des
employés », et l'écran s'arrête là. C'est ainsi qu'une caissière s'est vue
refuser l'impression du brouillard de caisse.
"""
from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import BeninPayrollCommon

# Les champs posés par le module sur la fiche salarié.
CHAMPS_PAIE = (
    'salaire_base_categoriel', 'sursalaire', 'bj_civility', 'bj_qualification',
    'bj_ifu', 'bj_amo_premium', 'bj_vps_exempt_until', 'prime_transport',
    'prime_logement', 'prime_rendement', 'prime_anciennete',
    'prime_responsabilite', 'prime_caisse', 'prime_emulation',
    'prime_speciale', 'primes_diverses', 'bj_avantage_categorie',
    'bj_av_logement', 'bj_av_domesticite', 'bj_av_electricite', 'bj_av_eau',
    'bj_av_telephone', 'bj_av_nourriture', 'bj_av_vehicule4',
    'bj_av_vehicule2', 'avantage_logement', 'avantage_repas',
    'avantage_vehicule', 'avantage_moto', 'avantage_voiture',
)


@tagged('post_install', '-at_install')
class TestEmployeePublicProfile(BeninPayrollCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.caissier = cls.env['res.users'].create({
            'name': "Caissière test",
            'login': 'bj_caissiere_test',
            'company_id': cls.company.id,
            'company_ids': [(6, 0, cls.company.ids)],
            'group_ids': [(6, 0, [cls.env.ref('base.group_user').id])],
        })

    def test_every_payroll_field_carries_a_group(self):
        """Aucun champ de paie ne reste ouvert à tous les internes."""
        champs = self.env['hr.employee']._fields
        for nom in CHAMPS_PAIE:
            self.assertIn(nom, champs, "Champ disparu de la fiche : %s" % nom)
            self.assertTrue(
                champs[nom].groups,
                "%s n'a pas de restriction de groupe : il bloquera la lecture "
                "des employés par les utilisateurs sans droit RH." % nom)

    def test_a_plain_user_does_not_see_the_payroll_fields(self):
        """Pour un utilisateur sans droit RH, ces champs n'existent pas."""
        visibles = self.env['hr.employee'].with_user(self.caissier).fields_get(
            attributes=['string'])
        for nom in CHAMPS_PAIE:
            self.assertNotIn(nom, visibles, "%s reste exposé." % nom)

    def test_payroll_keeps_access_to_its_own_fields(self):
        """La restriction ne doit pas enfermer la paie elle-même."""
        visibles = self.env['hr.employee'].fields_get(attributes=['string'])
        for nom in CHAMPS_PAIE:
            self.assertIn(nom, visibles,
                          "%s n'est plus accessible à la paie." % nom)

    def test_an_employee_reads_without_naming_fields(self):
        """Le chemin exact du bug : read() sans liste de champs."""
        employe = self.employee.with_user(self.caissier)
        try:
            employe.read()
        except AccessError as erreur:
            if 'public' in str(erreur) or 'publics' in str(erreur):
                self.fail("La lecture d'un employé échoue encore : %s" % erreur)
            self.skipTest(
                "Lecture de hr.employee fermée au niveau du modèle sur cette "
                "base : le champ de bataille n'est pas ici.")
