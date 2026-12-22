# -*- coding: utf-8 -*-
from odoo import api, fields, models

from . import moteur_ia


class FactureScanLecture(models.Model):
    """Une lecture d'un document par l'IA : resultat, jetons et cout estime.

    Alimente le tableau de bord du scan IA. Une ligne est ecrite a chaque
    lecture, reussie ou non (y compris un echec apres une reponse facturee de
    l'API) ; elle reste si le document est supprime, la lecture ayant ete
    facturee. Seule exception : une panne avant toute reponse de l'API sur le
    bouton d'un document seul, ou l'erreur est affichee et rien n'est garde.
    """
    _name = 'facture.scan.lecture'
    _description = "Lecture du scan IA"
    _order = 'date desc, id desc'
    _rec_name = 'document'

    date = fields.Datetime(string="Date", required=True, default=fields.Datetime.now, index=True)
    company_id = fields.Many2one(
        'res.company', string="Societe", required=True, index=True,
        default=lambda self: self.env.company)
    res_model = fields.Selection(
        selection=[
            ('account.move', "Facture fournisseur"),
            ('hr.expense', "Note de frais"),
        ],
        string="Type de document", required=True)
    res_id = fields.Many2oneReference(string="Document lu", model_field='res_model')
    document = fields.Char(string="Document")
    partner_id = fields.Many2one('res.partner', string="Fournisseur", index='btree_not_null')
    utilisateur_id = fields.Many2one(
        'res.users', string="Lance par", default=lambda self: self.env.user)
    etat = fields.Selection(
        selection=[
            ('done', "Controles OK"),
            ('warning', "A verifier"),
            ('error', "Echec"),
        ],
        string="Resultat", required=True)
    nb_points = fields.Integer(string="Points a verifier", aggregator='sum')
    type_facture = fields.Selection(selection=moteur_ia.TYPES_FACTURE, string="Type de depense")
    erreur = fields.Char(string="Erreur")
    modele_ia = fields.Char(string="Modele IA")
    jetons_entree = fields.Integer(string="Jetons en entree", aggregator='sum')
    jetons_sortie = fields.Integer(string="Jetons en sortie", aggregator='sum')
    jetons_cache_lu = fields.Integer(string="Jetons lus en cache", aggregator='sum')
    jetons_cache_ecrit = fields.Integer(string="Jetons ecrits en cache", aggregator='sum')
    cout = fields.Float(
        string="Cout estime (USD)", digits=(16, 4), aggregator='sum',
        help="Estimation d'apres le tarif public du modele au moment de la "
             "lecture. La facture d'Anthropic fait foi.")

    @api.model
    def _valeurs_lecture(self, document, etat, jetons=None, nb_points=0, erreur=False):
        """Valeurs de la ligne journalisant une lecture de `document`."""
        jetons = jetons or {}
        # Lecture en tache de fond (planificateur, compte systeme) : elle est
        # attribuee a celui qui a cree le document.
        utilisateur = document.create_uid if self.env.user._is_superuser() else self.env.user
        return {
            'company_id': document.company_id.id,
            'utilisateur_id': utilisateur.id,
            'res_model': document._name,
            'res_id': document.id,
            'document': document.display_name,
            'partner_id': document._scan_ia_partenaire().id,
            'etat': etat,
            'nb_points': nb_points,
            'type_facture': document.scan_ia_type_facture or False,
            'erreur': (erreur or '')[:500] or False,
            'modele_ia': jetons.get('modele') or False,
            'jetons_entree': jetons.get('entree') or 0,
            'jetons_sortie': jetons.get('sortie') or 0,
            'jetons_cache_lu': jetons.get('cache_lu') or 0,
            'jetons_cache_ecrit': jetons.get('cache_ecrit') or 0,
            'cout': moteur_ia.cout_estime(jetons),
        }

    def action_ouvrir_document(self):
        self.ensure_one()
        document = self.env[self.res_model].browse(self.res_id).exists()
        if not document:
            return {
                'type': 'ir.actions.client',
                'tag': 'display_notification',
                'params': {
                    'type': 'warning',
                    'message': self.env._("Le document lu a ete supprime."),
                },
            }
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.res_model,
            'res_id': document.id,
            'views': [(False, 'form')],
        }
