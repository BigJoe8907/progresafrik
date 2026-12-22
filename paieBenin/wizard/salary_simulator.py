# -*- coding: utf-8 -*-
"""Simulateur de salaire — du brut vers le net, et du net vers le brut.

Le simulateur ne refait pas le calcul de la paie : il l'appelle. Chaque
retenue vient des mêmes méthodes que le bulletin, portées par un bulletin
en mémoire qui n'est jamais enregistré. Un simulateur qui recopierait les
formules finirait par diverger — et c'est justement quand le simulateur et
le bulletin se contredisent qu'on cesse de croire les deux.

Rien n'est écrit sur les employés, les contrats ni les bulletins. Le seul
enregistrement créé est celui de l'assistant, qu'Odoo purge comme tous les
assistants.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_round


class BeninSalarySimulator(models.TransientModel):
    _name = 'benin.salary.simulator'
    _description = "Simulateur de salaire (Bénin)"

    # ------------------------------------------------------------------
    # Ce qu'on saisit
    # ------------------------------------------------------------------
    company_id = fields.Many2one(
        'res.company', string="Société", required=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id', readonly=True)

    sens = fields.Selection([
        ('brut_net', "Du brut vers le net"),
        ('net_brut', "Du net vers le brut"),
    ], string="Sens du calcul", default='brut_net', required=True)

    montant = fields.Monetary(
        string="Montant de départ",
        help="Le salaire de base à partir duquel calculer, ou le net à payer "
             "à atteindre, selon le sens choisi.")

    employee_id = fields.Many2one(
        'hr.employee', string="Reprendre un salarié",
        help="Facultatif. Reprend ses primes et avantages pour simuler sur "
             "son cas réel. Sa fiche n'est jamais modifiée.")

    date_reference = fields.Date(
        string="Mois simulé", required=True,
        default=fields.Date.context_today,
        help="Sert à savoir si la redevance audiovisuelle s'applique : elle "
             "ne tombe qu'en mars et en juin.")

    prime_transport = fields.Monetary(string="Indemnité de transport")
    autres_primes = fields.Monetary(
        string="Autres primes",
        help="Logement, ancienneté, responsabilité, primes diverses… tout ce "
             "qui entre dans le brut imposable.")
    avantages_nature = fields.Monetary(
        string="Avantages en nature",
        help="Entrent dans le brut imposable puis se déduisent du net : le "
             "salarié en jouit, il ne les reçoit pas en argent.")

    # ------------------------------------------------------------------
    # Ce qu'on lit
    # ------------------------------------------------------------------
    res_base = fields.Monetary(string="Salaire de base", compute='_compute_resultats')
    res_brut = fields.Monetary(string="Brut imposable", compute='_compute_resultats')
    res_transport_exonere = fields.Monetary(
        string="dont transport exonéré", compute='_compute_resultats')
    res_base_cotisable = fields.Monetary(
        string="Base cotisable", compute='_compute_resultats')

    res_cnss_sal = fields.Monetary(string="CNSS salariale", compute='_compute_resultats')
    res_its_base = fields.Monetary(string="Base de l'ITS", compute='_compute_resultats')
    res_its = fields.Monetary(string="ITS", compute='_compute_resultats')
    res_srtb = fields.Monetary(string="Redevance SRTB", compute='_compute_resultats')
    res_avantages_deduits = fields.Monetary(
        string="Avantages déduits du net", compute='_compute_resultats')
    res_net = fields.Monetary(string="Net à payer", compute='_compute_resultats')

    res_cnss_pension = fields.Monetary(
        string="CNSS pension", compute='_compute_resultats')
    res_cnss_pf = fields.Monetary(
        string="Prestations familiales", compute='_compute_resultats')
    res_cnss_atmp = fields.Monetary(
        string="Risques professionnels", compute='_compute_resultats')
    res_vps = fields.Monetary(string="VPS", compute='_compute_resultats')
    res_charges_pat = fields.Monetary(
        string="Total charges patronales", compute='_compute_resultats')
    res_cout_employeur = fields.Monetary(
        string="Coût total employeur", compute='_compute_resultats')

    res_taux_retenues = fields.Float(
        string="Retenues salariales", compute='_compute_resultats', digits=(5, 2))
    res_ecart_net = fields.Monetary(
        string="Écart sur le net visé", compute='_compute_resultats',
        help="Ce qui reste après convergence. Le barème progresse par "
             "tranches : un net donné n'a pas toujours de brut exact au franc.")
    # L'évaluateur d'expressions des vues ne connaît pas abs(). La vue
    # écrivait invisible="… abs(res_ecart_net) < 1" : l'expression échouait,
    # et c'est le formulaire entier qui refusait de s'afficher. Le test se
    # fait donc ici, où Python est chez lui.
    res_ecart_notable = fields.Boolean(
        string="Écart à signaler", compute='_compute_resultats')

    # Le détail tranche par tranche. Sans lui, l'impôt est un montant qu'il
    # faut croire ; avec lui, on voit d'où vient chaque franc et on peut le
    # refaire à la main. C'est ce qu'on demande en premier quand un bulletin
    # surprend.
    res_its_detail = fields.Html(
        string="Détail de l'impôt par tranche",
        compute='_compute_resultats', sanitize=False)

    # ------------------------------------------------------------------
    # Le bulletin témoin : jamais enregistré, jamais affiché.
    # ------------------------------------------------------------------
    def _bulletin_temoin(self):
        """Bulletin non enregistré, porteur du calcul réel.

        `new()` ne touche pas la base. Ce bulletin n'existe que le temps du
        calcul, mais il répond aux mêmes méthodes que celui qui sera édité —
        ce qui est tout l'intérêt de la manœuvre.
        """
        self.ensure_one()
        struct = self.env.ref('paieBenin.hr_payroll_structure_benin',
                              raise_if_not_found=False)
        debut = self.date_reference.replace(day=1) if self.date_reference else False
        vals = {
            'company_id': self.company_id.id,
            'date_from': debut,
            'date_to': self.date_reference,
            'prime_transport': self.prime_transport,
        }
        if struct:
            vals['struct_id'] = struct.id
        Payslip = self.env['hr.payslip']
        return Payslip.new({k: v for k, v in vals.items() if k in Payslip._fields})

    def _decomposer(self, base, temoin):
        """Décompose un salaire de base en toutes ses lignes.

        Un seul passage produit le net ET le détail. Afficher des lignes
        obtenues autrement que le total, c'est se préparer un écran dont la
        somme ne tombe pas juste.
        """
        self.ensure_one()
        company = self.company_id
        brut = (base + self.prime_transport + self.autres_primes
                + self.avantages_nature)
        exonere = temoin._bj_transport_exonere()
        cotisable = max(0.0, brut - exonere)

        cnss_sal = temoin._bj_cnss_employee_amount(cotisable)
        its_base = temoin._bj_its_base(cotisable)
        its = float_round(company._bj_compute_its(its_base), precision_rounding=1)
        srtb = temoin._bj_srtb_amount()

        return {
            'base': base,
            'brut': brut,
            'transport_exonere': exonere,
            'cotisable': cotisable,
            'cnss_sal': cnss_sal,
            'its_base': its_base,
            'its': its,
            'srtb': srtb,
            'avantages': self.avantages_nature,
            # Les avantages en nature gonflent le brut imposable puis se
            # retranchent du net : le salarié en jouit, il ne les touche pas.
            'net': brut - self.avantages_nature - cnss_sal - its - srtb,
            'cnss_pension': temoin._bj_cnss_pension_amount(cotisable),
            'cnss_pf': temoin._bj_cnss_family_amount(cotisable),
            'cnss_atmp': temoin._bj_cnss_atmp_amount(cotisable),
            'vps': temoin._bj_vps_amount(cotisable),
        }

    def _base_pour_net(self, net_vise, temoin):
        """Cherche le salaire de base qui produit le net demandé.

        Par dichotomie, pas par formule inverse : le barème de l'ITS est
        progressif par tranches et la CNSS peut être plafonnée, si bien que le
        net n'est pas une fonction affine du brut. Une formule inversée serait
        juste sur une tranche et fausse sur les autres — et fausse sans le
        dire, ce qui est pire.

        Le net croît avec la base : la dichotomie converge donc toujours.
        """
        self.ensure_one()
        if net_vise <= 0:
            return 0.0
        bas, haut = 0.0, max(net_vise * 4.0, 1000000.0)
        # La borne haute doit dépasser la cible avant de resserrer.
        for _essai in range(20):
            if self._decomposer(haut, temoin)['net'] >= net_vise:
                break
            haut *= 2.0
        for _tour in range(60):
            if haut - bas < 0.5:
                break
            milieu = (bas + haut) / 2.0
            if self._decomposer(milieu, temoin)['net'] < net_vise:
                bas = milieu
            else:
                haut = milieu
        return float_round(haut, precision_rounding=1)

    def _detail_its(self, assiette):
        """Tableau de l'impôt, tranche par tranche.

        Les bornes viennent du barème de la société, pas d'une copie : si
        quelqu'un modifie un taux dans la configuration, ce tableau le montre
        et le total qu'il affiche reste celui du bulletin.
        """
        self.ensure_one()
        devise = self.currency_id.name or "F CFA"

        def montant(valeur):
            return "{:,.0f}".format(valeur).replace(",", " ")

        lignes = []
        precedent = 0.0
        for limite, taux in self.company_id._bj_get_its_brackets():
            infini = limite == float('inf')
            if infini:
                libelle = "au-delà de %s" % montant(precedent)
            elif precedent == 0.0:
                libelle = "jusqu'à %s" % montant(limite)
            else:
                libelle = "%s — %s" % (montant(precedent), montant(limite))

            if assiette <= precedent:
                part, impot = 0.0, 0.0
            else:
                part = (assiette if infini else min(assiette, limite)) - precedent
                impot = part * taux

            lignes.append(
                "<tr>"
                "<td>%s</td>"
                "<td class='text-end'>%.0f %%</td>"
                "<td class='text-end'>%s</td>"
                "<td class='text-end fw-bold'>%s</td>"
                "</tr>" % (libelle, taux * 100.0, montant(part), montant(impot)))
            if not infini:
                precedent = limite

        return Markup(
            "<div class='table-responsive'>"
            "<table class='table table-sm mb-0 align-middle'>"
            "<thead><tr>"
            "<th>Tranche (%s)</th>"
            "<th class='text-end'>Taux</th>"
            "<th class='text-end'>Montant imposable</th>"
            "<th class='text-end'>Impôt</th>"
            "</tr></thead><tbody>%s</tbody>"
            "<tfoot><tr class='fw-bold border-top'>"
            "<td colspan='2'>Assiette et impôt total</td>"
            "<td class='text-end'>%s</td>"
            "<td class='text-end'>%s</td>"
            "</tr></tfoot></table></div>"
            % (devise, "".join(lignes), montant(assiette),
               montant(self.company_id._bj_compute_its(assiette))))

    @api.depends('sens', 'montant', 'company_id', 'date_reference',
                 'prime_transport', 'autres_primes', 'avantages_nature')
    def _compute_resultats(self):
        for simu in self:
            temoin = simu._bulletin_temoin()
            if simu.sens == 'net_brut':
                base = simu._base_pour_net(simu.montant or 0.0, temoin)
            else:
                base = simu.montant or 0.0
            r = simu._decomposer(base, temoin)

            simu.res_base = r['base']
            simu.res_brut = r['brut']
            simu.res_transport_exonere = r['transport_exonere']
            simu.res_base_cotisable = r['cotisable']
            simu.res_cnss_sal = r['cnss_sal']
            simu.res_its_base = r['its_base']
            simu.res_its = r['its']
            simu.res_srtb = r['srtb']
            simu.res_avantages_deduits = r['avantages']
            simu.res_net = r['net']

            simu.res_cnss_pension = r['cnss_pension']
            simu.res_cnss_pf = r['cnss_pf']
            simu.res_cnss_atmp = r['cnss_atmp']
            simu.res_vps = r['vps']
            simu.res_charges_pat = (r['cnss_pension'] + r['cnss_pf']
                                    + r['cnss_atmp'] + r['vps'])
            simu.res_cout_employeur = r['brut'] + simu.res_charges_pat
            simu.res_its_detail = simu._detail_its(r['its_base'])

            retenues = r['cnss_sal'] + r['its'] + r['srtb']
            simu.res_taux_retenues = 100.0 * retenues / r['brut'] if r['brut'] else 0.0
            simu.res_ecart_net = (r['net'] - (simu.montant or 0.0)) \
                if simu.sens == 'net_brut' else 0.0
            simu.res_ecart_notable = (simu.sens == 'net_brut'
                                      and abs(simu.res_ecart_net) >= 1.0)

    # ------------------------------------------------------------------
    # Reprise d'un salarié : on lit sa fiche, on n'y touche pas.
    # ------------------------------------------------------------------
    @api.onchange('employee_id')
    def _onchange_employee_id(self):
        for simu in self:
            employee = simu.employee_id
            if not employee:
                continue
            simu.company_id = employee.company_id or simu.company_id
            simu.prime_transport = employee.prime_transport
            simu.autres_primes = (
                employee.prime_logement + employee.prime_rendement
                + employee.prime_anciennete + employee.prime_responsabilite
                + employee.prime_caisse + employee.prime_emulation
                + employee.prime_speciale + employee.primes_diverses)
            simu.avantages_nature = (
                employee.avantage_logement + employee.avantage_repas
                + employee.avantage_vehicule + employee.avantage_moto
                + employee.avantage_voiture)
            if simu.sens == 'brut_net':
                simu.montant = employee.wage

    @api.onchange('sens')
    def _onchange_sens(self):
        """Le montant saisi change de nature avec le sens : on le repropose.

        Basculer de « brut vers net » à « net vers brut » juste après un
        calcul, c'est vouloir repartir du net qu'on vient de lire. Le laisser
        à l'ancienne valeur obligerait à le recopier à la main.
        """
        for simu in self:
            if simu.sens == 'net_brut' and simu.res_net:
                simu.montant = float_round(simu.res_net, precision_rounding=1)
            elif simu.sens == 'brut_net' and simu.res_base:
                simu.montant = simu.res_base

    @api.constrains('montant')
    def _check_montant(self):
        for simu in self:
            if (simu.montant or 0.0) < 0:
                raise ValidationError(_("Un salaire négatif ne se simule pas."))
