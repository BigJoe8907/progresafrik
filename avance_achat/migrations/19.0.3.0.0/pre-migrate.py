# -*- coding: utf-8 -*-
def migrate(cr, version):
    """Le circuit des avances en especes disparait : l'etat « Fonds remis »
    n'existe plus. Les demandes qui y etaient sont ramenees a
    « A receptionner », le seul etat equivalent du nouveau circuit."""
    cr.execute("UPDATE avance_achat SET state = 'approved' "
               "WHERE state = 'paid'")
