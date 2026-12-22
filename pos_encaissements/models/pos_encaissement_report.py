# -*- coding: utf-8 -*-
"""Encaissements reels du point de vente : ventes ET acomptes.

Lire `pos.payment` ne suffit pas, parce que le POS n'y enregistre pas la
tresorerie mais les reglements de commandes. Deux ecarts en decoulent :

* un ACOMPTE ENCAISSE ne cree aucun `pos.payment` — c'est ce qui evite le recu
  normalise DGI. L'argent est pourtant bien dans le tiroir (mouvement de caisse
  pour les especes, cf. `pos.acompte._register_cash_in`) et il est attendu au
  decompte de cloture. Il manquait donc a l'etat ;
* une IMPUTATION d'acompte sur la vente au retrait cree bien un `pos.payment`,
  mais elle ne fait entrer aucun argent : elle solde le compte d'avances
  clients (419100) contre le compte client. La compter reviendrait a compter
  l'acompte deux fois, une fois au versement et une fois au retrait.

Cette vue retablit l'egalite avec la caisse : reglements de vente hors
imputation, plus acomptes encaisses, moins acomptes rembourses.
"""
import logging

from odoo import fields, models, tools

_logger = logging.getLogger(__name__)

# Trois lignes de la vue peuvent naitre du meme enregistrement source. Les
# identifiants sont donc espaces d'un facteur 10, un suffixe par nature.
SOURCE_SUFFIX = {'sale': 0, 'acompte': 1, 'acompte_refund': 2}


