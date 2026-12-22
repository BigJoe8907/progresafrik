# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tools import float_compare, float_is_zero

from .scan_ia_mixin import TYPES_COMPTES_PROPOSES

# Pieces jointes d'un e-mail que l'IA sait lire.
EXTENSIONS_LISIBLES = ('.pdf', '.jpg', '.jpeg', '.png', '.gif', '.webp')


class HrExpense(models.Model):
    _name = 'hr.expense'
    _inherit = ['hr.expense', 'scan.ia.mixin']

    scan_ia_dgi_activee = fields.Boolean(related='company_id.scan_ia_verification_dgi')

    # ------------------------------------------------------------------
    # Contrat du mixin
    # ------------------------------------------------------------------
    def _scan_ia_consigne(self):
        return (
            "Ce document est le justificatif d'une note de frais (facture, "
            "recu ou ticket de caisse) d'un employe de la societe "
            "destinataire. Le montant a rembourser est le total TTC paye."
        )

    def _scan_ia_partenaire(self):
        return self.vendor_id

    def _scan_ia_dgi_totaux(self):
        return [self.total_amount_currency]

    def _scan_ia_dgi_peut_deroger(self):
        return super()._scan_ia_dgi_peut_deroger() \
            or self.env.user.has_group('hr_expense.group_hr_expense_manager')

    def _can_be_autovalidated(self):
        # Sans confirmation de la DGI, la note de frais soumise attend un
        # approbateur au lieu d'etre approuvee d'office (ce qui bloquerait la
        # soumission). Pas d'appel a la DGI ici (une soumission groupee en
        # ferait un par note) : la verification se fait a l'approbation.
        return super()._can_be_autovalidated() and not self._scan_ia_dgi_bloquants(verifier=False)

    def _do_approve(self, check=True):
        # Justificatif normalise : la DGI doit l'avoir confirme (ou un
        # responsable l'avoir autorise) avant l'approbation.
        self.filtered(lambda e: e.state in ('draft', 'submitted'))._scan_ia_dgi_exiger(
            self.env._("L'approbation"))
        return super()._do_approve(check=check)

    def _scan_ia_verifier_modifiable(self):
        self.ensure_one()
        if self.state != 'draft':
            raise UserError(self.env._(
                "La note de frais « %s » n'est plus en brouillon.", self.display_name))

    def _scan_ia_appliquer(self, donnees, controles):
        self.ensure_one()
        _ = self.env._
        company = self.company_id
        parametres = self._scan_ia_parametres()

        if donnees.get('type_document') in ('proforma', 'autre'):
            controles.alerte(_(
                "Le document ne semble pas etre un justificatif de paiement (%s).",
                donnees.get('type_document')))

        partenaire, _banque = self._scan_ia_fournisseur(
            donnees.get('fournisseur') or {}, company, controles,
            creer=parametres['creer_fournisseur'])
        devise = self._scan_ia_devise(donnees.get('devise'), company, controles)
        date_depense = self._scan_ia_date(donnees.get('date_facture'))
        self._scan_ia_controler_date(date_depense, controles)

        total = donnees.get('montant_ttc') or sum(
            (ligne.get('montant_ht') or 0.0) for ligne in donnees.get('lignes') or [])
        if float_is_zero(total, precision_rounding=devise.rounding):
            controles.erreur(_("Montant total illisible : saisissez-le a la main."))

        type_facture = donnees.get('type_facture')
        lignes = donnees.get('lignes') or []
        libelle_principal = lignes[0].get('libelle') if lignes else ''
        regle = self._scan_ia_regle(company, type_facture, libelle_principal, partenaire)
        categorie, origine_categorie = self._scan_ia_categorie(donnees, regle)

        # La categorie recalcule taxes et compte : elle est posee en premier.
        if categorie and categorie != self.product_id:
            self.product_id = categorie

        valeurs = {
            'name': self._scan_ia_libelle(donnees, partenaire),
            'total_amount_currency': total,
            'currency_id': devise.id,
            'scan_ia_type_facture': type_facture,
            'description': self._scan_ia_description(donnees),
        }
        if date_depense:
            valeurs['date'] = date_depense
        if partenaire:
            valeurs['vendor_id'] = partenaire.id

        taxes = self._scan_ia_taxes_depense(donnees, regle, controles)
        if taxes is not None:
            valeurs['tax_ids'] = [Command.set(taxes.ids)]

        compte, origine_compte = self._scan_ia_compte_depense(donnees, regle, categorie)
        if compte:
            valeurs['account_id'] = compte.id
        self.write(valeurs)

        controles.ok(_("Categorie : %(categorie)s (%(origine)s).",
                       categorie=self.product_id.display_name, origine=origine_categorie))
        if total and float_compare(self.total_amount_currency, total, precision_rounding=devise.rounding):
            controles.erreur(_(
                "Montant de %(odoo)s au lieu de %(lu)s : la categorie « %(categorie)s » "
                "a un cout unitaire fixe. Choisissez une categorie sans cout.",
                odoo=devise.format(self.total_amount_currency), lu=devise.format(total),
                categorie=self.product_id.display_name))
        self._scan_ia_ligne_rapport(
            controles, self.name, self.untaxed_amount_currency, self.account_id,
            origine_compte, self.tax_ids)
        self._scan_ia_controler_tva(donnees, controles)
        # duplicate_expense_ids est calcule par une requete SQL d'Odoo, sans
        # flush : sans ceci, il compare l'etat d'avant la lecture (montant 0,
        # date du jour) et prend les justificatifs pas encore lus pour des
        # doublons.
        self.flush_recordset()
        self.invalidate_recordset(['duplicate_expense_ids'])
        if self.duplicate_expense_ids:
            controles.erreur(_(
                "Doublon probable avec : %s.",
                ", ".join(self.duplicate_expense_ids.mapped('display_name'))))
        if any(t.get('nature') == 'aib' and t.get('montant') for t in donnees.get('taxes') or []):
            controles.info(_(
                "AIB imprime sur le justificatif : la retenue n'est pas geree "
                "sur la note de frais, verifiez le traitement."))
        if donnees.get('lisibilite') == 'faible':
            controles.alerte(_("Justificatif peu lisible : verifiez le montant."))
        if (donnees.get('remarques') or '').strip():
            controles.info(_("Remarque de l'IA : %s", donnees['remarques'].strip()))
        self.write(self._scan_ia_valeurs_creation())

    # ------------------------------------------------------------------
    # Valeurs de la note de frais
    # ------------------------------------------------------------------
    def _scan_ia_libelle(self, donnees, partenaire):
        libelle = (donnees.get('description_courte') or '').strip()
        if not libelle:
            libelle = self._scan_ia_libelle_type(donnees.get('type_facture'))
        if partenaire:
            libelle = f"{libelle} - {partenaire.name}"
        return libelle or self.name

    def _scan_ia_description(self, donnees):
        """Detail du justificatif recopie dans les notes internes."""
        _ = self.env._
        morceaux = []
        if donnees.get('numero_facture'):
            morceaux.append(_("Justificatif n° %s", donnees['numero_facture']))
        for ligne in donnees.get('lignes') or []:
            morceaux.append(f"- {ligne.get('libelle')} : {ligne.get('montant_ht')}")
        if donnees.get('code_mecef'):
            morceaux.append(_("Code MECeF : %s", donnees['code_mecef']))
        return "\n".join(morceaux) or False

    def _scan_ia_categorie(self, donnees, regle):
        """Categorie de depense : regle, sinon proposition de l'IA, sinon la
        categorie deja posee, sinon la categorie generique d'Odoo."""
        _ = self.env._
        if regle and regle.product_id:
            return regle.product_id, _("Regle « %s »", regle.display_name)
        categories = self._scan_ia_categories_depense(self.company_id)
        for ligne in donnees.get('lignes') or []:
            nom = (ligne.get('categorie_depense') or '').strip().lower()
            if not nom:
                continue
            trouvee = categories.filtered(lambda c: c.name.lower() == nom)
            if trouvee:
                return trouvee[:1].sudo(False), _("Proposition de l'IA")
        if self.product_id:
            return self.product_id, _("Categorie existante")
        generique = self.env.ref('hr_expense.product_product_no_cost', raise_if_not_found=False)
        return generique, _("Categorie generique")

    def _scan_ia_taxes_depense(self, donnees, regle, controles):
        """Taxes (comprises dans le total) de la note de frais, ou None pour
        garder celles de la categorie."""
        _ = self.env._
        if regle and (regle.tax_ids or regle.sans_taxes):
            return regle.tax_ids
        taux = self._scan_ia_taux_tva_pied(donnees) or sorted({
            l['taux_tva'] for l in donnees.get('lignes') or [] if l.get('taux_tva')})
        if not taux:
            if donnees.get('montant_tva'):
                controles.alerte(_("TVA imprimee mais taux illisible : taxe a choisir a la main."))
                return None
            return self.env['account.tax']
        if len(taux) > 1:
            controles.alerte(_(
                "Plusieurs taux de TVA (%s) sur un meme justificatif : "
                "fractionnez la note de frais si necessaire.",
                ", ".join(str(t) for t in taux)))
        taxe = self._scan_ia_taxe(self.company_id, taux[0], 'tva')
        if not taxe:
            controles.alerte(_("TVA %s %% imprimee mais aucune taxe d'achat de ce taux dans Odoo.", taux[0]))
        return taxe

    def _scan_ia_compte_depense(self, donnees, regle, categorie):
        """Compte de charge : regle, sinon proposition de l'IA lorsque la
        categorie est generique (sans compte propre), sinon celui de la categorie."""
        _ = self.env._
        if regle and regle.account_id:
            return regle.account_id, _("Regle « %s »", regle.display_name)
        generique = self.env.ref('hr_expense.product_product_no_cost', raise_if_not_found=False)
        if categorie == generique or not categorie.property_account_expense_id:
            for ligne in donnees.get('lignes') or []:
                compte = self._scan_ia_compte_par_code(ligne.get('compte_propose'), self.company_id)
                if compte and compte.account_type in TYPES_COMPTES_PROPOSES:
                    return compte, _("Proposition de l'IA")
        return self.env['account.account'], _("Compte de la categorie")

    def _scan_ia_controler_tva(self, donnees, controles):
        _ = self.env._
        imprimee = donnees.get('montant_tva') or 0.0
        if not imprimee:
            return
        devise = self.currency_id
        ecart = self.tax_amount_currency - imprimee
        if abs(ecart) <= self._scan_ia_tolerance(devise, 1):
            controles.ok(_("TVA conforme au justificatif : %s.", devise.format(imprimee)))
        else:
            controles.erreur(_(
                "TVA : %(calcule)s dans Odoo contre %(imprime)s sur le justificatif.",
                calcule=devise.format(self.tax_amount_currency), imprime=devise.format(imprimee)))
        if self.company_id.country_id.code == 'BJ' and not (donnees.get('code_mecef') or '').strip():
            controles.alerte(_(
                "Aucun code MECeF lu : si le justificatif n'est pas une facture "
                "normalisee, la TVA n'est pas deductible."))

    # ------------------------------------------------------------------
    # Reception par e-mail
    # ------------------------------------------------------------------
    @api.model
    def message_new(self, msg_dict, custom_values=None):
        """Note de frais recue sur l'adresse e-mail des notes de frais : le
        justificatif joint sera lu par l'IA (en tache de fond) plutot que par
        l'OCR d'Odoo."""
        depense = super().message_new(msg_dict, custom_values=custom_values)
        noms = [piece[0] for piece in msg_dict.get('attachments') or [] if piece]
        if depense.company_id.scan_ia_email_depenses \
                and any((nom or '').lower().endswith(EXTENSIONS_LISIBLES) for nom in noms):
            # Pose avant le message_post qui joint les fichiers : l'OCR d'Odoo,
            # declenche a ce moment-la, ne part que pour un etat « non demande ».
            depense.write(self._scan_ia_valeurs_creation())
            depense = depense.with_context(scan_ia_email=True)
        return depense

    def _message_post_after_hook(self, new_message, message_values):
        res = super()._message_post_after_hook(new_message, message_values)
        if self.env.context.get('scan_ia_email') and len(self) == 1 \
                and self.state == 'draft' and not self.scan_ia_state \
                and self._scan_ia_piece_jointe():
            self._scan_ia_planifier()
        return res

    # ------------------------------------------------------------------
    # Creation depuis des fichiers
    # ------------------------------------------------------------------
    def _scan_ia_creer_depuis_pieces(self, pieces, employe, mode_paiement='own_account'):
        """Cree une note de frais par fichier, rattache le fichier et lance la lecture."""
        depenses = self._scan_ia_creer_brouillons(pieces, employe, mode_paiement)
        depenses._scan_ia_traiter()
        return depenses

    @api.model
    def _scan_ia_creer_brouillons(self, pieces, employe, mode_paiement='own_account', message=None):
        """Une note de frais par fichier, chacune rattachee a son fichier, sans lecture."""
        categorie = self.env.ref('hr_expense.product_product_no_cost', raise_if_not_found=False)
        depenses = self.browse()
        for piece in pieces:
            valeurs = dict(
                self._scan_ia_valeurs_creation(),
                name=piece.name,
                employee_id=employe.id,
                payment_mode=mode_paiement,
            )
            if categorie:
                valeurs['product_id'] = categorie.id
            depense = self.create(valeurs)
            depense._scan_ia_attacher(piece, message)
            depenses |= depense
        return depenses

    def _scan_ia_creer_semblable(self, piece, message):
        self.ensure_one()
        return self.browse().with_company(self.company_id)._scan_ia_creer_brouillons(
            piece, self.employee_id, self.payment_mode, message)

    def _scan_ia_action_ouvrir(self):
        action = self.env['ir.actions.actions']._for_xml_id('hr_expense.hr_expense_actions_my_all')
        action['domain'] = [('id', 'in', self.ids)]
        # Sans le filtre « mes notes de frais » : une note creee pour un autre
        # employe resterait invisible.
        action['context'] = {}
        if len(self) == 1:
            action.update(views=[(False, 'form')], view_mode='form', res_id=self.id)
        return action
