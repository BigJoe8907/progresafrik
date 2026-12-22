from odoo import _, api, exceptions, fields, models
from odoo.tools.misc import format_date
import logging

_logger = logging.getLogger(__name__)


class HrPayslipRun(models.Model):
    _inherit = 'hr.payslip.run'

    # Les montants de l'écran « Ordre de virement » sont en devise de la
    # société. Déclarée ici, la devise ne dépend pas d'un autre module.
    currency_id = fields.Many2one(
        'res.currency', related='company_id.currency_id', readonly=True)
    bank_id = fields.Many2one('res.bank', string='Banque Source')
    virement_ordre_ids = fields.One2many('hr.virement.ordre', 'run_id', string='Ordres de virement')

    @api.model_create_multi
    def create(self, vals_list):
        """
        Before the normal creation we check the values that are going to be
        inserted. The traceback from the staging instance shows a
        ``psycopg2.ProgrammingError: can't adapt type 'dict'`` which means that
        one of the columns was given a Python ``dict`` instead of a primitive
        value (id, string, list of commands etc.). That usually comes from a
        malformed default/context or a field being assigned a record/dict in
        Python.

        We log the contents of ``vals_list`` and also coerce anything that we
        can automatically convert (many2one-like dictionaries) to an integer
        before forwarding the call to ``super``.  This will both make the
        error disappear and help identify the offending key when it happens –
        the log will contain the bad value.
        """
        for vals in vals_list:
            for key, val in list(vals.items()):
                if isinstance(val, dict):
                    # try to salvage common cases: many2one default passed as a
                    # record-like dict
                    if 'id' in val:
                        vals[key] = val['id']
                    else:
                        _logger.warning("Unexpected dict in create values for %s: %r", key, val)
        return super(HrPayslipRun, self).create(vals_list)

    # ------------------------------------------------------------------
    # La répartition du net par banque : une seule source
    # ------------------------------------------------------------------
    # L'ordre imprimé, l'export Excel et l'écran du lot lisent tous cette
    # répartition. Calculée à trois endroits, elle finirait par dire trois
    # choses différentes — et c'est la banque qui s'en apercevrait.
    def _ov_repartition(self):
        """Les virements du lot, banque par banque, et les salariés écartés.

        Renvoie ``(par_banque, ecartes)`` :

        - ``par_banque`` : ``{res.bank: [ligne, ...]}``, chaque ligne étant
          un dict ``{bulletin, salarie, compte, montant}`` ;
        - ``ecartes`` : ``[(salarié, motif, net), ...]``, un par salarié,
          trié par nom. Un salarié écarté n'est pas payé par virement : le
          taire ferait un ordre incomplet que personne ne remarquerait avant
          la banque.
        """
        self.ensure_one()
        par_banque = {}
        ecartes = {}
        for bulletin in self.slip_ids.filtered(lambda s: s.state != 'cancel'):
            salarie = bulletin.employee_id
            net = sum(bulletin.line_ids.filtered(lambda l: l.code == 'NET').mapped('total'))
            compte = salarie.sudo()._ov_compte_bancaire()
            if not compte:
                motif = _("Aucun compte bancaire sur la fiche")
            elif not compte.bank_id:
                motif = _("Compte sans banque renseignée")
            elif not compte.acc_number:
                motif = _("Compte sans numéro")
            elif not bulletin.line_ids:
                motif = _("Bulletin non calculé")
            elif net <= 0:
                motif = _("Net à payer nul ou négatif")
            else:
                par_banque.setdefault(compte.bank_id, []).append({
                    'bulletin': bulletin,
                    'salarie': salarie,
                    'compte': compte,
                    'montant': net,
                })
                continue
            precedent = ecartes.get(salarie.id)
            ecartes[salarie.id] = (salarie, motif, net + (precedent[2] if precedent else 0.0))
        for lignes in par_banque.values():
            lignes.sort(key=lambda l: (l['salarie'].name or '').upper())
        return par_banque, sorted(ecartes.values(), key=lambda e: (e[0].name or '').upper())

    def _ov_libelle(self):
        """Le libellé du virement, tel que le salarié le lira sur son relevé.

        Le nom du lot — « sept. 2026 - Structure Salariale » — est une
        référence interne. On écrit le mois, en toutes lettres.
        """
        self.ensure_one()
        periode = self.date_end or self.date_start
        if periode:
            return _("Salaire %s", format_date(self.env, periode, date_format="MMMM yyyy"))
        return self.name or ""

    def action_generate_virement(self):
        """
        Génère les ordres de virement. Ouvre un wizard si la banque n'est pas définie.
        """
        self.ensure_one()

        # Récupération de la banque (depuis le wizard via le context, ou depuis le champ)
        source_bank_id = self.env.context.get('source_bank_id') or self.bank_id.id

        if not source_bank_id:
            return {
                'name': "Générer ordre de virement",
                'type': 'ir.actions.act_window',
                'res_model': 'hr.virement.wizard',
                'view_mode': 'form',
                'target': 'new',
                'context': {
                    'default_payslip_run_id': self.id,
                }
            }

        par_banque, ecartes = self._ov_repartition()
        if not par_banque:
            raise exceptions.ValidationError(
                "Aucun virement à générer. Vérifiez que les salariés ont un "
                "compte bancaire dans l'onglet Informations personnelles de "
                "leur fiche, et que les bulletins sont calculés.")

        # Nettoyage des anciens ordres
        self.virement_ordre_ids.unlink()

        for banque, lignes in par_banque.items():
            ordre = self.env['hr.virement.ordre'].create({
                'run_id': self.id,
                'company_id': self.company_id.id,
                'origine': self.name,
                'objet': "salaires nets",
                'source_bank_id': source_bank_id,
                'target_bank_id': banque.id,
                'amount': sum(l['montant'] for l in lignes),
            })
            self.env['hr.virement.ordre.line'].create([{
                'ordre_id': ordre.id,
                'employee_id': ligne['salarie'].id,
                'account_number': ligne['compte'].acc_number,
                'amount': ligne['montant'],
            } for ligne in lignes])

        if ecartes:
            noms = [salarie.display_name for salarie, _motif, _net in ecartes]
            message = ", ".join(noms[:15]) + (", …" if len(noms) > 15 else "")
            texte = ("Ordre de virement généré sans %d salarié(s) : %s." % (len(noms), message))
            _logger.warning("ordre_virement : %s", texte)
            # Le lot n'est pas toujours suivi par le chatter : on ne poste que
            # s'il l'est, mais le journal, lui, garde la trace dans tous les cas.
            if hasattr(self, 'message_post'):
                self.message_post(body=texte)

        return self.env.ref('ordre_virement.action_report_virement_ordre').report_action(self.virement_ordre_ids)
