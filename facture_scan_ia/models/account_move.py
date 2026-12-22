# -*- coding: utf-8 -*-
import logging

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tools import float_compare, float_is_zero

from .scan_ia_mixin import TYPES_COMPTES_IMMOBILISATION, TYPES_MIME_LISIBLES

_logger = logging.getLogger(__name__)

TYPES_ACHAT = ('in_invoice', 'in_refund', 'in_receipt')

# Priorite du decodeur des factures recues par e-mail : au-dessus de l'OCR
# d'Odoo (10), en dessous des factures electroniques structurees (20).
PRIORITE_DECODEUR_EMAIL = 15


class AccountMove(models.Model):
    _name = 'account.move'
    _inherit = ['account.move', 'scan.ia.mixin']

    scan_ia_dgi_activee = fields.Boolean(related='company_id.scan_ia_verification_dgi')

    # ------------------------------------------------------------------
    # Contrat du mixin
    # ------------------------------------------------------------------
    def _scan_ia_consigne(self):
        return (
            "Ce document est une facture fournisseur (ou un avoir) recue par "
            "la societe destinataire. Extrais-la integralement pour la saisie "
            "de la facture d'achat."
        )

    def _scan_ia_partenaire(self):
        return self.partner_id

    def _scan_ia_dgi_requise(self):
        return self.move_type in TYPES_ACHAT and super()._scan_ia_dgi_requise()

    def _scan_ia_dgi_totaux(self):
        # L'AIB est compris ou non dans le total de la DGI selon qu'il est
        # collecte par le vendeur ou retenu par l'acheteur : les deux sont admis.
        aib = self.direction_sign * sum(
            ligne.amount_currency for ligne in self.line_ids
            if ligne.tax_line_id and self._scan_ia_est_aib(ligne.tax_line_id))
        totaux = [self.amount_total]
        if not self.currency_id.is_zero(aib):
            totaux.append(self.amount_total - aib)
        return totaux

    def _scan_ia_dgi_tolerance(self):
        # Odoo arrondit la TVA ligne par ligne, la machine MECeF par groupe de taxe.
        lignes = self.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
        return self._scan_ia_tolerance(self.currency_id, len(lignes))

    @staticmethod
    def _scan_ia_est_aib(taxe):
        categorie = taxe.edi_tax_category if 'edi_tax_category' in taxe._fields else False
        if categorie and categorie != 'none':
            return categorie == 'aib'
        return 'aib' in (taxe.name or '').lower()

    def _scan_ia_verifier_modifiable(self):
        self.ensure_one()
        if self.move_type not in TYPES_ACHAT:
            raise UserError(self.env._(
                "Le scan IA ne s'applique qu'aux factures et avoirs fournisseurs."))
        if self.state != 'draft':
            raise UserError(self.env._(
                "%s n'est plus en brouillon : remettez-la en brouillon avant de "
                "la scanner a nouveau.", self.display_name))

    def _scan_ia_appliquer(self, donnees, controles):
        self.ensure_one()
        _ = self.env._
        company = self.company_id
        parametres = self._scan_ia_parametres()

        # --- Nature du document -------------------------------------------
        type_document = donnees.get('type_document')
        if type_document == 'avoir' and self.move_type == 'in_invoice' and not self.invoice_line_ids:
            self.move_type = 'in_refund'
            controles.info(_("Le document est un avoir : le brouillon est passe en avoir fournisseur."))
        elif type_document in ('proforma', 'autre'):
            controles.alerte(_(
                "Le document ne semble pas etre une facture definitive (%s).", type_document))
        if type_document == 'avoir' or self.move_type == 'in_refund':
            self._scan_ia_montants_absolus(donnees)

        # --- Fournisseur et en-tete -----------------------------------------
        partenaire, banque = self._scan_ia_fournisseur(
            donnees.get('fournisseur') or {}, company, controles,
            creer=parametres['creer_fournisseur'])
        devise = self._scan_ia_devise(donnees.get('devise'), company, controles)
        date_facture = self._scan_ia_date(donnees.get('date_facture'))
        self._scan_ia_controler_date(date_facture, controles)

        numero = (donnees.get('numero_facture') or '').strip()
        valeurs = {
            'currency_id': devise.id,
            'scan_ia_type_facture': donnees.get('type_facture'),
        }
        if partenaire:
            valeurs['partner_id'] = partenaire.id
        if numero:
            valeurs['ref'] = numero
        else:
            controles.alerte(_("Numero de facture illisible."))
        if date_facture:
            valeurs['invoice_date'] = date_facture
        if donnees.get('reference_commande'):
            valeurs['invoice_origin'] = donnees['reference_commande'].strip()
        self.write(valeurs)
        if banque and 'partner_bank_id' in self._fields:
            self.partner_bank_id = banque
        echeance = self._scan_ia_date(donnees.get('date_echeance'))
        if echeance and not self.invoice_payment_term_id:
            self.invoice_date_due = echeance

        # --- Lignes ---------------------------------------------------------
        lignes_commande = self.invoice_line_ids.filtered(
            lambda l: 'purchase_line_id' in l._fields and l.purchase_line_id)
        if lignes_commande:
            controles.info(_(
                "Lignes issues d'un bon de commande conservees : seuls l'en-tete "
                "et les controles ont ete mis a jour."))
        else:
            valeurs_lignes = self._scan_ia_lignes(donnees, partenaire, controles)
            commandes = [Command.delete(ligne.id) for ligne in self.invoice_line_ids]
            commandes += [Command.create(v) for v in valeurs_lignes]
            self.write({'invoice_line_ids': commandes})

        # --- Controles ------------------------------------------------------
        self._scan_ia_controler_totaux(donnees, controles)
        self._scan_ia_controler_fiscal(donnees, controles)
        self._scan_ia_controler_doublon(controles)
        if donnees.get('lisibilite') == 'faible':
            controles.alerte(_("Document peu lisible : verifiez chaque montant."))
        if (donnees.get('remarques') or '').strip():
            controles.info(_("Remarque de l'IA : %s", donnees['remarques'].strip()))
        self.write(self._scan_ia_valeurs_creation())

    # ------------------------------------------------------------------
    # Lignes de facture
    # ------------------------------------------------------------------
    def _scan_ia_lignes(self, donnees, partenaire, controles):
        """Valeurs des lignes de facture : compte, taxes et prix unitaire coherents
        avec le mode de calcul (taxes incluses ou non) des taxes Odoo retenues."""
        _ = self.env._
        company = self.company_id
        type_facture = donnees.get('type_facture')
        lignes = [l for l in donnees.get('lignes') or [] if l.get('libelle') or l.get('montant_ht')]
        lignes_ttc = bool(donnees.get('montants_lignes_ttc'))
        taux_pied = self._scan_ia_taux_tva_pied(donnees)

        if not lignes:
            lignes = [self._scan_ia_ligne_unique(donnees, taux_pied)]
            controles.info(_("Aucun detail de ligne lisible : une ligne unique a ete creee."))

        # TVA portee seulement en pied de facture : on la reporte sur les lignes.
        if len(taux_pied) == 1 and not any(l.get('taux_tva') for l in lignes):
            for ligne in lignes:
                ligne['taux_tva'] = taux_pied[0]
            controles.info(_("TVA %s %% du pied de facture appliquee a toutes les lignes.", taux_pied[0]))

        # AIB imprime sur la facture : taxe appliquee a toutes les lignes.
        taxe_aib = self.env['account.tax']
        for taxe in donnees.get('taxes') or []:
            if taxe.get('nature') == 'aib' and taxe.get('montant'):
                taxe_aib = self._scan_ia_taxe(company, taxe.get('taux'), 'aib')
                if taxe_aib:
                    controles.ok(_("AIB %(taux)s %% reconnu : taxe « %(taxe)s ».",
                                   taux=taxe.get('taux'), taxe=taxe_aib.name))
                else:
                    controles.alerte(_(
                        "AIB %s %% imprime sur la facture mais aucune taxe d'achat "
                        "AIB de ce taux n'existe dans Odoo : creez-la ou ajoutez "
                        "l'AIB a la main.", taxe.get('taux')))
                break

        historique = self._scan_ia_historique_comptes(partenaire, company)
        position = self.fiscal_position_id
        taux_signales = set()
        valeurs = []
        for ligne in lignes:
            libelle = (ligne.get('libelle') or '').strip() or self._scan_ia_libelle_type(type_facture)
            regle = self._scan_ia_regle(company, type_facture, libelle, partenaire)
            compte, origine = self._scan_ia_choisir_compte(ligne, regle, historique)

            taux = ligne.get('taux_tva') or 0.0
            if regle and (regle.tax_ids or regle.sans_taxes):
                taxes = regle.tax_ids
            else:
                immobilisation = compte.account_type in TYPES_COMPTES_IMMOBILISATION
                taxes = self._scan_ia_taxe(company, taux, 'tva', immobilisation)
                if taux and not taxes and taux not in taux_signales:
                    taux_signales.add(taux)
                    controles.alerte(_(
                        "TVA %s %% imprimee mais aucune taxe d'achat de ce taux "
                        "dans Odoo.", taux))
                taxes |= taxe_aib
            if position:
                taxes = position.map_tax(taxes)

            quantite = ligne.get('quantite') or 1.0
            montant_lu = ligne.get('montant_ht') or 0.0
            prix = ligne.get('prix_unitaire') or 0.0
            remise = ligne.get('remise_pct') or 0.0
            if not prix and montant_lu:
                # Le montant de la ligne est deja net de remise.
                prix = montant_lu / quantite
                remise = 0.0
            prix_ttc = ligne.get('_ttc', lignes_ttc)
            prix_unitaire = self._scan_ia_prix_unitaire(prix, taux, prix_ttc, taxes)

            valeurs.append({
                'name': libelle,
                'quantity': quantite,
                'price_unit': prix_unitaire,
                'discount': remise,
                'account_id': compte.id if compte else False,
                'tax_ids': [Command.set(taxes.ids)],
                'scan_ia_compte_propose_id': compte.id if compte else False,
                'scan_ia_taxe_proposee_ids': [Command.set(taxes.ids)],
            })
            # Montant HT affiche dans le rapport (les montants lus peuvent etre TTC).
            montant_rapport = montant_lu or quantite * prix * (1 - remise / 100.0)
            if prix_ttc:
                montant_rapport /= 1 + taux / 100.0
            self._scan_ia_ligne_rapport(controles, libelle, montant_rapport, compte, origine, taxes)
        return valeurs

    def _scan_ia_ligne_unique(self, donnees, taux_pied):
        montant_ht = donnees.get('montant_ht') or 0.0
        ttc = not montant_ht
        montant = montant_ht or donnees.get('montant_ttc') or 0.0
        return {
            'libelle': donnees.get('description_courte') or self._scan_ia_libelle_type(donnees.get('type_facture')),
            'quantite': 1.0,
            'prix_unitaire': montant,
            'remise_pct': 0.0,
            'montant_ht': montant_ht,
            'taux_tva': taux_pied[0] if len(taux_pied) == 1 else 0.0,
            'compte_propose': '',
            'categorie_depense': '',
            '_ttc': ttc,
        }

    def _scan_ia_choisir_compte(self, ligne, regle, historique):
        """Compte de la ligne, par ordre de priorite : regle, historique du
        fournisseur, proposition de l'IA, compte par defaut du journal."""
        _ = self.env._
        if regle and regle.account_id:
            return regle.account_id, _("Regle « %s »", regle.display_name)
        if historique:
            return historique, _("Historique du fournisseur")
        compte = self._scan_ia_compte_par_code(ligne.get('compte_propose'), self.company_id)
        if compte:
            return compte, _("Proposition de l'IA")
        compte = self.journal_id.default_account_id
        return compte, _("Compte par defaut du journal")

    @staticmethod
    def _scan_ia_prix_unitaire(prix, taux_tva, prix_ttc, taxes):
        """Convertit le prix lu (HT ou TTC) dans la convention des taxes Odoo :
        une taxe « prix inclus » attend un prix unitaire TTC."""
        taux_inclus = sum(
            taxe.amount for taxe in taxes
            if taxe.price_include and taxe.amount_type == 'percent')
        if prix_ttc and float_compare(taux_inclus, taux_tva, precision_digits=2) == 0:
            return prix
        prix_ht = prix / (1 + taux_tva / 100.0) if prix_ttc else prix
        return prix_ht * (1 + taux_inclus / 100.0)

    # ------------------------------------------------------------------
    # Controles
    # ------------------------------------------------------------------
    def _scan_ia_controler_totaux(self, donnees, controles):
        _ = self.env._
        devise = self.currency_id
        tolerance = self._scan_ia_tolerance(devise, len(self.invoice_line_ids))
        comparaisons = [
            (_("Total HT"), donnees.get('montant_ht'), self.amount_untaxed),
            (_("Total des taxes"), (donnees.get('montant_ttc') or 0.0) - (donnees.get('montant_ht') or 0.0)
             if donnees.get('montant_ht') and donnees.get('montant_ttc') else 0.0, self.amount_tax),
            (_("Net a payer TTC"), donnees.get('montant_ttc'), self.amount_total),
        ]
        for libelle, imprime, calcule in comparaisons:
            if not imprime:
                continue
            ecart = calcule - imprime
            if abs(ecart) <= tolerance:
                controles.ok(_("%(libelle)s conforme a la facture : %(montant)s.",
                               libelle=libelle, montant=devise.format(imprime)))
            else:
                controles.erreur(_(
                    "%(libelle)s : %(calcule)s dans Odoo contre %(imprime)s sur la "
                    "facture (ecart %(ecart)s).",
                    libelle=libelle, calcule=devise.format(calcule),
                    imprime=devise.format(imprime), ecart=devise.format(ecart)))
        for taxe in donnees.get('taxes') or []:
            if taxe.get('nature') in ('timbre', 'autre') and taxe.get('montant'):
                controles.alerte(_(
                    "« %(libelle)s » (%(montant)s) imprime sur la facture n'est pas "
                    "repris automatiquement : ajoutez une ligne si necessaire.",
                    libelle=taxe.get('libelle') or taxe.get('nature'),
                    montant=devise.format(taxe['montant'])))

    def _scan_ia_controler_fiscal(self, donnees, controles):
        _ = self.env._
        fournisseur = donnees.get('fournisseur') or {}
        if not (fournisseur.get('ifu') or '').strip():
            controles.alerte(_("Identifiant fiscal (IFU) du fournisseur absent de la facture."))
        tva = donnees.get('montant_tva') or 0.0
        if self.company_id.country_id.code == 'BJ' and not float_is_zero(tva, precision_digits=2) \
                and not (donnees.get('code_mecef') or '').strip():
            controles.alerte(_(
                "Aucun code MECeF lu : si la facture n'est pas normalisee, la TVA "
                "n'est pas deductible."))
        elif (donnees.get('code_mecef') or '').strip():
            controles.ok(_("Facture normalisee : code MECeF %s.", donnees['code_mecef'].strip()))

    def _scan_ia_controler_doublon(self, controles):
        if not (self.partner_id and self.ref):
            return
        doublons = self.search([
            ('id', '!=', self.id),
            ('company_id', '=', self.company_id.id),
            ('move_type', 'in', TYPES_ACHAT),
            ('commercial_partner_id', '=', self.partner_id.commercial_partner_id.id),
            ('ref', '=ilike', self.ref),
            ('state', '!=', 'cancel'),
        ], limit=3)
        if doublons:
            controles.erreur(self.env._(
                "Doublon probable : meme fournisseur et meme numero que %s.",
                ", ".join(doublons.mapped('display_name'))))

    # ------------------------------------------------------------------
    # Apprentissage des corrections
    # ------------------------------------------------------------------
    def _post(self, soft=True):
        # Factures normalisees : la DGI doit les avoir confirmees (ou un
        # responsable l'avoir autorise). Comme dans super(), une facture datee
        # dans le futur n'est pas validee maintenant : elle n'est pas controlee.
        a_valider = self.filtered(lambda m: m.move_type in TYPES_ACHAT)
        if soft:
            aujourdhui = fields.Date.context_today(self)
            a_valider = a_valider.filtered(lambda m: not m.date or m.date <= aujourdhui)
        a_valider._scan_ia_dgi_exiger(self.env._("La validation"))
        postees = super()._post(soft=soft)
        for facture in postees:
            if not (facture.scan_ia_state and facture.move_type in TYPES_ACHAT
                    and facture.company_id.scan_ia_apprentissage):
                continue
            # L'apprentissage ne doit jamais empecher la validation.
            try:
                with self.env.cr.savepoint():
                    facture._scan_ia_apprendre()
            except ValidationError as err:
                _logger.info("Apprentissage du scan IA ignore sur %s : %s", facture.display_name, err)
            except Exception:  # noqa: BLE001
                _logger.exception("Apprentissage du scan IA impossible sur %s", facture.display_name)
        return postees

    def _scan_ia_apprendre(self):
        """Compare l'imputation validee a celle proposee par le scan et propose
        une regle pour chaque correction (a valider par le comptable).

        Si toutes les lignes scannees finissent sur la meme imputation, la
        regle porte sur le fournisseur seul ; sinon une regle par ligne
        corrigee, avec son libelle comme mot-cle.
        """
        self.ensure_one()
        fournisseur = self.partner_id.commercial_partner_id
        lignes = self.invoice_line_ids.filtered(
            lambda l: l.display_type == 'product' and l.scan_ia_compte_propose_id)
        corrigees = lignes.filtered(
            lambda l: l.account_id != l.scan_ia_compte_propose_id
            or l.tax_ids != l.scan_ia_taxe_proposee_ids)
        if not (fournisseur and corrigees):
            return

        def imputation(lignes_corrigees, compte, taxes):
            """Ne retient que ce que le comptable a effectivement corrige :
            (compte, taxes, sans_taxes). Des taxes toutes retirees (facture non
            normalisee, par exemple) donnent une regle « sans taxes »."""
            compte_corrige = any(l.account_id != l.scan_ia_compte_propose_id for l in lignes_corrigees)
            taxes_corrigees = any(l.tax_ids != l.scan_ia_taxe_proposee_ids for l in lignes_corrigees)
            return (
                compte if compte_corrige else compte.browse(),
                taxes if taxes_corrigees else taxes.browse(),
                taxes_corrigees and not taxes,
            )

        finales = {(ligne.account_id, ligne.tax_ids) for ligne in lignes}
        if len(finales) == 1:
            compte, taxes = next(iter(finales))
            propositions = [(False, *imputation(corrigees, compte, taxes))]
        else:
            propositions = []
            for ligne in corrigees:
                mot_cle = (ligne.name or '').strip()[:60].strip()
                if mot_cle:
                    propositions.append((mot_cle, *imputation(ligne, ligne.account_id, ligne.tax_ids)))

        Regle = self.env['facture.scan.regle'].sudo()
        nouvelles = Regle
        deja_vues = set()
        for mot_cle, compte, taxes, sans_taxes in propositions:
            # Deux lignes de meme libelle corrigees pareil : une seule proposition.
            cle = ((mot_cle or '').lower(), compte.id, frozenset(taxes.ids), sans_taxes)
            if cle in deja_vues:
                continue
            deja_vues.add(cle)
            nouvelles |= Regle._proposer(self, fournisseur, mot_cle, compte, taxes, sans_taxes)
        if nouvelles:
            self.message_post(body=Markup(
                '<p>%s <a href="/odoo/action-facture_scan_ia.action_facture_scan_regle">%s</a></p>'
            ) % (
                self.env._("Le scan IA a note vos corrections : %s regle(s) proposee(s).", len(nouvelles)),
                self.env._("Voir les regles a valider"),
            ))

    # ------------------------------------------------------------------
    # Reception par e-mail
    # ------------------------------------------------------------------
    def _extend_with_attachments(self, files_data, new=False):
        """Facture recue sur l'adresse e-mail d'un journal d'achat : le PDF est
        confie au scan IA plutot qu'a l'OCR d'Odoo.

        A ce stade, Odoo a deja choisi un decodeur pour chaque fichier (au
        moment de repartir les pieces jointes de l'e-mail en factures). Le
        scan IA remplace ce choix lorsqu'il n'y en a pas ou qu'il est moins
        prioritaire : il passe devant l'OCR d'Odoo (10) mais derriere les
        factures electroniques structurees (UBL / Factur-X, 20), qui restent
        lues par Odoo. Surcharger `_get_edi_decoder` ne suffirait pas : celui
        de l'OCR ne rappelle pas les autres.
        """
        if self._scan_ia_email_applicable():
            for file_data in files_data:
                decodeur = file_data.get('decoder_info')
                if (not decodeur or decodeur.get('priority', 0) < PRIORITE_DECODEUR_EMAIL) \
                        and file_data.get('attachment') \
                        and (file_data.get('mimetype') or '').lower() in TYPES_MIME_LISIBLES:
                    file_data['decoder_info'] = {
                        'decoder': self._scan_ia_import_email,
                        'priority': PRIORITE_DECODEUR_EMAIL,
                    }
        return super()._extend_with_attachments(files_data, new=new)

    def _scan_ia_email_applicable(self):
        self.ensure_one()
        return bool(
            self.env.context.get('from_alias')
            and self.move_type in TYPES_ACHAT
            and self.state == 'draft'
            and self.company_id.scan_ia_email_factures
        )

    @api.model
    def _scan_ia_import_email(self, invoice, file_data, new=False):
        """Decodeur : la lecture elle-meme se fait en tache de fond, pour ne
        pas retenir la reception des e-mails pendant l'appel a l'IA."""
        if invoice.invoice_line_ids:
            return invoice._reason_cannot_decode_has_invoice_lines()
        invoice._message_set_main_attachment_id(file_data['attachment'], force=True, filter_xml=False)
        invoice.write(invoice._scan_ia_valeurs_creation())
        invoice._scan_ia_planifier()
        return None

    # ------------------------------------------------------------------
    # Cycle de vie
    # ------------------------------------------------------------------
    def _scan_ia_creer_depuis_pieces(self, pieces, move_type='in_invoice', journal=None):
        """Cree un brouillon par fichier, rattache le fichier et lance la lecture."""
        factures = self._scan_ia_creer_brouillons(pieces, move_type, journal)
        factures._scan_ia_traiter()
        return factures

    @api.model
    def _scan_ia_creer_brouillons(self, pieces, move_type='in_invoice', journal=None, message=None):
        """Un brouillon par fichier, chacun rattache a son fichier, sans lecture."""
        valeurs = dict(self._scan_ia_valeurs_creation(), move_type=move_type)
        if journal:
            valeurs['journal_id'] = journal.id
        factures = self.browse()
        for piece in pieces:
            facture = self.with_context(default_move_type=move_type).create(dict(valeurs))
            facture._scan_ia_attacher(piece, message)
            factures |= facture
        return factures

    def _scan_ia_creer_semblable(self, piece, message):
        self.ensure_one()
        return self.browse().with_company(self.company_id)._scan_ia_creer_brouillons(
            piece, self.move_type, self.journal_id, message)

    def _scan_ia_action_ouvrir(self):
        """Action qui ouvre les factures creees (formulaire s'il n'y en a qu'une)."""
        action = {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'name': self.env._("Factures scannees"),
            'domain': [('id', 'in', self.ids)],
            'context': {'default_move_type': self[:1].move_type or 'in_invoice'},
            'views': [(False, 'list'), (False, 'form')],
        }
        if len(self) == 1:
            action.update(views=[(False, 'form')], res_id=self.id)
        return action
