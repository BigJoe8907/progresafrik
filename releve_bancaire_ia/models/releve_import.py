# -*- coding: utf-8 -*-
import base64
import io
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, float_is_zero

from . import moteur_claude, parseur_pdf

_logger = logging.getLogger(__name__)

# Numero de cheque tel qu'il apparait dans un libelle bancaire :
# « CHQ 1234567 », « CHEQUE N 1234567 », « CH. 1234567 ». Sert de repli
# quand le releve n'a pas de colonne dediee.
MOTIF_CHEQUE = re.compile(
    r"CH(?:Q|\wQUE)?\s*(?:N[°o]?|NO|REF)?\s*[.:\-]?\s*(\d{4,})",
    re.IGNORECASE)


def numero_cheque_du_texte(*textes):
    """Premier numero de cheque reconnu dans les textes donnes."""
    for texte in textes:
        trouve = MOTIF_CHEQUE.search(texte or "")
        if trouve:
            return trouve.group(1)
    return ""


class ReleveImportIA(models.Model):
    _name = 'releve.import.ia'
    _description = "Import de releve bancaire (IA)"
    _order = 'create_date desc'

    name = fields.Char(
        string="Reference", compute='_compute_name', store=True, readonly=True)
    journal_id = fields.Many2one(
        'account.journal', string="Journal de banque", required=True,
        domain="[('type', '=', 'bank')]")
    company_id = fields.Many2one(
        'res.company', related='journal_id.company_id', store=True)
    currency_id = fields.Many2one(
        'res.currency', related='journal_id.currency_id')

    fichier = fields.Binary(string="Releve", attachment=True, required=True)
    nom_fichier = fields.Char(string="Nom du fichier")

    state = fields.Selection([
        ('brouillon', "A lire"),
        ('extrait', "A verifier"),
        ('valide', "Genere"),
    ], default='brouillon', string="Etat", copy=False)

    moteur = fields.Selection([
        ('gabarit', "Lecture locale (PDF texte)"),
        ('ia', "Claude (IA)"),
        ('manuel', "Saisie manuelle"),
    ], string="Moteur de lecture", readonly=True, copy=False)

    line_ids = fields.One2many(
        'releve.import.ia.line', 'import_id', string="Operations", copy=False)

    solde_initial = fields.Monetary(string="Solde a l'ouverture")
    soldes_disponibles = fields.Boolean(
        string="Colonne de solde presente", default=True,
        help="Faux lorsque le releve n'affiche pas de solde progressif : la "
             "chaine des soldes ne peut alors pas servir de controle.")
    solde_final_declare = fields.Monetary(
        string="Solde de cloture (releve)",
        help="Solde de cloture tel qu'imprime sur le releve.")
    total_debits_declare = fields.Monetary(string="Total des debits (releve)")
    total_credits_declare = fields.Monetary(string="Total des credits (releve)")

    solde_final_calcule = fields.Monetary(
        string="Solde de cloture (calcule)", compute='_compute_totaux')
    total_debits_calcule = fields.Monetary(
        string="Total des debits (calcule)", compute='_compute_totaux')
    total_credits_calcule = fields.Monetary(
        string="Total des credits (calcule)", compute='_compute_totaux')

    controle_ok = fields.Boolean(
        string="Controles passes", compute='_compute_controle', store=True)
    controle_message = fields.Text(
        string="Resultat des controles", compute='_compute_controle', store=True)
    nb_anomalies = fields.Integer(
        string="Lignes en anomalie", compute='_compute_controle', store=True)

    statement_id = fields.Many2one(
        'account.bank.statement', string="Releve genere", readonly=True,
        copy=False)

    # ------------------------------------------------------------------ calculs
    @api.depends('nom_fichier', 'journal_id')
    def _compute_name(self):
        for imp in self:
            imp.name = imp.nom_fichier or _("Import de releve")

    @api.depends('line_ids.montant', 'solde_initial')
    def _compute_totaux(self):
        for imp in self:
            montants = imp.line_ids.mapped('montant')
            imp.total_debits_calcule = -sum(m for m in montants if m < 0)
            imp.total_credits_calcule = sum(m for m in montants if m > 0)
            imp.solde_final_calcule = imp.solde_initial + sum(montants)

    @api.depends('line_ids.anomalie', 'line_ids.montant', 'line_ids.solde',
                 'solde_initial', 'soldes_disponibles', 'solde_final_declare',
                 'total_debits_declare', 'total_credits_declare', 'state')
    def _compute_controle(self):
        for imp in self:
            imp.nb_anomalies = len(imp.line_ids.filtered('anomalie'))
            imp.controle_ok, imp.controle_message = imp._controler()

    def _controler(self):
        """Renvoie (controles_ok, message detaille)."""
        self.ensure_one()
        arrondi = self.currency_id or self.company_id.currency_id
        precision = arrondi.rounding if arrondi else 0.01
        anomalies = []
        constats = []

        if not self.line_ids:
            return False, _("Aucune operation lue.")

        # 1. chaine des soldes
        if self.soldes_disponibles:
            if self.nb_anomalies:
                anomalies.append(_(
                    "%s ligne(s) dont le solde ne suit pas le mouvement.",
                    self.nb_anomalies))
            else:
                constats.append(_(
                    "Chaine des soldes verifiee sur %s ligne(s).",
                    len(self.line_ids)))
        else:
            constats.append(_(
                "Le releve ne comporte pas de colonne de solde : la chaine des "
                "soldes n'a pas pu etre verifiee."))

        # 2. recoupement avec les totaux imprimes
        for libelle, declare, calcule in (
            (_("Total des debits"), self.total_debits_declare,
             self.total_debits_calcule),
            (_("Total des credits"), self.total_credits_declare,
             self.total_credits_calcule),
            (_("Solde de cloture"), self.solde_final_declare,
             self.solde_final_calcule),
        ):
            if float_is_zero(declare, precision_rounding=precision):
                continue  # totaux absents du releve : rien a recouper
            if float_compare(declare, calcule, precision_rounding=precision):
                anomalies.append(_(
                    "%(libelle)s : %(declare)s sur le releve, %(calcule)s calcule "
                    "(ecart %(ecart)s).",
                    libelle=libelle, declare=declare, calcule=calcule,
                    ecart=declare - calcule))
            else:
                constats.append(_("%s recoupe le releve.", libelle))

        if anomalies:
            return False, "\n".join(["- " + a for a in anomalies])
        return True, "\n".join(["- " + c for c in constats])

    # ------------------------------------------------------------------ actions
    def action_lire(self):
        """Extrait les operations du fichier depose."""
        self.ensure_one()
        if self.state == 'valide':
            raise UserError(_("Ce releve a deja ete genere."))
        if not self.fichier:
            raise UserError(_("Deposez d'abord un fichier."))

        contenu = base64.b64decode(self.fichier)
        nom = self.nom_fichier or ""

        resultat, moteur = self._extraire(contenu, nom)
        self.line_ids.unlink()
        self.write({
            'moteur': moteur,
            'state': 'extrait',
            'solde_initial': resultat.get('solde_initial') or 0.0,
            'soldes_disponibles': resultat.get('soldes_disponibles', True),
            'solde_final_declare': resultat.get('solde_final_declare') or 0.0,
            'total_debits_declare': resultat.get('total_debits_declare') or 0.0,
            'total_credits_declare': resultat.get('total_credits_declare') or 0.0,
            'line_ids': [
                fields.Command.create({
                    'sequence': index * 10,
                    'date': ligne['date'],
                    'date_valeur': ligne.get('date_valeur'),
                    'libelle': ligne['libelle'],
                    'reference': ligne.get('reference'),
                    'numero_cheque': (
                        ligne.get('numero_cheque')
                        or numero_cheque_du_texte(ligne['libelle'],
                                                  ligne.get('reference'))),
                    'montant': ligne['montant'],
                    'solde': ligne.get('solde') or 0.0,
                })
                for index, ligne in enumerate(resultat['lignes'], start=1)
            ],
        })
        return True

    def _extraire(self, contenu, nom):
        """Etage 1 (local) puis etage 2 (IA) si necessaire.

        L'etage 1 n'est retenu que si la chaine des soldes boucle : un gabarit
        qui derape bascule automatiquement sur l'IA plutot que de produire des
        montants faux.
        """
        self.ensure_one()
        try:
            local = parseur_pdf.lire(contenu, nom)
        except Exception:  # noqa: BLE001 - un gabarit qui casse ne doit pas bloquer
            _logger.exception("Le gabarit local a echoue, bascule sur l'IA")
            local = None

        if local and self._chaine_boucle(local):
            totaux = self._totaux_imprimes(contenu, nom)
            local.update(totaux)
            return local, 'gabarit'

        parametres = self.env['ir.config_parameter'].sudo()
        distant = moteur_claude.lire(
            contenu, nom,
            cle_api=parametres.get_param('releve_bancaire_ia.cle_api'),
            modele=parametres.get_param('releve_bancaire_ia.modele'),
            effort=parametres.get_param('releve_bancaire_ia.effort'),
        )
        jetons = distant.pop('jetons', None)
        if jetons:
            _logger.info(
                "Releve %s extrait par IA : %s jetons entree, %s sortie",
                nom, jetons['entree'], jetons['sortie'])
        return distant, 'ia'

    @staticmethod
    def _chaine_boucle(resultat):
        """Verifie solde(N) = solde(N-1) + montant(N) sur toutes les lignes."""
        courant = resultat.get('solde_initial')
        if courant is None:
            return False
        for ligne in resultat['lignes']:
            if ligne.get('solde') is None:
                return False
            courant += ligne['montant']
            if abs(courant - ligne['solde']) > 0.005:
                return False
        return True

    @staticmethod
    def _totaux_imprimes(contenu, nom):
        """Recupere les totaux debit / credit / cloture de l'en-tete du releve."""
        try:
            import pdfplumber  # dependance optionnelle : import tardif
            with pdfplumber.open(io.BytesIO(contenu)) as pdf:
                texte = pdf.pages[0].extract_text() or ""
        except Exception:  # noqa: BLE001
            return {}

        def cherche(motif):
            trouve = re.search(motif + r"\s*:?\s*(-?[\d,]+)", texte)
            return float(trouve.group(1).replace(",", "")) if trouve else 0.0

        return {
            'total_debits_declare': cherche(r"Total des d.bits"),
            'total_credits_declare': cherche(r"Total des cr.dits"),
            'solde_final_declare': cherche(r"Solde de cl.ture"),
        }

    def action_generer(self):
        """Cree le releve bancaire Odoo en brouillon."""
        self.ensure_one()
        if self.state != 'extrait':
            raise UserError(_("Lisez d'abord le fichier."))
        if not self.controle_ok:
            raise UserError(_(
                "Les controles ne passent pas, le releve ne peut pas etre "
                "genere :\n\n%s\n\nCorrigez les lignes signalees en rouge.",
                self.controle_message or ""))

        lignes = self.line_ids.sorted('sequence')
        statement = self.env['account.bank.statement'].create({
            'name': self.nom_fichier or self.name,
            'date': lignes[-1].date,
            'balance_start': self.solde_initial,
            'balance_end_real': self.solde_final_calcule,
            'line_ids': [
                fields.Command.create(self._valeurs_ligne_releve(ligne))
                for ligne in lignes
            ],
        })
        # trace : le fichier source reste attache au releve genere
        piece = self.env['ir.attachment'].create({
            'name': self.nom_fichier or self.name,
            'datas': self.fichier,
            'res_model': 'account.bank.statement',
            'res_id': statement.id,
        })
        statement.attachment_ids = [fields.Command.link(piece.id)]

        self.write({'statement_id': statement.id, 'state': 'valide'})
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.bank.statement',
            'res_id': statement.id,
            'view_mode': 'form',
        }

    def _valeurs_ligne_releve(self, ligne):
        """Valeurs de la ligne de releve Odoo produite depuis une operation lue.

        Point d'extension : un module qui ajoute une colonne au releve
        (numero de cheque, reference de remise, code operation) se greffe ici
        plutot que de reecrire `action_generer`.
        """
        self.ensure_one()
        return {
            'sequence': ligne.sequence,
            'date': ligne.date,
            'payment_ref': ligne.libelle or '/',
            'ref': ligne.reference or False,
            'amount': ligne.montant,
            'partner_id': ligne.partner_id.id or False,
            'journal_id': self.journal_id.id,
        }

    def action_reinitialiser(self):
        self.ensure_one()
        if self.statement_id:
            raise UserError(_(
                "Un releve a deja ete genere a partir de cet import. "
                "Supprimez-le d'abord si vous voulez recommencer."))
        self.line_ids.unlink()
        self.write({'state': 'brouillon', 'moteur': False})
        return True

    def action_voir_statement(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.bank.statement',
            'res_id': self.statement_id.id,
            'view_mode': 'form',
        }


