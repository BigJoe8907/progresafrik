# -*- coding: utf-8 -*-
from odoo import api, models

from odoo.addons.edi_fichier.models.edi_constants import (
    CNSS_CONTRACT_NATURES, CNSS_DEFAULT_CONTRACT_NATURE,
)

# Codes de règles salariales par défaut (structure « PaieBénin »).
# Surchargeables par paramètre système :
#   edi_fichier_hr_payroll.codes_gross    (ex. "GROSS")
#   edi_fichier_hr_payroll.codes_benefits (ex. "ADVANTAGES")
#   edi_fichier_hr_payroll.codes_its      (ex. "ITS")
DEFAULT_RULE_CODES = {
    'gross': ('GROSS',),
    'benefits': ('ADVANTAGES',),
    'its': ('ITS',),
    # Colonne R, « Autres primes et indemnités ». Le classeur additionne
    # lui-même M+N+P+Q+R+S : ventiler ne déplace aucun total, cela nomme
    # les sommes. L'indemnité de licenciement (Q) et celle de départ à la
    # retraite (P) ont leurs colonnes propres, mais les y porter suppose de
    # connaître le motif de la rupture ; elles restent ici en attendant.
    'bonuses': ('PRIME_13M', 'IND_CONGES_RUPT', 'IND_PREAVIS',
                'PRIME_DEPART', 'IND_CARRIERE'),
}

# Codes de type de contrat Odoo assimilés à la nature CNSS
# « Stagiaire / Apprentis / Élèves ... ».
INTERN_CONTRACT_CODES = ('stage', 'intern', 'apprenticeship', 'student')
INTERN_NATURE = CNSS_CONTRACT_NATURES[3][0]

# États des fiches de paie prises en compte.
PAYSLIP_DONE_STATES = ('validated', 'paid')


def split_employee_name(name):
    """Sépare le patronyme des prénoms, la casse faisant foi.

    L'annexe DGI-CNSS veut deux colonnes distinctes. L'usage béninois écrit
    le patronyme en capitales, mais sa place varie d'une fiche à l'autre :
    « HOUNTON Mahougnon André » comme « Mahougnon André HOUNTON ». Nous ne
    lisions que la première forme, et les fiches de la seconde partaient à
    la DGI sous leur prénom en guise de patronyme.

    Le groupe de mots entièrement en capitales est donc le patronyme, où
    qu'il se trouve. Sans capitales, ou tout en capitales, la casse ne nous
    apprend rien : le premier mot fait office de nom, comme avant.
    """
    parts = (name or '').split()
    if not parts:
        return '', ''
    majuscules = [i for i, mot in enumerate(parts)
                  if mot.isupper() and any(c.isalpha() for c in mot)]
    # Rien en capitales, ou tout : la casse ne distingue plus rien.
    if not majuscules or len(majuscules) == len(parts):
        return parts[0], ' '.join(parts[1:])
    debut, fin = majuscules[0], majuscules[-1]
    # Un groupe dispersé (« HOUNTON André KOFFI ») ne se lit pas : mieux
    # vaut le comportement antérieur qu'un patronyme recousu de morceaux.
    if majuscules != list(range(debut, fin + 1)):
        return parts[0], ' '.join(parts[1:])
    nom = ' '.join(parts[debut:fin + 1])
    prenoms = ' '.join(parts[:debut] + parts[fin + 1:])
    return nom, prenoms


