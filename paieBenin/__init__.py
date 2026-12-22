from . import models

def post_init_hook(env):
    """ Nettoyage des doublons de règles, génération des congés natifs et
        initialisation du barème ITS à l'installation. """
    env['hr.payslip']._generate_benin_data_from_xml()
    companies = env['res.company'].sudo().search([])
    companies._bj_ensure_its_brackets()
    companies._bj_ensure_avantage_forfaits()