class PosEncaissementReport(models.Model):
    _name = 'pos.encaissement.report'
    _description = "Encaissements du point de vente"
    _auto = False
    _order = 'date desc'
    _rec_name = 'date'

    date = fields.Datetime(string="Date", readonly=True)
    source = fields.Selection([
        ('sale', "Reglement de vente"),
        ('acompte', "Acompte encaisse"),
        ('acompte_refund', "Remboursement d'acompte"),
    ], string="Nature", readonly=True)
    company_id = fields.Many2one('res.company', string="Societe", readonly=True)
    # La devise est portee par la vue et non deduite de la societe : un champ
    # Monetary doit pouvoir resoudre sa devise ligne par ligne, y compris dans
    # les agregats de la vue croisee.
    currency_id = fields.Many2one('res.currency', string="Devise", readonly=True)
    config_id = fields.Many2one('pos.config', string="Caisse", readonly=True)
    session_id = fields.Many2one('pos.session', string="Session", readonly=True)
    payment_method_id = fields.Many2one('pos.payment.method',
                                        string="Mode de paiement", readonly=True)
    journal_id = fields.Many2one('account.journal', string="Journal",
                                 readonly=True,
                                 help="Journal comptable alimente par ce "
                                      "encaissement. C'est le lien avec le "
                                      "releve bancaire ou le brouillard de "
                                      "caisse.")
    is_cash_count = fields.Boolean(string="Especes", readonly=True)
    partner_id = fields.Many2one('res.partner', string="Client", readonly=True)
    user_id = fields.Many2one('res.users', string="Caissier", readonly=True)
    pos_order_id = fields.Many2one('pos.order', string="Commande", readonly=True)
    acompte_id = fields.Many2one('pos.acompte', string="Acompte", readonly=True)
    amount = fields.Monetary(string="Montant", readonly=True)

    def _refund_date_sql(self):
        """Date du remboursement, avec repli si la colonne n'existe pas encore.

        `pos_acompte.refund_date` n'apparait en base qu'a la mise a jour de
        `pos_acompte`. Mettre a jour `pos_encaissements` seul ferait alors
        echouer la creation de la vue, et avec elle toute la mise a jour de la
        base. Le repli sur la date de modification donne le meme jour dans la
        quasi-totalite des cas ; la mise a jour de `pos_acompte` retablit la
        date exacte.
        """
        self.env.cr.execute("""
            SELECT 1 FROM information_schema.columns
             WHERE table_name = 'pos_acompte' AND column_name = 'refund_date'
        """)
        if self.env.cr.fetchone():
            return "COALESCE(pa.refund_date, pa.write_date)"
        _logger.warning(
            "pos_encaissements : colonne pos_acompte.refund_date absente, les "
            "remboursements d'acompte sont dates a leur derniere modification. "
            "Mettez a jour le module pos_acompte, puis pos_encaissements.")
        return "pa.write_date"

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
CREATE VIEW %s AS (

    -- Reglements de vente, hors imputations d'acompte : celles-ci soldent le
    -- compte d'avances clients, aucun argent n'entre en caisse.
    SELECT (pp.id * 10 + %s)               AS id,
           'sale'::varchar                 AS source,
           pp.payment_date                 AS date,
           pp.company_id                   AS company_id,
           rc.currency_id                  AS currency_id,
           pp.session_id                   AS session_id,
           pp.config_id                    AS config_id,
           pp.payment_method_id            AS payment_method_id,
           pp.journal_id                   AS journal_id,
           COALESCE(pp.is_cash_count, FALSE) AS is_cash_count,
           po.partner_id                   AS partner_id,
           po.user_id                      AS user_id,
           pp.pos_order_id                 AS pos_order_id,
           NULL::integer                   AS acompte_id,
           pp.amount                       AS amount
      FROM pos_payment pp
      JOIN pos_payment_method ppm ON ppm.id = pp.payment_method_id
      LEFT JOIN pos_order po ON po.id = pp.pos_order_id
      LEFT JOIN res_company rc ON rc.id = pp.company_id
     WHERE COALESCE(ppm.is_acompte, FALSE) = FALSE

    UNION ALL

    -- Acomptes encaisses. Le journal suit la regle de
    -- `pos.acompte._acompte_journal` : celui de la caisse pour les especes,
    -- celui du mode de paiement sinon.
    SELECT (pa.id * 10 + %s)               AS id,
           'acompte'::varchar              AS source,
           pa.date                         AS date,
           pa.company_id                   AS company_id,
           rc.currency_id                  AS currency_id,
           pa.session_id                   AS session_id,
           pa.config_id                    AS config_id,
           pa.payment_method_id            AS payment_method_id,
           COALESCE(CASE WHEN ppm.is_cash_count THEN ps.cash_journal_id END,
                    ppm.journal_id)        AS journal_id,
           COALESCE(ppm.is_cash_count, FALSE) AS is_cash_count,
           pa.partner_id                   AS partner_id,
           pa.user_id                      AS user_id,
           NULL::integer                   AS pos_order_id,
           pa.id                           AS acompte_id,
           pa.amount                       AS amount
      FROM pos_acompte pa
      JOIN pos_payment_method ppm ON ppm.id = pa.payment_method_id
      LEFT JOIN pos_session ps ON ps.id = pa.session_id
      LEFT JOIN res_company rc ON rc.id = pa.company_id
     WHERE COALESCE(pa.amount, 0) <> 0

    UNION ALL

    -- Remboursements d'acompte non retire : sortie de caisse reelle, donc
    -- montant negatif, le jour ou l'argent quitte le tiroir. La caisse retenue
    -- est celle de la session du remboursement, qui n'est pas toujours celle
    -- du versement.
    SELECT (pa.id * 10 + %s)               AS id,
           'acompte_refund'::varchar       AS source,
           %s                              AS date,
           pa.company_id                   AS company_id,
           rc.currency_id                  AS currency_id,
           COALESCE(pa.refund_session_id, pa.session_id) AS session_id,
           COALESCE(ps.config_id, pa.config_id) AS config_id,
           pa.payment_method_id            AS payment_method_id,
           COALESCE(CASE WHEN ppm.is_cash_count THEN ps.cash_journal_id END,
                    ppm.journal_id)        AS journal_id,
           COALESCE(ppm.is_cash_count, FALSE) AS is_cash_count,
           pa.partner_id                   AS partner_id,
           pa.user_id                      AS user_id,
           NULL::integer                   AS pos_order_id,
           pa.id                           AS acompte_id,
           -pa.amount_refunded             AS amount
      FROM pos_acompte pa
      JOIN pos_payment_method ppm ON ppm.id = pa.payment_method_id
      LEFT JOIN pos_session ps
             ON ps.id = COALESCE(pa.refund_session_id, pa.session_id)
      LEFT JOIN res_company rc ON rc.id = pa.company_id
     WHERE COALESCE(pa.amount_refunded, 0) <> 0
)""" % (self._table, SOURCE_SUFFIX['sale'], SOURCE_SUFFIX['acompte'],
        SOURCE_SUFFIX['acompte_refund'], self._refund_date_sql()))
