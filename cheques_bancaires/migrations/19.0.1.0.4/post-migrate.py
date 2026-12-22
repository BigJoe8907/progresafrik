# -*- coding: utf-8 -*-
def migrate(cr, version):
    """Nouvel etat du carnet : la colonne est creee a « brouillon » pour tous.
    Les carnets qui ont deja des cheques sont generes : leur plage est figee."""
    cr.execute("""
        UPDATE cheque_carnet c SET state = 'genere'
         WHERE EXISTS (SELECT 1 FROM cheque_bancaire b WHERE b.carnet_id = c.id)
    """)
