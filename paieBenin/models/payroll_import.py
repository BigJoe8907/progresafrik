from odoo import models, fields, api, _
from odoo.exceptions import UserError
import base64
import io
import unicodedata
try:
    import pandas as pd
except ImportError:
    pd = None


class BeninPayrollImportWizard(models.TransientModel):
    _name = 'benin.payroll.import.wizard'
    _description = "Import des éléments variables de paie (Bénin)"

    payslip_run_id = fields.Many2one(
        'hr.payslip.run', string="Lot de Paie", required=True,
        help="Les montants seront appliqués aux bulletins en brouillon de ce lot.")
    import_type = fields.Selection([
        ('prime_spec', "Primes spéciales (Autres entrées)"),
        ('heures_sup', "Heures supplémentaires (montant)"),
    ], string="Type d'élément", default='prime_spec', required=True)
    import_file = fields.Binary(string="Fichier Excel", required=True)
    import_filename = fields.Char(string="Nom du fichier")

    @staticmethod
    def _normalize(value):
        """Compare des noms sans se laisser arrêter par la casse ou les accents."""
        text = unicodedata.normalize('NFKD', str(value or '').strip())
        text = ''.join(c for c in text if not unicodedata.combining(c))
        return ' '.join(text.lower().split())

    def _draft_slips(self):
        return self.payslip_run_id.slip_ids.filtered(lambda s: s.state == 'draft')

    def _find_slip(self, identifiant):
        """ Retrouve le bulletin brouillon correspondant à une ligne du fichier.

        L'appariement se faisait par sous-chaîne, dans les deux sens : « ADAM »
        rattachait la prime d'ADAMOU, et le premier bulletin trouvé l'emportait
        sans avertissement. Sur de l'argent, une correspondance approximative
        silencieuse est pire qu'une ligne rejetée.

        Trois passes, de la plus sûre à la moins sûre — et toute ambiguïté
        restante fait rejeter la ligne :
          1. le matricule, exact ;
          2. le nom complet, exact aux accents et à la casse près ;
          3. le nom contenu dans celui du salarié, à condition qu'un seul
             bulletin corresponde.
        """
        key = self._normalize(identifiant)
        if not key:
            return False
        slips = self._draft_slips()

        exact_matricule = slips.filtered(
            lambda s: self._normalize(s.employee_id.registration_number) == key)
        if len(exact_matricule) == 1:
            return exact_matricule

        exact_nom = slips.filtered(lambda s: self._normalize(s.employee_id.name) == key)
        if len(exact_nom) == 1:
            return exact_nom
        if len(exact_nom) > 1:
            return False

        partiel = slips.filtered(
            lambda s: key in self._normalize(s.employee_id.name))
        return partiel if len(partiel) == 1 else False

    def action_import(self):
        self.ensure_one()
        if not pd:
            raise UserError(_("Le module Python 'pandas' (et 'openpyxl') est requis pour l'import."))
        if not self.payslip_run_id.slip_ids:
            raise UserError(_("Le lot sélectionné ne contient aucun bulletin. Générez d'abord les bulletins."))
        if not self._draft_slips():
            raise UserError(_(
                "Aucun bulletin en brouillon dans ce lot : les éléments variables "
                "ne peuvent plus y être importés. Repassez les bulletins en "
                "brouillon avant l'import."))

        try:
            content = base64.b64decode(self.import_file)
            df = pd.read_excel(io.BytesIO(content))
        except Exception as e:
            raise UserError(_("Impossible de lire le fichier Excel : %s") % e)

        cols = {str(c).strip().lower(): c for c in df.columns}
        col_id = cols.get('identifiant') or cols.get('nom') or cols.get('nom & prenoms')
        col_montant = cols.get('montant')
        if not col_id or not col_montant:
            raise UserError(_(
                "Colonnes attendues : 'Identifiant' et 'Montant' (et 'Libelle' optionnel). "
                "Colonnes trouvées : %s") % ", ".join(str(c) for c in df.columns))
        col_label = cols.get('libelle') or cols.get('libellé')

        # Agrégation par employé
        data = {}
        unmatched = []
        for _idx, row in df.iterrows():
            raw_name = row.get(col_id)
            name = str(raw_name).strip() if raw_name is not None else ''
            if not name or name.lower() in ('nan', 'none', ''):
                continue
            montant = row.get(col_montant)
            try:
                montant = float(montant)
            except (TypeError, ValueError):
                continue
            if not montant:
                continue
            slip = self._find_slip(name)
            if not slip:
                unmatched.append(name)
                continue
            label = ''
            if col_label and row.get(col_label) is not None:
                label = str(row.get(col_label)).strip()
                if label.lower() in ('nan', 'none'):
                    label = ''
            agg = data.setdefault(slip.id, {'slip': slip, 'montant': 0.0, 'labels': []})
            agg['montant'] += montant
            if label:
                agg['labels'].append(label)

        if not data:
            raise UserError(_(
                "Aucun employé du fichier n'a pu être rattaché à un bulletin en "
                "brouillon du lot.\n"
                "Identifiants non reconnus ou ambigus : %s\n\n"
                "Utilisez de préférence le matricule dans la colonne "
                "« Identifiant » : c'est le seul repère unique.")
                % ", ".join(unmatched[:20]))

        input_type = self.env.ref('paieBenin.input_type_prime_spec', raise_if_not_found=False)
        count = 0
        for agg in data.values():
            slip = agg['slip']
            if self.import_type == 'prime_spec':
                if not input_type:
                    raise UserError(_("Type d'entrée 'Prime Spéciale' introuvable. Mettez le module à jour."))
                # Réimport idempotent : on remplace les lignes PRIME_SPEC existantes
                slip.input_line_ids.filtered(lambda i: i.code == 'PRIME_SPEC').unlink()
                self.env['hr.payslip.input'].create({
                    'payslip_id': slip.id,
                    'input_type_id': input_type.id,
                    'amount': agg['montant'],
                    'name': " / ".join(agg['labels']) or _("Prime Spéciale"),
                })
            else:
                slip.write({'montant_heures_sup': agg['montant']})
            count += 1

        message = _("%s bulletin(s) mis à jour.") % count
        if unmatched:
            message += _(" %s nom(s) non reconnu(s) : %s") % (
                len(unmatched), ", ".join(unmatched[:10]))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': _("Import terminé"),
                'message': message,
                'type': 'warning' if unmatched else 'success',
                'sticky': bool(unmatched),
            }
        }
