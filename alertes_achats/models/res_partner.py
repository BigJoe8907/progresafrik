# -*- coding: utf-8 -*-
from odoo import _, models

VALIDATOR_GROUP = 'supplier_validation.group_supplier_validator_director'

# Modifications qui engagent l'identite du fournisseur : elles ne doivent
# pas passer inapercues sur une fiche deja validee.
SENSITIVE_FIELDS = {
    'name': "Nom / raison sociale",
    'vat': "IFU",
    'rccm': "RCCM",
    'supplier_category': "Categorie fournisseur",
    'property_supplier_payment_term_id': "Conditions de paiement",
}


class ResPartner(models.Model):
    _inherit = 'res.partner'

    def write(self, vals):
        watched = {k: v for k, v in vals.items() if k in SENSITIVE_FIELDS}
        targets = self.env['res.partner']
        if watched and not self.env.user.has_group(VALIDATOR_GROUP):
            targets = self.filtered(
                lambda p: p.supplier_rank > 0
                and p.supplier_validation_state == 'validated')
        previous = {
            p.id: {f: p[f] for f in watched} for p in targets
        }
        res = super().write(vals)
        for partner in targets:
            changes = []
            for field, label in SENSITIVE_FIELDS.items():
                if field not in watched:
                    continue
                before, after = previous[partner.id][field], partner[field]
                if before == after:
                    continue
                changes.append("- %s : %s -> %s" % (
                    label, self._alert_format(before),
                    self._alert_format(after)))
            if not changes:
                continue
            self.env['purchase.alert'].sudo().create({
                'alert_type': 'supplier_unauthorized_change',
                'severity': 'critical',
                'description': _(
                    "Modification d'un fournisseur valide par une personne "
                    "non habilitee.\n"
                    "Fournisseur : %(p)s\nPar : %(u)s\n\n%(c)s",
                    p=partner.display_name, u=self.env.user.name,
                    c="\n".join(changes)),
                'partner_id': partner.id,
                'company_id': (partner.company_id.id if partner.company_id
                               else self.env.company.id),
            })
        return res

    def _alert_format(self, value):
        if not value:
            return "(vide)"
        if hasattr(value, 'display_name'):
            return value.display_name
        return str(value)