class EdiDeclaration(models.Model):
    _inherit = 'edi.declaration'

    # ------------------------------------------------------------------
    # Paramétrage
    # ------------------------------------------------------------------
    @api.model
    def _get_dgicnss_rule_codes(self):
        """Codes de règles salariales utilisés pour chaque rubrique."""
        icp = self.env['ir.config_parameter'].sudo()
        codes = {}
        for key, default in DEFAULT_RULE_CODES.items():
            raw = icp.get_param('edi_fichier_hr_payroll.codes_%s' % key)
            codes[key] = tuple(
                c.strip().upper() for c in raw.split(',') if c.strip()
            ) if raw else default
        return codes

    @api.model
    def _dgicnss_company_defaults(self, company):
        """N° employeur CNSS et taux de risques professionnels de la
        société (champs du module PaieBénin s'ils existent)."""
        employer_number = ''
        risk_rate = 0.0
        if 'bj_cnss_employer_number' in company._fields:
            employer_number = (company.bj_cnss_employer_number or '').strip()
        if 'bj_cnss_atmp_rate' in company._fields:
            # Le champ de PaieBénin est un POURCENTAGE — libellé
            # « (%) », aide « de 1 à 4 % », défaut 1,0 — et la colonne H de
            # l'annexe attend un coefficient : elle multiplie le total des
            # rémunérations (T17*H17) pour donner la cotisation « risques
            # professionnels ». Deviner l'unité que l'on tient échouait pile
            # sur la valeur la plus répandue : 1 %, qui n'est pas « > 1.0 »,
            # passait tel quel et déclarait un taux de 100 %. Le contrôle du
            # classeur le rejetait, et la génération du fichier devenait
            # impossible pour toute société à 1 % — en pratique, pour
            # toutes. La source étant un pourcentage par contrat, on divise
            # toujours par cent.
            risk_rate = round((company.bj_cnss_atmp_rate or 0.0) / 100.0, 4)
        return employer_number, risk_rate

    # ------------------------------------------------------------------
    # Collecte
    # ------------------------------------------------------------------
    @api.model
    def _payslip_amount(self, slip, codes):
        return sum(slip.line_ids.filtered(
            lambda l: (l.code or '').upper() in codes).mapped('total'))

    @api.model
    def _dgicnss_employee_ifu(self, employee):
        """IFU du salarié, d'où qu'il vienne.

        Deux modules portent ce même identifiant légal : « IFU (DGI) »,
        ajouté ici, et « N° IFU » de PaieBénin, que la paie renseigne et
        imprime sur le bulletin — l'aide de ce dernier dit même qu'il est
        exigé par la déclaration DGI-CNSS. L'annexe ne lisait que le
        premier : elle déclarait une colonne vide alors que l'IFU était
        saisi à côté, à l'endroit naturel.

        Le champ propre à ce module reste prioritaire, car le renseigner est
        une correction explicite. Les deux étant restreints par groupe, on
        lit en sudo : la déclaration s'établit par un comptable, qui n'est
        pas forcément gestionnaire RH.
        """
        if not employee:
            return ''
        employee = employee.sudo()
        for champ in ('edi_ifu', 'bj_ifu'):
            if champ in employee._fields:
                valeur = (employee[champ] or '').strip()
                if valeur:
                    return valeur
        return ''

    def _dgicnss_contract_nature(self, employee, version):
        nature = employee.edi_cnss_contract_nature
        if nature:
            return nature
        code = (version.contract_type_id.code or '').lower() if version else ''
        if code in INTERN_CONTRACT_CODES:
            return INTERN_NATURE
        return CNSS_DEFAULT_CONTRACT_NATURE

    def _collect_dgicnss_lines(self):
        """Une ligne par salarié ayant au moins une fiche de paie validée
        chevauchant la période.

        - Rémunération (col. M) = brut (GROSS), hors avantages en
          nature et hors primes et indemnités, qui ont leurs colonnes ;
        - Autres primes et indemnités (col. R) = treizième mois et
          indemnités de rupture ;
        - Avantages en nature (col. S) = ADVANTAGES ;
        - ITS (col. U) = valeur absolue de la règle ITS ;
        - Jours assimilés (col. L) = nombre de jours de la période
          couverts par les fiches de paie.
        """
        vals_list = super()._collect_dgicnss_lines()
        self.ensure_one()
        if not self.date_from or not self.date_to:
            return vals_list

        codes = self._get_dgicnss_rule_codes()
        employer_number, risk_rate = self._dgicnss_company_defaults(
            self.company_id)
        slips = self.env['hr.payslip'].search([
            ('company_id', '=', self.company_id.id),
            ('state', 'in', PAYSLIP_DONE_STATES),
            ('date_from', '<=', self.date_to),
            ('date_to', '>=', self.date_from),
        ], order='employee_id, date_from, id')

        per_employee = {}
        for slip in slips:
            emp = slip.employee_id
            data = per_employee.setdefault(emp.id, {
                'employee': emp, 'slip': slip, 'version': slip.version_id,
                'gross': 0.0, 'benefits': 0.0, 'bonuses': 0.0,
                'its': 0.0, 'days': 0,
            })
            data['gross'] += self._payslip_amount(slip, codes['gross'])
            data['benefits'] += self._payslip_amount(slip, codes['benefits'])
            data['bonuses'] += self._payslip_amount(slip, codes['bonuses'])
            data['its'] += abs(self._payslip_amount(slip, codes['its']))
            start = max(slip.date_from, self.date_from)
            end = min(slip.date_to, self.date_to)
            data['days'] = max(data['days'], (end - start).days + 1)

        for data in per_employee.values():
            emp = data['employee']
            version = data['version']
            last_name, first_name = split_employee_name(emp.name)
            hire_date = (version.contract_date_start if version else False) \
                or getattr(emp, 'first_contract_date', False)
            leave_date = version.contract_date_end if version else False
            if leave_date and leave_date > self.date_to:
                leave_date = False
            gross = data['gross']
            benefits = data['benefits']
            bonuses = data['bonuses']
            # Ce qui a sa propre colonne sort de M : le classeur en refait
            # le total (T = M+N+P+Q+R+S), donc rien ne se perd ni ne double.
            detaille = benefits + bonuses
            if detaille > 0 and gross >= detaille:
                remuneration = gross - detaille
            else:
                # Une ventilation qui ne tient pas dans le brut signale un
                # paramétrage de codes erroné. On préfère alors un total
                # juste à un détail faux : tout reste dans M, la colonne
                # obligatoire, et les colonnes de détail restent vides.
                remuneration, benefits, bonuses = gross, 0.0, 0.0
            vals_list.append({
                'employee_id': emp.id,
                'payslip_id': data['slip'].id,
                'employer_number': employer_number,
                'ssn': emp.ssnid or '',
                'ifu': self._dgicnss_employee_ifu(emp),
                'partner_name': last_name,
                'first_name': first_name,
                'contract_nature': self._dgicnss_contract_nature(emp, version),
                'risk_rate': risk_rate,
                'hire_date': hire_date,
                'leave_date': leave_date,
                'days_assimilated': data['days'],
                'base_amount': round(remuneration),
                'other_bonuses': round(bonuses),
                'benefits_in_kind': round(benefits),
                'tax_amount': round(data['its']),
                'health_insurance': 0.0,
            })
        return vals_list
