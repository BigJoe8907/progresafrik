# -*- coding: utf-8 -*-
"""Verification des factures normalisees aupres de la DGI (Benin).

Partie du mixin du scan IA commune aux factures fournisseurs et aux notes de
frais. Le code MECeF/DGI et le NIM lus sur le document sont verifies sur la
plateforme SyGMEF ; la facture enregistree a la DGI est comparee au document
(total, IFU du fournisseur, IFU de l'acheteur). Tant que la DGI n'a pas
confirme la facture, elle ne peut pas etre validee (note de frais : approuvee),
sauf derogation accordee par un responsable.

Chaque modele declare `scan_ia_dgi_activee` (le mixin n'a pas de societe).
"""
import logging

from markupsafe import Markup

from odoo import fields, models
from odoo.exceptions import AccessError, UserError

from . import dgi_sygmef

_logger = logging.getLogger(__name__)

ETATS_DGI = [
    ('confirmee', "Confirmee par la DGI"),
    ('ecart', "Trouvee a la DGI, avec ecart"),
    ('introuvable', "Introuvable a la DGI"),
    ('code_invalide', "Code MECeF incomplet"),
    ('nim_manquant', "NIM manquant"),
    ('indisponible', "DGI injoignable"),
    ('derogation', "Validee sans confirmation"),
]
# Etats ou la facture a ete trouvee : les donnees de la DGI sont enregistrees.
ETATS_TROUVEE = ('confirmee', 'ecart')
DEVISE_DGI = 'XOF'
# Au-dela, les verifications a refaire ne le sont pas a la validation (une
# requete a la DGI par document) : bouton « Verifier a la DGI ».
VERIFICATIONS_A_LA_VALIDATION_MAX = 10


