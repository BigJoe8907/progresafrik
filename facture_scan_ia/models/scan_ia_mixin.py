# -*- coding: utf-8 -*-
"""Logique commune au scan des factures fournisseurs et des notes de frais.

Le mixin s'occupe de tout ce qui ne depend pas du document cible :
lecture de la piece jointe, appel au moteur IA, recherche ou creation du
fournisseur, choix de la devise, des comptes et des taxes, rapport de
controle et file d'attente. Chaque modele (account.move, hr.expense) ne fait
que traduire l'extraction en valeurs de ses propres champs
(`_scan_ia_appliquer`).
"""
import io
import json
import logging
import os
import re
from datetime import timedelta

from markupsafe import Markup

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare, float_is_zero, str2bool
from odoo.tools.pdf import PdfFileReader, PdfFileWriter
from odoo.tools.sql import escape_psql

from . import moteur_ia

_logger = logging.getLogger(__name__)

TYPES_MIME_LISIBLES = tuple(moteur_ia.TYPES_MIME)

# Comptes proposes a l'IA : charges et immobilisations.
TYPES_COMPTES_PROPOSES = (
    'expense', 'expense_direct_cost', 'asset_fixed', 'asset_non_current',
)
TYPES_COMPTES_IMMOBILISATION = ('asset_fixed', 'asset_non_current')

# Un compte « historique » n'est impose que s'il domine nettement les
# factures deja comptabilisees du fournisseur.
HISTORIQUE_MIN_OCCURRENCES = 3
HISTORIQUE_PART_MIN = 0.75

# Un IFU lu n'est rapproche par la fin (« BJ3202312345678 » pour
# « 3202312345678 ») qu'a partir de cette longueur (13 chiffres au Benin).
IFU_LONGUEUR_MIN_SUFFIXE = 8

# Modeles dont la file d'attente est videe par la tache planifiee.
MODELES_SCAN_IA = ('account.move', 'hr.expense')

# Garde-fou : au-dela, le decoupage propose par l'IA est ignore.
DOCUMENTS_PAR_FICHIER_MAX = 50

DEVISES_ALIAS = {
    'FCFA': 'XOF', 'CFA': 'XOF', 'F CFA': 'XOF', 'FRANC CFA': 'XOF',
    'XOF': 'XOF', 'EURO': 'EUR', '€': 'EUR', '$': 'USD', 'US$': 'USD',
}


class Controles:
    """Accumule les controles d'un scan et produit le rapport HTML."""

    NIVEAUX = {
        'ok': ('fa-check-circle', 'text-success'),
        'info': ('fa-info-circle', 'text-info'),
        'alerte': ('fa-exclamation-triangle', 'text-warning'),
        'erreur': ('fa-times-circle', 'text-danger'),
    }

    def __init__(self):
        self.items = []
        self.lignes = []

    def ajouter(self, niveau, message):
        self.items.append((niveau, message))

    def ok(self, message):
        self.ajouter('ok', message)

    def info(self, message):
        self.ajouter('info', message)

    def alerte(self, message):
        self.ajouter('alerte', message)

    def erreur(self, message):
        self.ajouter('erreur', message)

    @property
    def nb_a_verifier(self):
        return sum(1 for niveau, _m in self.items if niveau in ('alerte', 'erreur'))

    def html(self, env, jetons=None):
        _ = env._
        lignes_html = Markup().join(
            Markup('<li><i class="fa %s %s me-1"></i>%s</li>')
            % (self.NIVEAUX[niveau][0], self.NIVEAUX[niveau][1], message)
            for niveau, message in self.items
        )
        rapport = Markup('<p><strong>%s</strong></p><ul class="list-unstyled">%s</ul>') % (
            _("Controles"), lignes_html)
        if self.lignes:
            entete = Markup('<tr><th>%s</th><th class="text-end">%s</th><th>%s</th><th>%s</th><th>%s</th></tr>') % (
                _("Libelle"), _("Montant HT"), _("Compte"), _("Origine du compte"), _("Taxes"))
            corps = Markup().join(
                Markup('<tr><td>%s</td><td class="text-end">%s</td><td>%s</td><td>%s</td><td>%s</td></tr>')
                % ligne for ligne in self.lignes
            )
            rapport += Markup(
                '<p class="mt-3"><strong>%s</strong></p>'
                '<table class="table table-sm table-borderless">%s%s</table>'
            ) % (_("Imputation proposee"), entete, corps)
        if jetons:
            rapport += Markup('<p class="text-muted small">%s</p>') % _(
                "Modele %(modele)s - jetons : %(entree)s en entree (%(cache)s lus en cache), %(sortie)s en sortie.",
                modele=jetons.get('modele'), entree=jetons.get('entree'),
                cache=jetons.get('cache_lu'), sortie=jetons.get('sortie'))
        return rapport


