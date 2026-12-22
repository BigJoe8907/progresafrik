from itertools import groupby

from odoo import api, fields, models


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    inventory_counting_date = fields.Date(
        string="Date de comptage",
        help="Date à laquelle la quantité a réellement été comptée. "
             "Si elle est renseignée (notamment via l'import d'un inventaire "
             "physique), les mouvements de stock générés à l'application de "
             "l'inventaire seront datés à cette date — ce qui pilote aussi la "
             "date de valorisation comptable — au lieu de la date du jour.")

    @api.model
    def _get_inventory_fields_write(self):
        # Autorise la création/écriture de ce champ en mode inventaire
        # (sinon l'import en mode inventaire lève une UserError).
        return super()._get_inventory_fields_write() + ['inventory_counting_date']

    @api.model
    def _set_counting_date_from_import(self, vals):
        """Reprend automatiquement la date « Planifié » (`inventory_date`) du
        fichier d'import comme date de comptage.

        Odoo écrase ensuite `inventory_date` avec la date du jour ; on capture
        donc la valeur ici, uniquement en contexte d'import (`import_file`),
        pour ne pas perturber la planification manuelle des comptages. Une
        colonne « Date de comptage » explicite dans le fichier reste
        prioritaire.
        """
        if (self.env.context.get('import_file')
                and vals.get('inventory_date')
                and not vals.get('inventory_counting_date')):
            vals['inventory_counting_date'] = vals['inventory_date']
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        if self._is_inventory_mode():
            for vals in vals_list:
                self._set_counting_date_from_import(vals)
        return super().create(vals_list)

    def write(self, vals):
        if self._is_inventory_mode():
            self._set_counting_date_from_import(vals)
        return super().write(vals)

    def _apply_inventory(self, date=None):
        """Date les mouvements d'inventaire selon la `inventory_counting_date`
        de chaque quant lorsqu'elle est renseignée.

        Les quants sans date de comptage conservent le comportement standard
        (date passée par le wizard « Appliquer à tout », sinon date du jour).
        Les quants avec une date de comptage sont appliqués groupés par date,
        chaque groupe étant daté à sa propre date — celle-ci ayant priorité sur
        la date du wizard.
        """
        quants_dated = self.filtered('inventory_counting_date')
        quants_default = self - quants_dated

        if quants_default:
            super(StockQuant, quants_default)._apply_inventory(date)

        if quants_dated:
            sorted_quants = quants_dated.sorted(key=lambda q: q.inventory_counting_date)
            for count_date, group in groupby(sorted_quants, key=lambda q: q.inventory_counting_date):
                group_quants = self.browse([q.id for q in group])
                move_date = fields.Datetime.to_datetime(count_date)
                super(StockQuant, group_quants)._apply_inventory(move_date)
                # On purge la date de comptage une fois l'inventaire appliqué
                # pour ne pas affecter un futur ajustement sur le même quant.
                group_quants.with_context(inventory_mode=True).inventory_counting_date = False