class ScanIaMixin(models.AbstractModel):
    _inherit = 'scan.ia.mixin'

    scan_ia_mecef_code = fields.Char(
        string="Code MECeF/DGI", copy=False,
        help="Code de securite de la facture normalisee, imprime sous le QR "
             "code (6 groupes de 4 caracteres). Lu par le scan IA.")
    scan_ia_mecef_nim = fields.Char(
        string="NIM", copy=False,
        help="Numero de la machine (MECeF ou e-MCF) qui a emis la facture, "
             "imprime pres du code : EM01234567.")
    scan_ia_dgi_etat = fields.Selection(
        ETATS_DGI, string="Verification DGI", copy=False, readonly=True,
        help="Resultat de la verification sur la plateforme SyGMEF de la DGI. "
             "Vide : pas encore verifiee.")
    scan_ia_dgi_date = fields.Datetime(string="Verifiee le", copy=False, readonly=True)
    scan_ia_dgi_resultat = fields.Text(string="Reponse de la DGI", copy=False, readonly=True)
    scan_ia_dgi_total = fields.Float(string="Total selon la DGI", copy=False, readonly=True)
    scan_ia_dgi_total_lu = fields.Boolean(copy=False, readonly=True)
    scan_ia_dgi_ifu_vendeur = fields.Char(string="IFU du vendeur selon la DGI", copy=False, readonly=True)
    scan_ia_dgi_ifu_acheteur = fields.Char(string="IFU de l'acheteur selon la DGI", copy=False, readonly=True)
    # Code et NIM effectivement verifies : une verification ne vaut que pour eux.
    scan_ia_dgi_cle = fields.Char(copy=False, readonly=True)
    scan_ia_dgi_derogation_uid = fields.Many2one(
        'res.users', string="Derogation accordee par", copy=False, readonly=True)
    # Recalcule a chaque lecture : le document a pu changer depuis la verification.
    scan_ia_dgi_ecarts = fields.Text(
        string="Ecarts avec la DGI", compute='_compute_scan_ia_dgi_ecarts')

    def _compute_scan_ia_dgi_ecarts(self):
        for record in self:
            ecarts = record._scan_ia_dgi_a_jour() and record._scan_ia_dgi_ecarts_enregistres()
            record.scan_ia_dgi_ecarts = "\n".join(ecarts) if ecarts else False

    # ------------------------------------------------------------------
    # A preciser par chaque modele
    # ------------------------------------------------------------------
    def _scan_ia_dgi_requise(self):
        """La validation de ce document attend-elle la confirmation de la DGI ?"""
        self.ensure_one()
        return bool(self.company_id.scan_ia_verification_dgi and self.scan_ia_mecef_code)

    def _scan_ia_dgi_totaux(self):
        """Totaux du document admis face au total de la DGI, le premier etant
        le total affiche."""
        raise NotImplementedError

    def _scan_ia_dgi_tolerance(self):
        """Ecart admis avec le total de la DGI (arrondis de la TVA par ligne)."""
        return self._scan_ia_tolerance(self.currency_id, 1)

    def _scan_ia_dgi_peut_deroger(self):
        return self.env.user.has_group('account.group_account_manager')

    # ------------------------------------------------------------------
    # Ecriture
    # ------------------------------------------------------------------
    def write(self, vals):
        # Code ou NIM corrige : l'ancienne verification (ou derogation) ne vaut plus.
        if ('scan_ia_mecef_code' in vals or 'scan_ia_mecef_nim' in vals) \
                and 'scan_ia_dgi_etat' not in vals:
            vals = dict(vals, scan_ia_dgi_etat=False, scan_ia_dgi_derogation_uid=False)
        return super().write(vals)

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------
    def _scan_ia_dgi_cle_courante(self):
        return "%s;%s" % (dgi_sygmef.normaliser_code(self.scan_ia_mecef_code),
                          dgi_sygmef.normaliser_nim(self.scan_ia_mecef_nim))

    def _scan_ia_dgi_a_jour(self):
        """La facture a ete trouvee a la DGI avec le code et le NIM actuels."""
        return self.scan_ia_dgi_etat in ETATS_TROUVEE \
            and self.scan_ia_dgi_cle == self._scan_ia_dgi_cle_courante()

    def _scan_ia_verifier_dgi(self):
        """Interroge la plateforme de la DGI et enregistre le resultat.

        Ne leve jamais d'erreur : une plateforme injoignable donne l'etat
        « DGI injoignable ».
        """
        self.ensure_one()
        _ = self.env._
        code = dgi_sygmef.normaliser_code(self.scan_ia_mecef_code)
        nim = dgi_sygmef.normaliser_nim(self.scan_ia_mecef_nim)
        valeurs = {
            'scan_ia_dgi_date': fields.Datetime.now(),
            'scan_ia_dgi_derogation_uid': False,
            'scan_ia_dgi_total': 0.0,
            'scan_ia_dgi_total_lu': False,
            'scan_ia_dgi_ifu_vendeur': False,
            'scan_ia_dgi_ifu_acheteur': False,
        }
        if len(code) != dgi_sygmef.LONGUEUR_CODE:
            valeurs.update({
                'scan_ia_dgi_etat': 'code_invalide',
                'scan_ia_dgi_resultat': _(
                    "Code MECeF incomplet : %(nombre)s caracteres au lieu de %(attendu)s. "
                    "Corrigez-le d'apres la facture.",
                    nombre=len(code), attendu=dgi_sygmef.LONGUEUR_CODE),
            })
        else:
            resultat = erreur = None
            try:
                resultat = dgi_sygmef.verifier(code, nim)
            except dgi_sygmef.FormulaireRenvoye:
                # La DGI a refuse la saisie : sans NIM, c'est lui qui manque.
                if not nim:
                    valeurs.update({
                        'scan_ia_dgi_etat': 'nim_manquant',
                        'scan_ia_dgi_resultat': _(
                            "La DGI n'a pas accepte la verification sans NIM : saisissez le "
                            "NIM imprime sur la facture (MECeF NIM, ex. EM01234567)."),
                    })
                else:
                    valeurs.update({
                        'scan_ia_dgi_etat': 'introuvable',
                        'scan_ia_dgi_resultat': _(
                            "La DGI a refuse le code %(code)s ou le NIM %(nim)s : verifiez-les "
                            "d'apres la facture.", code=dgi_sygmef.code_affiche(code), nim=nim),
                    })
            except dgi_sygmef.ReponseInattendue as err:
                erreur = err
            except dgi_sygmef.ServiceIndisponible as err:
                erreur = err
            except Exception as err:  # noqa: BLE001 - la verification ne doit rien casser
                _logger.exception("Verification DGI impossible pour %s", self.display_name)
                erreur = err
            if 'scan_ia_dgi_etat' in valeurs:
                pass
            elif erreur is not None:
                valeurs.update({
                    'scan_ia_dgi_etat': 'indisponible',
                    'scan_ia_dgi_resultat': _("Plateforme SyGMEF injoignable : %s", erreur),
                })
            elif not resultat.get('trouvee'):
                valeurs.update({
                    'scan_ia_dgi_etat': 'introuvable',
                    'scan_ia_dgi_resultat': _(
                        "Facture non trouvee sur la plateforme de la DGI (code %(code)s, NIM %(nim)s).",
                        code=dgi_sygmef.code_affiche(code), nim=nim or _("non saisi")),
                })
            else:
                if not nim and resultat.get('nim'):
                    # Trouvee sur le code seul : le NIM vient de la DGI.
                    nim = dgi_sygmef.normaliser_nim(resultat['nim'])
                    valeurs['scan_ia_mecef_nim'] = nim
                total = resultat.get('total')
                donnees_dgi = {
                    'total': abs(total) if total is not None else None,
                    'ifu_vendeur': resultat.get('ifu_vendeur'),
                    'ifu_acheteur': resultat.get('ifu_acheteur'),
                }
                valeurs.update({
                    'scan_ia_dgi_etat': 'ecart' if self._scan_ia_dgi_ecarts(donnees_dgi) else 'confirmee',
                    'scan_ia_dgi_resultat': self._scan_ia_dgi_resume(resultat),
                    'scan_ia_dgi_total': donnees_dgi['total'] or 0.0,
                    'scan_ia_dgi_total_lu': total is not None,
                    'scan_ia_dgi_ifu_vendeur': resultat.get('ifu_vendeur') or False,
                    'scan_ia_dgi_ifu_acheteur': resultat.get('ifu_acheteur') or False,
                })
        valeurs['scan_ia_dgi_cle'] = "%s;%s" % (code, nim)
        # sudo : le resultat vient de la DGI ; l'approbateur d'une note de frais
        # n'a pas forcement le droit d'ecrire sur le document.
        self.sudo().write(valeurs)
        return self.scan_ia_dgi_etat

    def _scan_ia_dgi_resume(self, resultat):
        _ = self.env._
        lignes = [_("Vendeur : %(nom)s (IFU %(ifu)s)",
                    nom=resultat.get('nom_vendeur') or '?', ifu=resultat.get('ifu_vendeur') or '?')]
        if resultat.get('ifu_acheteur') or resultat.get('nom_acheteur'):
            lignes.append(_("Acheteur : %(nom)s (IFU %(ifu)s)",
                            nom=resultat.get('nom_acheteur') or '?',
                            ifu=resultat.get('ifu_acheteur') or '?'))
        else:
            lignes.append(_("Acheteur : non indique sur la facture"))
        if resultat.get('total') is not None:
            lignes.append(_("Total : %s F CFA", self._scan_ia_dgi_montant(resultat['total'])))
        else:
            lignes.append(_("Total : non lu sur la reponse de la DGI"))
        lignes.append(_("Machine : NIM %(nim)s, compteurs %(compteurs)s, emise le %(heure)s",
                        nim=resultat.get('nim') or '?', compteurs=resultat.get('compteurs') or '?',
                        heure=resultat.get('heure') or '?'))
        return "\n".join(lignes)

    @staticmethod
    def _scan_ia_dgi_montant(montant):
        return f"{montant:,.0f}".replace(',', '\u00a0')

    def _scan_ia_dgi_ecarts(self, dgi):
        """Differences entre la facture enregistree a la DGI et le document.

        :param dict dgi: total (None s'il n'a pas ete lu), ifu_vendeur,
            ifu_acheteur selon la DGI
        :return: liste de textes, vide si tout concorde
        """
        _ = self.env._
        ecarts = []
        devise = self.currency_id
        # La DGI donne les montants en F CFA : le total n'est compare que pour
        # un document dans cette devise.
        if devise.name == DEVISE_DGI:
            totaux = self._scan_ia_dgi_totaux()
            if dgi.get('total') is None:
                ecarts.append(_("total non lu sur la reponse de la DGI"))
            elif not any(abs(total - dgi['total']) <= self._scan_ia_dgi_tolerance() for total in totaux):
                ecarts.append(_(
                    "total de %(dgi)s F CFA a la DGI contre %(document)s sur le document",
                    dgi=self._scan_ia_dgi_montant(dgi['total']),
                    document=self._scan_ia_dgi_montant(totaux[0])))
        fournisseur = self._scan_ia_partenaire().commercial_partner_id
        ifu_fournisseur = dgi_sygmef.chiffres(fournisseur.vat)
        ifu_vendeur = dgi_sygmef.chiffres(dgi.get('ifu_vendeur'))
        if ifu_fournisseur and ifu_vendeur and ifu_fournisseur != ifu_vendeur:
            ecarts.append(_(
                "vendeur d'IFU %(dgi)s a la DGI, mais le fournisseur %(nom)s a l'IFU %(odoo)s",
                dgi=ifu_vendeur, nom=fournisseur.name, odoo=ifu_fournisseur))
        ifu_societe = dgi_sygmef.chiffres(self.company_id.vat)
        ifu_acheteur = dgi_sygmef.chiffres(dgi.get('ifu_acheteur'))
        if ifu_societe and ifu_acheteur and ifu_societe != ifu_acheteur:
            ecarts.append(_(
                "facture emise pour l'acheteur d'IFU %(dgi)s, et non pour %(societe)s (IFU %(odoo)s)",
                dgi=ifu_acheteur, societe=self.company_id.name, odoo=ifu_societe))
        return ecarts

    def _scan_ia_dgi_non_compares(self):
        """Points que la DGI n'a pas permis de controler, a signaler."""
        _ = self.env._
        points = []
        if self.currency_id.name != DEVISE_DGI:
            points.append(_("total (document en %s)", self.currency_id.name))
        fournisseur = self._scan_ia_partenaire().commercial_partner_id
        if not dgi_sygmef.chiffres(fournisseur.vat):
            points.append(_("IFU du fournisseur (absent de sa fiche)"))
        if not dgi_sygmef.chiffres(self.scan_ia_dgi_ifu_acheteur):
            points.append(_("acheteur (facture sans IFU acheteur)"))
        elif not dgi_sygmef.chiffres(self.company_id.vat):
            points.append(_("acheteur (IFU de la societe non renseigne)"))
        return points

    def _scan_ia_dgi_ecarts_enregistres(self):
        """Ecarts recalcules d'apres la derniere reponse de la DGI : le document
        a pu changer depuis."""
        return self._scan_ia_dgi_ecarts({
            'total': self.scan_ia_dgi_total if self.scan_ia_dgi_total_lu else None,
            'ifu_vendeur': self.scan_ia_dgi_ifu_vendeur,
            'ifu_acheteur': self.scan_ia_dgi_ifu_acheteur,
        })

    # ------------------------------------------------------------------
    # Scan
    # ------------------------------------------------------------------
    def _scan_ia_controler_dgi(self, donnees, controles):
        """Reporte le code MECeF et le NIM lus, puis verifie la facture a la DGI."""
        code = dgi_sygmef.normaliser_code(donnees.get('code_mecef'))
        nim = dgi_sygmef.normaliser_nim(donnees.get('nim_mecef'))
        self.write({
            'scan_ia_mecef_code': dgi_sygmef.code_affiche(code) if code else False,
            'scan_ia_mecef_nim': nim or False,
            'scan_ia_dgi_etat': False,
            'scan_ia_dgi_date': False,
            'scan_ia_dgi_resultat': False,
            'scan_ia_dgi_cle': False,
            'scan_ia_dgi_derogation_uid': False,
        })
        if not self._scan_ia_dgi_requise():
            return
        self._scan_ia_verifier_dgi()
        self._scan_ia_dgi_rapport(controles)

    def _scan_ia_dgi_rapport(self, controles):
        """Ligne du rapport du scan pour le resultat de la verification."""
        _ = self.env._
        etat = self.scan_ia_dgi_etat
        detail = (self.scan_ia_dgi_resultat or '').replace("\n", " ; ")
        if etat == 'confirmee':
            message = _("Facture confirmee par la DGI (plateforme SyGMEF). %s.", detail)
            non_compares = self._scan_ia_dgi_non_compares()
            if non_compares:
                message += " " + _("Non compare(s) : %s.", ", ".join(non_compares))
            controles.ok(message)
        elif etat == 'ecart':
            controles.erreur(_(
                "Facture trouvee a la DGI, mais : %s. Validation bloquee tant que "
                "l'ecart n'est pas corrige.", "; ".join(self._scan_ia_dgi_ecarts_enregistres())))
        elif etat == 'introuvable':
            controles.erreur(_(
                "%s Verifiez le code et le NIM lus : si la DGI ne connait pas cette "
                "facture, elle n'est pas authentique. Validation bloquee.", detail))
        elif etat in ('code_invalide', 'nim_manquant'):
            controles.erreur(_("%s Validation bloquee.", detail))
        elif etat == 'indisponible':
            controles.alerte(_(
                "Plateforme de la DGI injoignable : la verification sera refaite a "
                "la validation, ou avec le bouton « Verifier a la DGI »."))

    # ------------------------------------------------------------------
    # Blocage
    # ------------------------------------------------------------------
    def _scan_ia_dgi_bloquants(self, verifier=True):
        """Documents que la DGI n'a pas confirmes, avec la raison.

        Une verification qui n'est plus a jour (code ou NIM corrige, DGI
        injoignable, facture introuvable) est refaite, pour un nombre limite de
        documents ; une facture trouvee est comparee a nouveau au document, qui
        a pu changer depuis (sans appel a la DGI).

        :param bool verifier: refaire les verifications qui ne sont plus a jour
            (sinon ces documents sont bloques sans appel a la DGI)
        """
        _ = self.env._
        libelles = dict(self._fields['scan_ia_dgi_etat']._description_selection(self.env))
        concernes = self.filtered(
            lambda r: r._scan_ia_dgi_requise() and r.scan_ia_dgi_etat != 'derogation')
        a_refaire = concernes.filtered(lambda r: not r._scan_ia_dgi_a_jour())
        refaire = verifier and len(a_refaire) <= VERIFICATIONS_A_LA_VALIDATION_MAX
        bloques = []
        for record in concernes:
            if record in a_refaire:
                if not refaire:
                    bloques.append((record, _(
                        "verification a refaire (« Verifier a la DGI »)")))
                    continue
                record._scan_ia_verifier_dgi()
            if record._scan_ia_dgi_a_jour():
                ecarts = record._scan_ia_dgi_ecarts_enregistres()
                if not ecarts:
                    if record.scan_ia_dgi_etat != 'confirmee':
                        record.sudo().scan_ia_dgi_etat = 'confirmee'
                    continue
                raison = _("ecart avec la DGI : %s", "; ".join(ecarts))
            else:
                raison = "%s. %s" % (libelles.get(record.scan_ia_dgi_etat, ''),
                                     record.scan_ia_dgi_resultat or '')
            bloques.append((record, raison.strip()))
        return bloques

    def _scan_ia_dgi_exiger(self, operation):
        """Leve une UserError si un document attend encore la confirmation de
        la DGI.

        :param str operation: « La validation », « L'approbation »...
        """
        bloques = self._scan_ia_dgi_bloquants()
        if not bloques:
            return
        _ = self.env._
        raise UserError(_(
            "%(operation)s est bloquee : la DGI n'a pas confirme ces factures "
            "normalisees.\n\n%(liste)s\n\nCorrigez le document, le code MECeF ou le "
            "NIM puis cliquez sur « Verifier a la DGI », ou demandez a un "
            "responsable de valider sans confirmation de la DGI.",
            operation=operation,
            liste="\n".join("- %s : %s" % (record.display_name, raison) for record, raison in bloques)))

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def action_scan_ia_dgi_verifier(self):
        """Bouton « Verifier a la DGI »."""
        _ = self.env._
        libelles = dict(self._fields['scan_ia_dgi_etat']._description_selection(self.env))
        for record in self:
            if not record.scan_ia_mecef_code:
                raise UserError(_("Saisissez d'abord le code MECeF/DGI de « %s ».", record.display_name))
            etat = record._scan_ia_verifier_dgi()
            lignes = (record.scan_ia_dgi_resultat or '').split("\n")
            if etat == 'ecart':
                lignes += record._scan_ia_dgi_ecarts_enregistres()
            elif etat == 'confirmee' and record._scan_ia_dgi_non_compares():
                lignes.append(_("Non compare(s) : %s", ", ".join(record._scan_ia_dgi_non_compares())))
            record.message_post(body=Markup("<p><strong>%s</strong></p><p>%s</p>") % (
                _("Verification DGI : %s", libelles.get(etat, '')), Markup("<br/>").join(lignes)))
        return True

    def action_scan_ia_dgi_deroger(self):
        """Bouton « Valider sans la DGI » : un responsable autorise la
        validation sans confirmation de la DGI. Trace dans l'historique."""
        _ = self.env._
        if not self._scan_ia_dgi_peut_deroger():
            raise AccessError(_(
                "Seul un responsable peut autoriser la validation d'une facture "
                "que la DGI n'a pas confirmee."))
        libelles = dict(self._fields['scan_ia_dgi_etat']._description_selection(self.env))
        for record in self:
            if record.scan_ia_dgi_etat == 'derogation':
                continue
            precedent = libelles.get(record.scan_ia_dgi_etat) or _("non verifiee")
            ecarts = record.scan_ia_dgi_ecarts
            record.write({
                'scan_ia_dgi_etat': 'derogation',
                'scan_ia_dgi_derogation_uid': self.env.uid,
                'scan_ia_dgi_date': fields.Datetime.now(),
            })
            message = _("Validation sans confirmation de la DGI autorisee par %(utilisateur)s "
                        "(verification : %(etat)s).", utilisateur=self.env.user.name, etat=precedent)
            if ecarts:
                message += " " + _("Ecarts : %s.", ecarts.replace("\n", " ; "))
            record.message_post(body=message)
        return True