class ReleveImportIALine(models.Model):
    _name = 'releve.import.ia.line'
    _description = "Operation d'un import de releve bancaire"
    _order = 'sequence, id'

    import_id = fields.Many2one(
        'releve.import.ia', required=True, ondelete='cascade', index=True)
    currency_id = fields.Many2one(
        'res.currency', related='import_id.currency_id')
    sequence = fields.Integer(default=10)

    date = fields.Date(string="Date", required=True)
    date_valeur = fields.Date(string="Date de valeur")
    libelle = fields.Char(string="Libelle", required=True)
    reference = fields.Char(string="Reference")
    numero_cheque = fields.Char(
        string="N° de cheque",
        help="Colonne « cheque » du releve. Extraite du libelle quand le "
             "releve n'a pas de colonne dediee.")
    partner_id = fields.Many2one('res.partner', string="Partenaire")

    montant = fields.Monetary(
        string="Montant", required=True,
        help="Debit en negatif, credit en positif.")
    solde = fields.Monetary(
        string="Solde (releve)",
        help="Solde progressif reproduit du releve. Sert au controle.")
    # Les trois champs sortent du meme calcul : ils doivent partager le meme
    # mode de stockage, sinon Odoo signale une incoherence au montage du
    # registre. Ils sont stockes, ce qui permet aussi de filtrer et de trier
    # sur l'ecart et sur l'anomalie.
    solde_calcule = fields.Monetary(
        string="Solde (calcule)", compute='_compute_controle', store=True)
    ecart = fields.Monetary(
        string="Ecart", compute='_compute_controle', store=True)
    anomalie = fields.Boolean(
        string="Anomalie", compute='_compute_controle', store=True)

    @api.depends('montant', 'solde', 'sequence', 'import_id.solde_initial',
                 'import_id.soldes_disponibles', 'import_id.line_ids.montant')
    def _compute_controle(self):
        # valeurs par defaut : toute ligne de `self` doit etre servie
        for ligne in self:
            ligne.solde_calcule = 0.0
            ligne.ecart = 0.0
            ligne.anomalie = False
        for imp in self.mapped('import_id'):
            courant = imp.solde_initial
            for ligne in imp.line_ids.sorted('sequence'):
                courant += ligne.montant
                ligne.solde_calcule = courant
                if imp.soldes_disponibles:
                    ligne.ecart = ligne.solde - courant
                    ligne.anomalie = abs(ligne.ecart) > 0.005
                else:
                    ligne.ecart = 0.0
                    ligne.anomalie = False