class ScanIaMixin(models.AbstractModel):
    _name = 'scan.ia.mixin'
    _description = "Lecture de documents par IA"

    scan_ia_state = fields.Selection(
        selection=[
            ('to_process', "En file d'attente"),
            ('done', "Lu, controles OK"),
            ('warning', "Lu, a verifier"),
            ('error', "Echec de lecture"),
        ],
        string="Scan IA", copy=False, readonly=True, index='btree_not_null',
        help="Vide : document jamais lu par l'IA.")
    scan_ia_type_facture = fields.Selection(
        selection=moteur_ia.TYPES_FACTURE, string="Type de depense (IA)",
        copy=False,
        help="Nature de la depense detectee par l'IA. Sert au choix du "
             "compte via les regles du scan IA.")
    scan_ia_resume = fields.Char(string="Resultat du scan IA", copy=False, readonly=True)
    scan_ia_rapport = fields.Html(string="Rapport du scan IA", copy=False, readonly=True)
    scan_ia_erreur = fields.Text(string="Erreur du scan IA", copy=False, readonly=True)
    # Pas de `groups` sur le champ : il est ecrit par l'utilisateur qui scanne
    # (un groupe manquant leverait une AccessError) ; il n'est affiche qu'en
    # mode developpeur.
    scan_ia_donnees = fields.Text(
        string="Donnees lues par l'IA", copy=False, readonly=True)
    scan_ia_date = fields.Datetime(string="Date du scan IA", copy=False, readonly=True)

    # ------------------------------------------------------------------
    # A definir par chaque modele
    # ------------------------------------------------------------------
    def _scan_ia_consigne(self):
        """Precision envoyee a l'IA avec le document."""
        raise NotImplementedError

    def _scan_ia_verifier_modifiable(self):
        """Leve une UserError si le document ne peut plus etre modifie."""
        raise NotImplementedError

    def _scan_ia_appliquer(self, donnees, controles):
        """Reporte l'extraction sur l'enregistrement et complete les controles."""
        raise NotImplementedError

    def _scan_ia_creer_semblable(self, piece, message):
        """Cree, sans le lire, un brouillon semblable a celui-ci (meme type,
        journal, employe...) rattache au fichier `piece`."""
        raise NotImplementedError

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_scan_ia(self):
        """Bouton « Scanner (IA) » : lit la piece jointe et remplit le document.

        Un document seul est lu immediatement (une erreur est affichee telle
        quelle) ; une selection est mise en file d'attente.
        """
        for record in self:
            record._scan_ia_verifier_modifiable()
            record._scan_ia_piece_jointe(lever=True)
        if len(self) == 1:
            self._scan_ia_executer(lever=True)
            return True
        self._scan_ia_planifier()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'info',
                'message': self.env._(
                    "%s document(s) mis en file d'attente pour la lecture par IA.",
                    len(self)),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    def _scan_ia_planifier(self):
        """Met les documents en file d'attente et reveille la tache planifiee."""
        self.write({'scan_ia_state': 'to_process', 'scan_ia_erreur': False})
        cron = self.env.ref('facture_scan_ia.ir_cron_scan_ia', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    def _scan_ia_traiter(self):
        """Traite des documents fraichement crees : un seul tout de suite (pour
        l'ouvrir rempli), plusieurs en tache de fond (delai HTTP)."""
        if len(self) == 1:
            self._scan_ia_executer(lever=False)
        elif self:
            self._scan_ia_planifier()

    @api.model
    def _cron_scan_ia(self, limite=20):
        """Tache planifiee : vide les files d'attente des factures et des notes
        de frais."""
        # Meme schema que account_followup : le reste a traiter (les deux files
        # ensemble) est annonce une seule fois, chaque document traite est
        # valide (commit) ; s'il en reste a la fin du lot ou si le temps alloue
        # est ecoule, la tache est relancee aussitot par le planificateur.
        Cron = self.env['ir.cron']
        domaine = [('scan_ia_state', '=', 'to_process')]
        modeles = [self.env[nom] for nom in MODELES_SCAN_IA if nom in self.env]
        Cron._commit_progress(remaining=sum(Modele.search_count(domaine) for Modele in modeles))
        restant = limite
        for Modele in modeles:
            for record in Modele.search(domaine, order='id', limit=restant):
                record.with_company(record.company_id)._scan_ia_executer(lever=False)
                restant -= 1
                if not Cron._commit_progress(1) or not restant:
                    return

    # ------------------------------------------------------------------
    # Lecture
    # ------------------------------------------------------------------
    def _scan_ia_piece_jointe(self, lever=False):
        """Piece jointe a lire : la piece principale si elle est lisible, sinon
        la derniere piece PDF ou image du document."""
        self.ensure_one()
        piece = self.message_main_attachment_id
        if not piece or piece.mimetype not in TYPES_MIME_LISIBLES:
            piece = self.env['ir.attachment'].search([
                ('res_model', '=', self._name),
                ('res_id', '=', self.id),
                ('mimetype', 'in', TYPES_MIME_LISIBLES),
            ], order='id desc', limit=1)
        if not piece and lever:
            raise UserError(self.env._(
                "Aucune piece jointe lisible (PDF ou image) sur « %s ». "
                "Joignez d'abord la facture ou le justificatif.",
                self.display_name))
        return piece

    def _scan_ia_parametres(self):
        parametres = self.env['ir.config_parameter'].sudo()
        return {
            # Repli sur la cle du module des releves bancaires s'il est installe.
            'cle_api': (parametres.get_param('facture_scan_ia.cle_api')
                        or parametres.get_param('releve_bancaire_ia.cle_api')),
            'modele': parametres.get_param('facture_scan_ia.modele') or moteur_ia.MODELE_DEFAUT,
            'effort': parametres.get_param('facture_scan_ia.effort') or moteur_ia.EFFORT_DEFAUT,
            # Case decochee = parametre supprime ; il est cree a 'True' a l'installation.
            'creer_fournisseur': str2bool(parametres.get_param('facture_scan_ia.creer_fournisseur') or 'False'),
            'prefixes': [
                prefixe.strip()
                for prefixe in (parametres.get_param('facture_scan_ia.prefixes_comptes') or '').split(',')
                if prefixe.strip()
            ],
        }

    def _scan_ia_comptes_candidats(self, company):
        """Comptes de charge et d'immobilisation proposes a l'IA."""
        comptes = self.env['account.account'].sudo().with_company(company).search([
            ('company_ids', 'parent_of', company.id),
            ('account_type', 'in', TYPES_COMPTES_PROPOSES),
            ('active', '=', True),
        ], order='code')
        prefixes = self._scan_ia_parametres()['prefixes']
        if prefixes:
            comptes = comptes.filtered(lambda c: (c.code or '').startswith(tuple(prefixes)))
        return comptes

    def _scan_ia_categories_depense(self, company):
        """Categories de depense sans cout fixe (le montant vient du recu)."""
        return self.env['product.product'].sudo().with_company(company).search([
            ('can_be_expensed', '=', True),
            ('standard_price', '=', 0),
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ], order='name')

    def _scan_ia_contexte(self, company):
        """Description stable de la societe envoyee (et mise en cache) avec
        chaque document : identite, plan comptable propose, categories."""
        comptes = self._scan_ia_comptes_candidats(company)
        categories = self._scan_ia_categories_depense(company)
        plan = "\n".join(f"{compte.code} {compte.name}" for compte in comptes)
        liste_categories = "\n".join(f"- {categorie.name}" for categorie in categories)
        return (
            "SOCIETE DESTINATAIRE (le client, jamais le fournisseur)\n"
            f"Nom : {company.name}\n"
            f"Identifiant fiscal (IFU) : {company.vat or 'non renseigne'}\n"
            f"Pays : {company.country_id.name or ''}\n"
            f"Devise de la societe : {company.currency_id.name}\n\n"
            "PLAN COMPTABLE PROPOSE (code puis intitule)\n"
            f"{plan}\n\n"
            "CATEGORIES DE DEPENSE\n"
            f"{liste_categories or '- (aucune)'}\n"
        )

    def _scan_ia_lire(self):
        """Appelle le moteur IA sur la piece jointe du document."""
        self.ensure_one()
        piece = self._scan_ia_piece_jointe(lever=True)
        parametres = self._scan_ia_parametres()
        return moteur_ia.extraire(
            contenu=piece.raw,
            mimetype=piece.mimetype,
            nom_fichier=piece.name,
            contexte=self._scan_ia_contexte(self.company_id),
            consigne_document=self._scan_ia_consigne(),
            cle_api=parametres['cle_api'],
            modele=parametres['modele'],
            effort=parametres['effort'],
        )

    def _scan_ia_executer(self, lever=False):
        """Lit le document, le remplit et enregistre le rapport.

        :param bool lever: propager les erreurs (bouton sur un document) au
            lieu de les consigner sur le document (lot, tache de fond).
        """
        self.ensure_one()
        donnees_brutes = False
        jetons = None
        controles = Controles()
        lecture_tentee = False
        try:
            self._scan_ia_verifier_modifiable()
            lecture_tentee = True
            donnees, jetons = self._scan_ia_lire()
            # Copie fidele de la reponse, avant que l'application ne la complete.
            donnees_brutes = json.dumps(donnees, ensure_ascii=False, indent=2)
            # Avant l'application, et garde meme si elle echoue : les autres
            # documents du fichier ont leur propre brouillon, en file d'attente.
            self._scan_ia_decouper(donnees, controles)
            # Tout ou rien : un echec apres la lecture (y compris a l'ecriture
            # du rapport) laisse le document intact et le sort de la file.
            with self.env.cr.savepoint():
                self._scan_ia_appliquer(donnees, controles)
                self._scan_ia_controler_dgi(donnees, controles)
                self._scan_ia_enregistrer_rapport(controles, jetons, donnees_brutes)
        except Exception as err:  # noqa: BLE001 - consigne puis eventuellement relance
            # Reponse de l'API inexploitable : lecture facturee quand meme.
            jetons = jetons or getattr(err, 'jetons', None)
            message = err.args[0] if err.args else repr(err)
            if lever:
                if jetons:
                    # L'erreur annule la transaction : la lecture facturee est
                    # comptee dans une transaction a part.
                    self._scan_ia_journaliser('error', jetons, erreur=str(message), a_part=True)
                raise
            if not isinstance(err, (UserError, ValidationError)):
                _logger.exception("Scan IA de %s impossible", self.display_name)
            self.write({
                'scan_ia_state': 'error',
                'scan_ia_erreur': message,
                'scan_ia_resume': self.env._("Echec de la lecture par IA"),
                'scan_ia_donnees': donnees_brutes,
                'scan_ia_date': fields.Datetime.now(),
            })
            if lecture_tentee:
                # Document devenu non modifiable entre-temps : pas une lecture.
                self._scan_ia_journaliser('error', jetons, erreur=str(message))
            return False
        self._scan_ia_journaliser(self.scan_ia_state, jetons, nb_points=controles.nb_a_verifier)
        return True

    def _scan_ia_journaliser(self, etat, jetons, nb_points=0, erreur=False, a_part=False):
        """Ligne du tableau de bord. Ne doit jamais faire echouer le scan.

        :param bool a_part: ecrire dans une transaction separee, validee meme
            si la transaction courante est ensuite annulee.
        """
        Lecture = self.env['facture.scan.lecture']
        try:
            valeurs = Lecture._valeurs_lecture(
                self, etat, jetons=jetons, nb_points=nb_points, erreur=erreur)
            if a_part:
                # Le fournisseur a pu etre cree dans la transaction annulee.
                valeurs.pop('partner_id', None)
                with self.env.registry.cursor() as cr:
                    api.Environment(cr, SUPERUSER_ID, {})['facture.scan.lecture'].create(valeurs)
            else:
                with self.env.cr.savepoint():
                    Lecture.sudo().create(valeurs)
        except Exception:  # noqa: BLE001
            _logger.exception("Journalisation du scan IA impossible pour %s", self.display_name)

    def _scan_ia_partenaire(self):
        """Fournisseur lu, pour le tableau de bord."""
        return self.env['res.partner']

    def _scan_ia_enregistrer_rapport(self, controles, jetons, donnees_brutes):
        nb = controles.nb_a_verifier
        if nb:
            resume = self.env._("Lu par IA : %s point(s) a verifier", nb)
        else:
            resume = self.env._("Lu par IA : tous les controles sont passes")
        rapport = controles.html(self.env, jetons)
        self.write({
            'scan_ia_state': 'warning' if nb else 'done',
            'scan_ia_resume': resume,
            'scan_ia_rapport': rapport,
            'scan_ia_erreur': False,
            'scan_ia_donnees': donnees_brutes,
            'scan_ia_date': fields.Datetime.now(),
        })
        self.message_post(body=Markup('<p><strong>%s</strong></p>%s') % (resume, rapport))

    # ------------------------------------------------------------------
    # Plusieurs documents dans un meme fichier
    # ------------------------------------------------------------------
    @staticmethod
    def _scan_ia_plages(decoupage, nb_pages):
        """Plages de pages (debut, fin) des documents du fichier, telles que
        l'IA les a indiquees. Liste vide si elles sont incoherentes : hors du
        fichier, dans le desordre ou se chevauchant."""
        plages = []
        for entree in decoupage or []:
            try:
                debut, fin = int(entree.get('page_debut')), int(entree.get('page_fin'))
            except (AttributeError, TypeError, ValueError):
                return []
            if not 1 <= debut <= fin <= nb_pages:
                return []
            if plages and debut <= plages[-1][1]:
                return []
            plages.append((debut, fin))
        return plages

    @staticmethod
    def _scan_ia_extraire_pages(contenu, plages):
        """Un PDF par plage de pages (numerotees a partir de 1)."""
        # `pages` et `add_page` / `addPage` : noms communs a toutes les
        # versions de pypdf / PyPDF2 prises en charge par Odoo, sans
        # avertissement d'obsolescence.
        lecteur = PdfFileReader(io.BytesIO(contenu), strict=False)
        morceaux = []
        for debut, fin in plages:
            ecrivain = PdfFileWriter()
            ajouter = getattr(ecrivain, 'add_page', None) or ecrivain.addPage
            for numero in range(debut - 1, fin):
                ajouter(lecteur.pages[numero])
            with io.BytesIO() as tampon:
                ecrivain.write(tampon)
                morceaux.append(tampon.getvalue())
        return morceaux

    def _scan_ia_decouper(self, donnees, controles):
        """Fichier contenant plusieurs documents (pile de factures scannee en
        un seul PDF) : ce brouillon garde les pages du premier, celui que l'IA
        vient de lire ; chacun des suivants recoit son propre brouillon, mis
        en file d'attente."""
        self.ensure_one()
        _ = self.env._
        decoupage = donnees.get('decoupage') or []
        if len(decoupage) < 2:
            return
        piece = self._scan_ia_piece_jointe()
        if (piece.mimetype or '').lower() != 'application/pdf':
            controles.alerte(_(
                "L'image semble contenir %s documents : seul le premier a ete lu. "
                "Photographiez-les un par un.", len(decoupage)))
            return
        if not self.company_id.scan_ia_decouper_pdf:
            controles.alerte(_(
                "Le fichier semble contenir %s documents : seul le premier a ete "
                "lu. Decoupez-le, ou activez le decoupage automatique dans les "
                "parametres.", len(decoupage)))
            return
        try:
            contenu = piece.raw
            nb_pages = len(PdfFileReader(io.BytesIO(contenu), strict=False).pages)
            plages = self._scan_ia_plages(decoupage, nb_pages)
            if len(plages) > DOCUMENTS_PAR_FICHIER_MAX:
                plages = []
            morceaux = self._scan_ia_extraire_pages(contenu, plages) if len(plages) > 1 else []
        except Exception as err:  # noqa: BLE001 - PDF illisible par pypdf
            _logger.info("Decoupage de %s impossible : %s", piece.name, err)
            morceaux = []
        if not morceaux:
            controles.alerte(_(
                "Le fichier semble contenir %s documents mais n'a pas pu etre "
                "decoupe : seul le premier a ete lu. Decoupez-le a la main.",
                len(decoupage)))
            return

        base = os.path.splitext(piece.name or '')[0] or _("Document")

        def nom(debut, fin):
            pages = f"p. {debut}" if debut == fin else f"p. {debut}-{fin}"
            return f"{base} ({pages}).pdf"

        Piece = self.env['ir.attachment']
        nouvelles = Piece.create([{
            'name': nom(debut, fin),
            'raw': morceau,
            'mimetype': 'application/pdf',
        } for (debut, fin), morceau in zip(plages, morceaux)])
        premiere, suivantes = nouvelles[0], nouvelles[1:]

        # Le fichier d'origine reste joint a ce brouillon ; la piece lue est
        # desormais celle du premier document.
        premiere.write({'res_model': self._name, 'res_id': self.id})
        self.write(self._scan_ia_valeurs_creation())
        self._message_set_main_attachment_id(premiere, force=True)
        semblables = self.browse()
        for suivante, (debut, fin) in zip(suivantes, plages[1:]):
            semblables |= self._scan_ia_creer_semblable(suivante, Markup(_(
                "Pages %(debut)s a %(fin)s du fichier « %(fichier)s », decoupe par "
                "le scan IA depuis %(origine)s.")) % {
                    'debut': debut, 'fin': fin, 'fichier': piece.name,
                    'origine': self._get_html_link(),
                })
        semblables._scan_ia_planifier()

        liens = Markup(', ').join(semblable._get_html_link() for semblable in semblables)
        self.message_post(
            body=Markup(_(
                "Le fichier « %(fichier)s » contenait %(nombre)s documents : ce "
                "brouillon garde les pages %(debut)s a %(fin)s, les autres sont "
                "lus a part : %(liens)s.")) % {
                    'fichier': piece.name, 'nombre': len(plages),
                    'debut': plages[0][0], 'fin': plages[0][1], 'liens': liens,
                },
            attachment_ids=premiere.ids)
        controles.info(_(
            "Fichier de %(nombre)s documents decoupe : ce brouillon garde les pages "
            "%(debut)s a %(fin)s, les %(autres)s autres sont en file d'attente.",
            nombre=len(plages), debut=plages[0][0], fin=plages[0][1],
            autres=len(semblables)))
        couvertes = {page for debut, fin in plages for page in range(debut, fin + 1)}
        oubliees = [str(page) for page in range(1, nb_pages + 1) if page not in couvertes]
        if oubliees:
            controles.alerte(_(
                "Page(s) %s du fichier rattachee(s) a aucun document (page blanche ?) : "
                "verifiez le fichier d'origine.", ", ".join(oubliees)))

    # ------------------------------------------------------------------
    # Rattachement du fichier
    # ------------------------------------------------------------------
    def _scan_ia_attacher(self, piece, message=None):
        """Rattache le fichier depose au document et en fait la piece principale."""
        self.ensure_one()
        piece.write({'res_model': self._name, 'res_id': self.id})
        self._message_set_main_attachment_id(piece, force=True)
        self.message_post(
            body=message or self.env._("Document depose pour lecture par IA."),
            attachment_ids=piece.ids)

    @api.model
    def _scan_ia_valeurs_creation(self):
        """Valeurs ajoutees a la creation : bloque l'OCR IAP d'Odoo (payant) si
        le module account_invoice_extract / hr_expense_extract est installe,
        pour que le document ne soit pas lu deux fois."""
        if 'extract_state' in self._fields:
            return {'extract_state': 'done'}
        return {}

    # ------------------------------------------------------------------
    # Fournisseur
    # ------------------------------------------------------------------
    @staticmethod
    def _scan_ia_normaliser(texte):
        return re.sub(r'\s+', '', texte or '').upper()

    def _scan_ia_fournisseur(self, infos, company, controles, creer=True):
        """Retrouve le fournisseur (IFU, e-mail, nom) ou le cree.

        Les coordonnees bancaires d'un fournisseur EXISTANT ne sont jamais
        modifiees : un RIB different de ceux connus est signale (fraude au
        changement de RIB).

        :return: (partenaire ou res.partner vide, compte bancaire ou vide)
        """
        _ = self.env._
        Partner = self.env['res.partner']
        nom = (infos.get('nom') or '').strip()
        ifu = self._scan_ia_normaliser(infos.get('ifu'))
        email = (infos.get('email') or '').strip().lower()
        iban = self._scan_ia_normaliser(infos.get('compte_bancaire'))
        domaine_societe = ['|', ('company_id', '=', False), ('company_id', '=', company.id)]
        own = company.partner_id.commercial_partner_id

        # Les valeurs lues sont echappees : un « % » ou un « _ » imprime ne
        # doit pas servir de joker dans la recherche.
        partenaire, approche = Partner, False
        if ifu:
            partenaire = Partner.search(domaine_societe + [('vat', '=ilike', escape_psql(ifu))], limit=1)
            if not partenaire and len(ifu) >= IFU_LONGUEUR_MIN_SUFFIXE:
                partenaire = Partner.search(
                    domaine_societe + [('vat', '=ilike', '%' + escape_psql(ifu))], limit=1)
        if not partenaire and email:
            partenaire = Partner.search(domaine_societe + [('email', '=ilike', escape_psql(email))], limit=1)
        if not partenaire and nom:
            partenaire = Partner.search(domaine_societe + [('name', '=ilike', escape_psql(nom))], limit=1)
            if not partenaire:
                candidats = Partner.search(
                    domaine_societe + [('name', 'ilike', escape_psql(nom)), ('is_company', '=', True)], limit=2)
                partenaire = candidats if len(candidats) == 1 else Partner
                approche = bool(partenaire)
        partenaire = partenaire.commercial_partner_id

        if partenaire and partenaire == own:
            controles.erreur(_(
                "L'IA a lu votre propre societe comme fournisseur : choisissez "
                "le fournisseur a la main."))
            return Partner, self.env['res.partner.bank']

        if partenaire:
            if approche:
                # Nom seulement approchant : on ne touche pas a la fiche.
                controles.alerte(_(
                    "Fournisseur rapproche par un nom voisin : « %(lu)s » lu, "
                    "« %(retenu)s » retenu. Verifiez-le.",
                    lu=nom, retenu=partenaire.display_name))
            else:
                controles.ok(_("Fournisseur reconnu : %s", partenaire.display_name))
                self._scan_ia_completer_fournisseur(partenaire, infos, controles)
            banque = self._scan_ia_verifier_banque(partenaire, iban, controles)
            return partenaire, banque

        if not nom:
            controles.alerte(_("Nom du fournisseur illisible : renseignez-le a la main."))
            return Partner, self.env['res.partner.bank']
        if not creer:
            controles.alerte(_(
                "Fournisseur « %s » inconnu ; la creation automatique est "
                "desactivee dans les parametres.", nom))
            return Partner, self.env['res.partner.bank']

        partenaire = self._scan_ia_creer_fournisseur(infos, controles)
        banque = self.env['res.partner.bank']
        if partenaire and iban:
            try:
                with self.env.cr.savepoint():
                    banque = self.env['res.partner.bank'].create({
                        'acc_number': infos.get('compte_bancaire').strip(),
                        'partner_id': partenaire.id,
                    })
            except Exception as err:  # noqa: BLE001 - champ facultatif
                controles.alerte(_("Compte bancaire non enregistre : %s", err))
        return partenaire, banque

    def _scan_ia_valeurs_fournisseur(self, infos):
        """Valeurs res.partner tirees de l'extraction (champs non vides)."""
        valeurs = {
            'vat': self._scan_ia_normaliser(infos.get('ifu')),
            'street': (infos.get('adresse') or '').strip(),
            'city': (infos.get('ville') or '').strip(),
            'phone': (infos.get('telephone') or '').strip(),
            'email': (infos.get('email') or '').strip().lower(),
            'website': (infos.get('site_web') or '').strip(),
        }
        if 'company_registry' in self.env['res.partner']._fields:
            valeurs['company_registry'] = (infos.get('rccm') or '').strip()
        code_pays = (infos.get('code_pays') or '').strip().upper()
        if code_pays:
            pays = self.env['res.country'].search([('code', '=', code_pays)], limit=1)
            if pays:
                valeurs['country_id'] = pays.id
        return {cle: valeur for cle, valeur in valeurs.items() if valeur}

    def _scan_ia_creer_fournisseur(self, infos, controles):
        _ = self.env._
        Partner = self.env['res.partner']
        if not Partner.has_access('create'):
            # Un employe sans droit de creation de contact peut tout de meme
            # obtenir la fiche du fournisseur de sa note de frais.
            Partner = Partner.sudo()
        valeurs = dict(
            self._scan_ia_valeurs_fournisseur(infos),
            name=infos['nom'].strip(),
            is_company=True,
            supplier_rank=1,
            comment=_("Cree automatiquement par le scan IA."),
        )
        try:
            with self.env.cr.savepoint():
                partenaire = Partner.create(valeurs)
        except ValidationError as err:
            # IFU refuse par le controle de format : on cree sans, et on le dit.
            controles.alerte(_("Identifiant fiscal « %(ifu)s » refuse : %(err)s",
                               ifu=valeurs.get('vat'), err=err.args[0]))
            valeurs.pop('vat', None)
            valeurs.pop('country_id', None)
            partenaire = Partner.create(valeurs)
        controles.info(_("Nouveau fournisseur cree : %s", partenaire.display_name))
        return partenaire.sudo(False)

    def _scan_ia_completer_fournisseur(self, partenaire, infos, controles):
        """Complete uniquement les champs vides d'une fiche existante."""
        if not partenaire.has_access('write'):
            return
        valeurs = {
            cle: valeur
            for cle, valeur in self._scan_ia_valeurs_fournisseur(infos).items()
            if not partenaire[cle]
        }
        if not valeurs:
            return
        try:
            with self.env.cr.savepoint():
                partenaire.write(valeurs)
        except ValidationError:
            # Controle de l'IFU (ou du couple IFU / pays) refuse : on complete
            # sans les champs fiscaux plutot que d'abandonner la lecture.
            valeurs = {cle: v for cle, v in valeurs.items() if cle not in ('vat', 'country_id')}
            try:
                with self.env.cr.savepoint():
                    if valeurs:
                        partenaire.write(valeurs)
            except ValidationError:
                valeurs = {}
            if not valeurs:
                return
        libelles = [partenaire._fields[cle].string for cle in valeurs]
        controles.info(self.env._("Fiche fournisseur completee : %s", ", ".join(libelles)))

    def _scan_ia_verifier_banque(self, partenaire, iban, controles):
        banques = partenaire.bank_ids
        if not iban:
            return banques[:1]
        connue = banques.filtered(lambda b: self._scan_ia_normaliser(b.acc_number) == iban)
        if connue:
            return connue[:1]
        if banques:
            controles.erreur(self.env._(
                "Coordonnees bancaires de la facture (%(iban)s) differentes de "
                "celles connues pour ce fournisseur : verifiez aupres de lui "
                "avant tout paiement (risque de fraude au changement de RIB).",
                iban=iban))
        else:
            controles.info(self.env._(
                "Coordonnees bancaires lues (%s) mais non enregistrees sur le "
                "fournisseur existant : ajoutez-les apres verification.", iban))
        return banques[:1]

    # ------------------------------------------------------------------
    # Devise, dates
    # ------------------------------------------------------------------
    def _scan_ia_devise(self, code, company, controles):
        code = (code or '').strip().upper()
        code = DEVISES_ALIAS.get(code, code)
        if not code:
            return company.currency_id
        devise = self.env['res.currency'].with_context(active_test=False).search(
            [('name', '=', code)], limit=1)
        if not devise:
            controles.alerte(self.env._("Devise « %s » inconnue : devise de la societe retenue.", code))
            return company.currency_id
        if not devise.active:
            controles.alerte(self.env._(
                "La devise %s n'est pas active : devise de la societe retenue. "
                "Activez-la puis corrigez le document.", code))
            return company.currency_id
        return devise

    @staticmethod
    def _scan_ia_date(texte):
        if not texte:
            return False
        try:
            return fields.Date.to_date(texte.strip())
        except ValueError:
            return False

    def _scan_ia_controler_date(self, date_facture, controles):
        _ = self.env._
        if not date_facture:
            controles.alerte(_("Date de facture illisible."))
            return
        aujourdhui = fields.Date.context_today(self)
        if date_facture > aujourdhui:
            controles.alerte(_("Date de facture dans le futur : %s.", date_facture))
        elif date_facture < aujourdhui - timedelta(days=365):
            controles.info(_("Facture de plus d'un an (%s).", date_facture))

    # ------------------------------------------------------------------
    # Comptes, taxes, regles
    # ------------------------------------------------------------------
    def _scan_ia_compte_par_code(self, code, company):
        """Compte du plan propose correspondant au code renvoye par l'IA
        (code exact, sinon code plus long ou plus court de la meme racine)."""
        code = re.sub(r'\s', '', code or '')
        if not code:
            return self.env['account.account']
        comptes = self._scan_ia_comptes_candidats(company)
        exact = comptes.filtered(lambda c: c.code == code)
        if exact:
            return exact[:1]
        proches = comptes.filtered(lambda c: c.code.startswith(code) or code.startswith(c.code))
        return proches.sorted(lambda c: abs(len(c.code) - len(code)))[:1]

    def _scan_ia_historique_comptes(self, partenaire, company):
        """Compte nettement dominant sur les factures deja comptabilisees du
        fournisseur, ou compte vide."""
        if not partenaire:
            return self.env['account.account']
        groupes = self.env['account.move.line'].sudo()._read_group(
            domain=[
                ('partner_id', '=', partenaire.id),
                ('company_id', '=', company.id),
                ('parent_state', '=', 'posted'),
                ('move_id.move_type', 'in', ('in_invoice', 'in_refund')),
                ('display_type', '=', 'product'),
            ],
            groupby=['account_id'],
            aggregates=['__count'],
            order='__count desc',
        )
        if not groupes:
            return self.env['account.account']
        # Part calculee sur toutes les lignes du fournisseur, pas sur les
        # seuls comptes les plus frequents.
        total = sum(nombre for _compte, nombre in groupes)
        compte, nombre = groupes[0]
        if nombre >= HISTORIQUE_MIN_OCCURRENCES and nombre / total >= HISTORIQUE_PART_MIN:
            return compte.sudo(False)
        return self.env['account.account']

    def _scan_ia_regle(self, company, type_facture, libelle, partenaire):
        """Regle en service applicable a la ligne : la plus precise (fournisseur,
        puis mot-cle, puis type de depense), puis la premiere de la liste."""
        # parent_of : une succursale applique aussi les regles de sa societe mere.
        regles = self.env['facture.scan.regle'].sudo().search([
            ('company_id', 'parent_of', company.id),
            ('etat', '=', 'validee'),
        ])
        texte = f"{libelle or ''} {partenaire.name or ''}".lower()
        applicables = regles.filtered(lambda r: r._s_applique(type_facture, texte, partenaire))
        if not applicables:
            return regles.browse()
        # regles est trie par sequence : max() garde la premiere a precision egale.
        return max(applicables, key=lambda r: r._precision())

    def _scan_ia_taxe(self, company, taux, nature='tva', immobilisation=False):
        """Taxe d'achat d'Odoo correspondant a un taux imprime sur la facture.

        Departage les taxes de meme taux par leur nature (categorie EDI si le
        module Fichier EDI est installe, sinon libelle « AIB »), et prefere la
        variante « Immo » pour une immobilisation.
        """
        Tax = self.env['account.tax'].sudo()
        if float_is_zero(taux or 0.0, precision_digits=2):
            return Tax
        candidats = Tax.search([
            ('company_id', 'parent_of', company.id),
            ('type_tax_use', '=', 'purchase'),
            ('amount_type', '=', 'percent'),
        ]).filtered(lambda t: float_compare(t.amount, taux, precision_digits=2) == 0)
        if not candidats:
            return Tax
        a_categorie = 'edi_tax_category' in Tax._fields

        def score(taxe):
            nom = (taxe.name or '').lower()
            points = 0
            if a_categorie and taxe.edi_tax_category not in (False, 'none'):
                points += 4 if taxe.edi_tax_category == nature else -4
            est_aib = 'aib' in nom
            if nature == 'aib':
                points += 3 if est_aib else -3
            elif est_aib:
                points -= 3
            est_immo = 'immo' in nom
            if immobilisation:
                points += 2 if est_immo else 0
            elif est_immo:
                points -= 2
            return (points, -taxe.sequence, -taxe.id)

        meilleure = max(candidats, key=score)
        return meilleure.sudo(False)

    @staticmethod
    def _scan_ia_taux_tva_pied(donnees):
        """Taux de TVA distincts imprimes en pied de facture."""
        return sorted({
            round(taxe['taux'], 2) for taxe in donnees.get('taxes') or []
            if taxe.get('nature') == 'tva' and taxe.get('taux')
        })

    @staticmethod
    def _scan_ia_montants_absolus(donnees):
        """Montants d'un avoir en valeur absolue : un avoir imprime souvent des
        montants negatifs, alors qu'Odoo attend un avoir aux montants positifs."""
        for cle in ('montant_ht', 'montant_tva', 'montant_ttc'):
            if donnees.get(cle):
                donnees[cle] = abs(donnees[cle])
        for taxe in donnees.get('taxes') or []:
            for cle in ('base', 'montant'):
                if taxe.get(cle):
                    taxe[cle] = abs(taxe[cle])
        for ligne in donnees.get('lignes') or []:
            for cle in ('quantite', 'prix_unitaire', 'montant_ht'):
                if ligne.get(cle):
                    ligne[cle] = abs(ligne[cle])

    def _scan_ia_tolerance(self, devise, nb_lignes):
        """Ecart admis entre montants calcules et imprimes (arrondis par ligne)."""
        return devise.rounding * max(2, nb_lignes)

    @staticmethod
    def _scan_ia_libelle_type(type_facture):
        return dict(moteur_ia.TYPES_FACTURE).get(type_facture, type_facture or '')

    def _scan_ia_ligne_rapport(self, controles, libelle, montant, compte, origine, taxes):
        controles.lignes.append((
            libelle,
            f"{montant:,.2f}".replace(',', ' '),
            compte.display_name if compte else '-',
            origine,
            ", ".join(taxes.mapped('name')) or '-',
        ))
