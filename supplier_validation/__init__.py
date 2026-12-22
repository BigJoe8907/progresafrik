# -*- coding: utf-8 -*-
from odoo import fields
from . import models
from . import wizards


def post_init_hook(env):
    """Reprise de l'existant a l'installation : les fournisseurs deja en
    place sont consideres comme acquis, sinon le circuit se bloque des la
    mise en service. Le controle ne porte que sur ce qui est cree ou
    modifie ensuite."""
    partners = env['res.partner'].search([('supplier_rank', '>', 0)])
    if partners:
        partners.write({
            'supplier_validation_state': 'validated',
            'supplier_validation_date': fields.Datetime.now(),
            'supplier_validated_by_id': env.uid,
        })
