# -*- coding: utf-8 -*-
"""Ranger un menu à côté des lots de paie, sans deviner son identifiant.

Deux menus doivent se trouver juste sous « Lots de paie » : les avances sur
salaire et les primes de résultat. Il faudrait pour cela écrire le parent en
dur dans le XML — et c'est précisément ce qu'on ne peut pas faire : le nom
technique du menu qui contient les lots change d'une version d'Odoo à
l'autre, et un `parent` qui manque sa cible n'abîme pas l'écran, il empêche
le module de s'installer.

On le retrouve donc en base, par ce qu'il FAIT : c'est le menu standard qui
ouvre les lots de paie. Quel que soit son nom, c'est le bon.

Les menus ainsi rangés sont déclarés `noupdate` dans leur module : sans
cela, la prochaine mise à jour les remettrait là où le XML les pose.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

# Nos propres modules. Plusieurs de nos écrans ouvrent aussi les lots de
# paie — le tableau de bord Bénin, par exemple. Se ranger sous l'un d'eux
# n'aurait aucun sens : on cherche celui d'Odoo.
_MODULES_MAISON = ('paieBenin', 'prime_resultat', 'ohrms_salary_advance',
                   'ordre_virement', 'salary_grid', 'hr_dossier_employe')


class IrUiMenu(models.Model):
    _inherit = 'ir.ui.menu'

    @api.model
    def _bj_menu_des_lots(self):
        """Le menu standard qui ouvre les lots de paie, ou rien."""
        Menu = self.env['ir.ui.menu'].sudo().with_context(
            **{'ir.ui.menu.full_list': True})
        candidats = Menu.browse()
        for menu in Menu.search([('action', '!=', False)]):
            try:
                action = menu.action
            except Exception:                      # noqa: BLE001
                continue                           # action supprimée
            if (action and action._name == 'ir.actions.act_window'
                    and action.res_model == 'hr.payslip.run'):
                candidats |= menu
        if not candidats:
            return Menu.browse()

        origines = {
            donnee.res_id: donnee.module
            for donnee in self.env['ir.model.data'].sudo().search([
                ('model', '=', 'ir.ui.menu'),
                ('res_id', 'in', candidats.ids)])
        }
        standard = candidats.filtered(
            lambda m: origines.get(m.id)
            and origines[m.id] not in _MODULES_MAISON)
        return (standard or candidats).sorted('id')[:1]

    @api.model
    def _bj_ranger_avec_les_lots(self, xmlid, apres=1):
        """Place le menu `xmlid` sous le même parent que les lots de paie.

        `apres` décale la séquence : 1 pour la première entrée sous les
        lots, 2 pour la suivante.

        Renvoie False sans rien casser si la cible n'est pas trouvée — le
        menu reste alors là où son module l'a posé, visible et utilisable.
        """
        menu = self.env.ref(xmlid, raise_if_not_found=False)
        if not menu:
            _logger.info("paieBenin : menu %s introuvable, rien à ranger.",
                         xmlid)
            return False

        lots = self._bj_menu_des_lots()
        if not lots or not lots.parent_id:
            _logger.warning(
                "paieBenin : le menu des lots de paie n'a pas été retrouvé. "
                "« %s » reste à sa place. Rien n'est cassé : le menu est "
                "simplement ailleurs que demandé.", menu.name)
            return False

        menu.sudo().write({
            'parent_id': lots.parent_id.id,
            'sequence': (lots.sequence or 10) + apres,
        })
        _logger.info(
            "paieBenin : « %s » rangé sous « %s », juste après « %s ».",
            menu.name, lots.parent_id.name, lots.name)
        return True
