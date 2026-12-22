# -*- coding: utf-8 -*-
def migrate(cr, version):
    """Pre-cree les colonnes 'serie' (carnet + cheque) pour eviter UndefinedColumn."""
    cr.execute("ALTER TABLE cheque_carnet ADD COLUMN IF NOT EXISTS serie varchar")
    cr.execute("ALTER TABLE cheque_bancaire ADD COLUMN IF NOT EXISTS serie varchar")
