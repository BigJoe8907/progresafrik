# -*- coding: utf-8 -*-
"""Assistant IA du plan de tresorerie (Claude, d'Anthropic).

Desactive par defaut. L'activer envoie des donnees financieres resumees a
un service externe : il faut l'accord ecrit du client. Les noms des tiers et
de la societe sont remplaces par des pseudonymes avant l'envoi (parametre
« Anonymiser ») et retablis dans la reponse.

Tout ce que fait l'assistant a un equivalent sans IA : synthese calculee,
explication calculee de l'arbitrage, classement manuel. Une erreur de
l'assistant n'interrompt jamais le plan : on retombe sur le calcul.
"""
import json
import logging
import re

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .tresorerie_config import GROUPE_DIRECTION, GROUPE_RAF, a_le_role

_logger = logging.getLogger(__name__)

try:
    import anthropic
except ImportError:  # pragma: no cover - dependance optionnelle
    anthropic = None

MODELE_DEFAUT = 'claude-opus-5-5'
# Appel court : il se fait pendant un clic ou une tache planifiee, et l'on
# retombe sur le calcul sans IA s'il n'aboutit pas.
DELAI_SECONDES = 45.0
ESSAIS = 1
# Modeles qui acceptent le repli serveur (« fallbacks ») en cas de refus.
MODELES_AVEC_REPLI = {'claude-fable-5-2', 'claude-fable-5-1',
                      'claude-opus-5-5', 'claude-opus-5', 'claude-sonnet-5-5'}

CONSIGNE_SYSTEME = (
    "Tu es l'assistant du responsable administratif et financier d'une "
    "entreprise de distribution au Benin (montants en francs CFA, sans "
    "decimales). Tu commentes un plan de tresorerie calcule par un logiciel : "
    "tu n'inventes aucun chiffre, tu n'utilises que les faits fournis, et tu "
    "ecris en francais simple, sans jargon, pour une direction qui lit vite. "
    "Les montants s'ecrivent avec des espaces entre les milliers. Les "
    "priorites de paiement sont P1 (incompressible : salaires, impots, "
    "banque), P2 (exploitation courante), P3 (differable)."
)

SCHEMA_SYNTHESE = {
    'type': 'object',
    'properties': {
        'situation': {'type': 'string'},
        'points_cles': {'type': 'array', 'items': {'type': 'string'}},
        'vigilance': {'type': 'array', 'items': {'type': 'string'}},
        'decisions': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['situation', 'points_cles', 'vigilance', 'decisions'],
    'additionalProperties': False,
}

SCHEMA_ARBITRAGE = {
    'type': 'object',
    'properties': {
        'explication': {'type': 'string'},
        'risques': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['explication', 'risques'],
    'additionalProperties': False,
}

SCHEMA_CLASSEMENT = {
    'type': 'object',
    'properties': {
        'propositions': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'compte': {'type': 'string'},
                    'rubrique': {'type': 'string'},
                    'raison': {'type': 'string'},
                },
                'required': ['compte', 'rubrique', 'raison'],
                'additionalProperties': False,
            },
        },
    },
    'required': ['propositions'],
    'additionalProperties': False,
}


class _Pseudonymes:
    """Remplace des noms par des pseudonymes stables, et inversement."""

    def __init__(self, actif):
        self.actif = actif
        self.vers_pseudo = {}

    def ajouter(self, nom, prefixe):
        nom = (nom or '').strip()
        if self.actif and len(nom) >= 3 and nom not in self.vers_pseudo:
            numero = sum(1 for p in self.vers_pseudo.values()
                         if p.startswith(prefixe)) + 1
            self.vers_pseudo[nom] = "%s %s" % (prefixe, numero)

    def masquer(self, valeur):
        if not self.actif:
            return valeur
        if isinstance(valeur, dict):
            return {k: self.masquer(v) for k, v in valeur.items()}
        if isinstance(valeur, list):
            return [self.masquer(v) for v in valeur]
        if isinstance(valeur, str):
            # Mots entiers seulement : un contact « Ali » ne touche pas
            # « Alimentation ».
            for nom in sorted(self.vers_pseudo, key=len, reverse=True):
                valeur = re.sub(r'(?<!\w)%s(?!\w)' % re.escape(nom),
                                lambda __, p=self.vers_pseudo[nom]: p,
                                valeur)
        return valeur

    def retablir(self, texte):
        if not self.actif or not isinstance(texte, str):
            return texte
        for nom, pseudo in sorted(self.vers_pseudo.items(),
                                  key=lambda t: -len(t[1])):
            # Remplacement par fonction : un nom contenant « \ » n'est pas
            # interprete comme un motif.
            texte = re.sub(r'\b%s\b' % re.escape(pseudo),
                           lambda __, nom=nom: nom, texte)
        return texte


def _json(valeur):
    return json.dumps(valeur, ensure_ascii=False, default=str, indent=1)


class TresorerieAssistantIA(models.AbstractModel):
    _name = 'tresorerie.ia'
    _description = "Assistant IA du plan de tresorerie"

    @api.model
    def _cle_api(self):
        parametres = self.env['ir.config_parameter'].sudo()
        return parametres.get_param('plan_tresorerie.cle_api') or \
            parametres.get_param('releve_bancaire_ia.cle_api')

    @api.model
    def _disponible(self, company):
        """(config, motif) : motif vide si l'assistant peut etre appele."""
        config = self.env['tresorerie.config']._pour_societe(company)
        if not config.ia_active:
            return config, _("assistant IA desactive dans les parametres")
        if anthropic is None:
            return config, _("bibliotheque « anthropic » absente du serveur")
        if not self._cle_api():
            return config, _("aucune cle API configuree")
        return config, ''

    @api.model
    def _appeler(self, company, consigne, faits, schema, effort='medium',
                 max_tokens=4000):
        """Un appel a Claude avec sortie JSON contrainte. Renvoie le
        dictionnaire, ou leve UserError avec un motif lisible."""
        config, motif = self._disponible(company)
        if motif:
            raise UserError(motif)
        client = anthropic.Anthropic(api_key=self._cle_api(),
                                     timeout=DELAI_SECONDES,
                                     max_retries=ESSAIS)
        modele = (config.ia_modele or MODELE_DEFAUT).strip()
        requete = {
            'model': modele,
            'max_tokens': max_tokens,
            'system': CONSIGNE_SYSTEME,
            'output_config': {
                'effort': effort,
                'format': {'type': 'json_schema', 'schema': schema},
            },
            'messages': [{
                'role': 'user',
                'content': "%s\n\nFaits (JSON) :\n%s" % (consigne, faits),
            }],
        }
        if modele in MODELES_AVEC_REPLI:
            # Repli serveur si le modele decline : la meme requete est
            # rejouee sur le modele de secours designe par l'API. Passe en
            # en-tete et corps bruts pour ne pas dependre de la version du
            # SDK installee sur le serveur.
            requete['extra_headers'] = {
                'anthropic-beta': 'server-side-fallback-2026-07-01'}
            requete['extra_body'] = {'fallbacks': 'default'}
        try:
            reponse = client.messages.create(**requete)
        except anthropic.AuthenticationError as erreur:
            raise UserError(_("cle API refusee par Anthropic")) from erreur
        except anthropic.RateLimitError as erreur:
            raise UserError(_("limite d'appels atteinte, reessayer plus "
                              "tard")) from erreur
        except anthropic.APIStatusError as erreur:
            _logger.warning("Assistant IA tresorerie : erreur %s",
                            erreur.status_code, exc_info=True)
            raise UserError(_("erreur du service (%s)",
                              erreur.status_code)) from erreur
        except anthropic.APIConnectionError as erreur:
            raise UserError(_("service injoignable depuis le "
                              "serveur")) from erreur
        except anthropic.APIError as erreur:
            _logger.warning("Assistant IA tresorerie : %s", erreur,
                            exc_info=True)
            raise UserError(_("reponse inattendue du service")) from erreur
        if reponse.stop_reason == 'refusal':
            raise UserError(_("le modele a decline la demande"))
        if reponse.stop_reason == 'max_tokens':
            raise UserError(_("reponse tronquee"))
        texte = next((b.text for b in reponse.content
                      if b.type == 'text'), '')
        try:
            return json.loads(texte)
        except ValueError as erreur:
            raise UserError(_("reponse illisible")) from erreur

    @api.model
    def _pseudonymes(self, company, plan=None, partenaires=None):
        config = self.env['tresorerie.config']._pour_societe(company)
        pseudo = _Pseudonymes(config.ia_anonymiser)
        pseudo.ajouter(company.name, _("Societe"))
        tiers = self.env['res.partner']
        if plan:
            tiers |= plan.sudo().flux_ids.partner_id
        if partenaires:
            tiers |= partenaires
        # Les contacts aussi : les alertes citent « Societe, Contact » quand
        # une facture est adressee a une personne.
        for partner in tiers | tiers.child_ids:
            pseudo.ajouter(partner.name, _("Tiers"))
            if partner.display_name != partner.name:
                pseudo.ajouter(partner.display_name, _("Tiers"))
        return pseudo


class TresoreriePlanIA(models.Model):
    _inherit = 'tresorerie.plan'

    ia_motif_indisponible = fields.Char(
        string="Assistant IA", compute='_compute_ia_motif')

    def _compute_ia_motif(self):
        IA = self.env['tresorerie.ia']
        for plan in self:
            plan.ia_motif_indisponible = IA._disponible(plan.company_id)[1]

    def _synthese_ia(self, faits):
        self.ensure_one()
        IA = self.env['tresorerie.ia']
        if IA._disponible(self.company_id)[1]:
            return False
        pseudo = IA._pseudonymes(self.company_id, plan=self)
        consigne = (
            "Redige la synthese hebdomadaire de tresorerie pour la direction "
            "a partir des faits ci-dessous. 'situation' : 2 ou 3 phrases sur "
            "l'etat de la tresorerie et la tendance. 'points_cles' : 3 a 5 "
            "points chiffres. 'vigilance' : les risques et alertes a "
            "surveiller (vide s'il n'y en a pas). 'decisions' : ce que la "
            "direction doit trancher cette semaine (reports a valider, "
            "paiements P3 a decaler, relances clients), vide si rien. Si une "
            "note du RAF est fournie, tiens-en compte.")
        try:
            reponse = IA._appeler(self.company_id, consigne,
                                  _json(pseudo.masquer(faits)),
                                  SCHEMA_SYNTHESE, effort='medium')
        except UserError as erreur:
            _logger.info("Synthese IA indisponible : %s", erreur)
            self._noter_repli(str(erreur))
            return False
        except Exception:  # l'IA ne doit jamais bloquer la synthese
            _logger.exception("Synthese IA en echec")
            self._noter_repli(_("erreur inattendue"))
            return False

        def liste(titre, elements):
            elements = [pseudo.retablir(e) for e in elements if e]
            if not elements:
                return Markup("")
            return Markup("<p><strong>%s</strong></p><ul>%s</ul>") % (
                titre, Markup("").join(Markup("<li>%s</li>") % e
                                       for e in elements))
        return Markup("<p>%s</p>") % pseudo.retablir(
            reponse.get('situation') or '') + \
            liste(_("Points cles"), reponse.get('points_cles') or []) + \
            liste(_("Points de vigilance"), reponse.get('vigilance') or []) + \
            liste(_("Decisions attendues"), reponse.get('decisions') or [])

    def _noter_repli(self, motif):
        """Trace dans le plan que l'assistant n'a pas pu repondre."""
        self.ensure_one()
        if self.state == 'courant':
            self.sudo().message_post(body=_(
                "Assistant IA indisponible (%s) : synthese calculee sans IA.",
                motif), message_type='notification',
                subtype_xmlid='mail.mt_note')

    def _expliquer_arbitrage_ia(self, lignes, explication):
        """Avis de l'assistant sur une proposition de reports."""
        self.ensure_one()
        IA = self.env['tresorerie.ia']
        if IA._disponible(self.company_id)[1] or not lignes:
            return False
        partenaires = self.env['res.partner'].browse(
            [l['partner_id'] for l in lignes if l.get('partner_id')])
        pseudo = IA._pseudonymes(self.company_id, plan=self,
                                 partenaires=partenaires)
        faits = {
            'tension': self.tension_date,
            'tresorerie': self.tresorerie_actuelle,
            'explication_calculee': explication,
            'reports': [{
                'tiers': partenaires.browse(l['partner_id']).name
                if l.get('partner_id') else '',
                'piece': l.get('libelle'),
                'priorite': (l.get('priorite') or '').upper(),
                'montant': l.get('montant'),
                'echeance': l.get('date_echeance'),
                'nouvelle_date': l.get('nouvelle_date'),
            } for l in lignes],
        }
        consigne = (
            "Un algorithme propose de decaler les paiements ci-dessous pour "
            "lever une tension de tresorerie. 'explication' : explique en 3 a "
            "5 phrases a la direction pourquoi ces reports, ce qu'ils "
            "changent, et comment les presenter aux fournisseurs. 'risques' : "
            "les risques concrets (relation fournisseur, penalites, rupture "
            "d'approvisionnement), 4 au plus.")
        try:
            reponse = IA._appeler(self.company_id, consigne,
                                  _json(pseudo.masquer(faits)),
                                  SCHEMA_ARBITRAGE, effort='medium')
        except UserError as erreur:
            _logger.info("Explication IA indisponible : %s", erreur)
            return False
        except Exception:  # la proposition calculee reste affichee
            _logger.exception("Explication IA en echec")
            return False
        texte = pseudo.retablir(reponse.get('explication') or '')
        risques = [pseudo.retablir(r) for r in reponse.get('risques') or []]
        if risques:
            texte += "\n" + _("Risques :") + "\n" + "\n".join(
                "- %s" % r for r in risques)
        return texte


class TresorerieReportWizardIA(models.TransientModel):
    _inherit = 'tresorerie.report.wizard'

    @api.model
    def action_assistant(self, plan=None):
        action = super().action_assistant(plan)
        wizard = self.browse(action.get('res_id'))
        if wizard:
            lignes = [{
                'partner_id': l.partner_id.id, 'libelle': l.libelle,
                'priorite': l.priorite, 'montant': l.montant,
                'date_echeance': l.date_echeance,
                'nouvelle_date': l.nouvelle_date,
            } for l in wizard.ligne_ids]
            avis = wizard.plan_id._expliquer_arbitrage_ia(
                lignes, wizard.explication)
            if avis:
                wizard.explication = "%s\n\n%s\n%s" % (
                    wizard.explication or '',
                    _("Avis de l'assistant IA :"), avis)
        return action


# ----------------------------------------------------------------------
# Classement des mouvements non classes
# ----------------------------------------------------------------------
class TresorerieClassementWizard(models.TransientModel):
    """Mouvements passes classes en « Autres » faute de rubrique pour leur
    compte de contrepartie : la direction choisit la rubrique de chaque
    compte (l'assistant IA peut proposer), et le prefixe est ajoute a la
    rubrique pour les calculs suivants."""
    _name = 'tresorerie.classement.wizard'
    _description = "Classer les mouvements non classes"

    plan_id = fields.Many2one('tresorerie.plan', required=True)
    company_id = fields.Many2one(related='plan_id.company_id')
    currency_id = fields.Many2one(related='plan_id.currency_id')
    ligne_ids = fields.One2many('tresorerie.classement.ligne', 'wizard_id',
                                string="Comptes")
    ia_disponible = fields.Boolean(compute='_compute_ia')
    ia_motif = fields.Char(compute='_compute_ia')
    peut_appliquer = fields.Boolean(compute='_compute_ia')

    @api.depends_context('uid')
    def _compute_ia(self):
        for wizard in self:
            motif = self.env['tresorerie.ia']._disponible(
                wizard.plan_id.company_id)[1]
            wizard.ia_disponible = not motif
            wizard.ia_motif = motif
            wizard.peut_appliquer = a_le_role(
                self.env, GROUPE_DIRECTION, wizard.plan_id.company_id)

    @api.model
    def action_ouvrir(self, plan=None):
        if not a_le_role(self.env, GROUPE_RAF,
                         plan.company_id if plan else None):
            raise UserError(_("Seuls le RAF et la direction classent les "
                              "mouvements."))
        plan = plan or self.env['tresorerie.plan']._plan_courant(
            self.env.company, recalculer=False)
        lignes = self._comptes_non_classes(plan)
        if not lignes:
            raise UserError(_("Aucun mouvement non classe dans le plan "
                              "courant."))
        wizard = self.create({'plan_id': plan.id,
                              'ligne_ids': [(0, 0, l) for l in lignes]})
        return wizard._rouvrir()

    def _rouvrir(self):
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
            'name': _("Classer les mouvements non classes"),
        }

    @api.model
    def _comptes_non_classes(self, plan):
        Rubrique = self.env['tresorerie.rubrique'].sudo()
        autres = Rubrique._par_code('ENC-AUT', plan.company_id) | \
            Rubrique._par_code('DEC-AUT', plan.company_id)
        comptes_a = plan.sudo().compte_ids.compte_id.mapped(
            lambda c: c.account_id | c.compte_attente_ids)
        par_compte = {}
        candidats = plan.sudo().flux_ids.filtered(
            lambda f: f.rubrique_id in autres and f.source_ref
            and f.source_ref._name == 'account.move')
        # Pieces lues d'un bloc ; une piece supprimee depuis le dernier
        # calcul du plan est ignoree.
        pieces = self.env['account.move'].sudo().browse(
            list({f.source_ref.id for f in candidats})).exists()
        pieces.line_ids.fetch(['account_id', 'balance'])
        par_id = {piece.id: piece for piece in pieces}
        for flux in candidats:
            piece = par_id.get(flux.source_ref.id)
            if not piece:
                continue
            autres_lignes = piece.line_ids.filtered(
                lambda l: l.account_id not in comptes_a)
            if not autres_lignes:
                continue
            compte = max(autres_lignes, key=lambda l: abs(l.balance)) \
                .account_id
            ligne = par_compte.setdefault(compte.id, {
                'account_id': compte.id, 'sens': flux.sens, 'montant': 0.0,
                'nombre': 0, 'exemples': []})
            ligne['montant'] += abs(flux.montant)
            ligne['nombre'] += 1
            if len(ligne['exemples']) < 3 and flux.libelle:
                ligne['exemples'].append(flux.libelle)
        for ligne in par_compte.values():
            ligne['exemples'] = " | ".join(ligne['exemples'])
        return sorted(par_compte.values(), key=lambda l: -l['montant'])

    def action_proposer_ia(self):
        """L'assistant propose une rubrique pour chaque compte."""
        self.ensure_one()
        Rubrique = self.env['tresorerie.rubrique']
        rubriques = Rubrique.search([
            ('company_id', 'in', [False, self.company_id.id]),
            ('code', 'not in', ('ENC-AUT', 'DEC-AUT', 'MVT-ATT'))])
        faits = {
            'rubriques': [{'code': r.code, 'nom': r.name, 'sens': r.sens}
                          for r in rubriques],
            'comptes': [{'compte': l.account_id.code,
                         'intitule': l.account_id.name,
                         'sens': l.sens, 'montant': l.montant,
                         'nombre': l.nombre}
                        for l in self.ligne_ids],
        }
        consigne = (
            "Pour chaque compte comptable (plan SYSCOHADA), propose le code "
            "de la rubrique de tresorerie la plus adaptee parmi la liste "
            "fournie, en respectant le sens (entree ou sortie ; 'les_deux' "
            "convient aux deux). Si aucune ne convient, reponds 'AUCUNE'. "
            "'raison' : une phrase courte.")
        # Seuls les comptes et rubriques partent : ni tiers ni libelles.
        reponse = self.env['tresorerie.ia']._appeler(
            self.company_id, consigne, _json(faits), SCHEMA_CLASSEMENT,
            effort='low', max_tokens=4000)
        par_code = {r.code: r for r in rubriques}
        propositions = {p['compte']: p for p in reponse.get('propositions')
                        or []}
        for ligne in self.ligne_ids:
            proposition = propositions.get(ligne.account_id.code)
            if not proposition:
                continue
            rubrique = par_code.get(proposition.get('rubrique'))
            if rubrique and rubrique.sens in (ligne.sens, 'les_deux'):
                ligne.write({'rubrique_id': rubrique.id,
                             'raison': proposition.get('raison'),
                             'proposee_par_ia': True})
        return self._rouvrir()

    def action_appliquer(self):
        self.ensure_one()
        if not a_le_role(self.env, GROUPE_DIRECTION, self.plan_id.company_id):
            raise UserError(_("Seule la direction modifie les rubriques."))
        retenues = self.ligne_ids.filtered('rubrique_id')
        if not retenues:
            raise UserError(_("Choisir une rubrique pour au moins un "
                              "compte."))
        for ligne in retenues:
            rubrique = ligne.rubrique_id
            prefixes = rubrique._liste_prefixes()
            code = ligne.account_id.code
            if code and code not in prefixes:
                rubrique.prefixes = ", ".join(prefixes + [code])
        self.plan_id.sudo()._calculer()
        message = _("%s compte(s) classe(s) ; plan recalcule.",
                    len(retenues))
        if retenues.filtered(lambda l: not l.rubrique_id.company_id):
            # Meme plan comptable dans les societes du groupe : le
            # classement d'une rubrique commune vaut pour toutes.
            message += " " + _(
                "Les rubriques communes s'appliquent aussi aux plans des "
                "autres societes, a leur prochain calcul.")
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': message,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }


class TresorerieClassementLigne(models.TransientModel):
    _name = 'tresorerie.classement.ligne'
    _description = "Compte a classer"
    _order = 'montant desc, id'

    wizard_id = fields.Many2one('tresorerie.classement.wizard',
                                required=True, ondelete='cascade')
    company_id = fields.Many2one(related='wizard_id.company_id')
    currency_id = fields.Many2one(related='wizard_id.currency_id')
    account_id = fields.Many2one('account.account', string="Compte",
                                 required=True, readonly=True)
    sens = fields.Selection([('entree', "Entree"), ('sortie', "Sortie")],
                            string="Sens", readonly=True)
    montant = fields.Monetary(string="Montant", readonly=True)
    nombre = fields.Integer(string="Mouvements", readonly=True)
    exemples = fields.Char(string="Exemples", readonly=True)
    rubrique_id = fields.Many2one(
        'tresorerie.rubrique', string="Rubrique",
        domain="[('sens', 'in', (sens, 'les_deux')), "
               "('company_id', 'in', (False, company_id)), "
               "('code', 'not in', ('ENC-AUT', 'DEC-AUT', 'MVT-ATT'))]")
    raison = fields.Char(string="Raison", readonly=True)
    proposee_par_ia = fields.Boolean(string="Proposee par l'IA",
                                     readonly=True)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    plan_tresorerie_cle_api = fields.Char(
        string="Cle API Anthropic (tresorerie)",
        config_parameter='plan_tresorerie.cle_api',
        help="A defaut, la cle de l'import de releves par IA est utilisee "
             "si ce module est installe.")


# ----------------------------------------------------------------------
# Releves bancaires et rapprochement
# ----------------------------------------------------------------------
class TresorerieCompteReleves(models.Model):
    _inherit = 'tresorerie.compte'

    releve_ia_disponible = fields.Boolean(compute='_compute_releves')
    rapprochement_disponible = fields.Boolean(compute='_compute_releves')

    def _compute_releves(self):
        releve = bool(self.env.ref('releve_bancaire_ia.action_releve_import_ia',
                                   raise_if_not_found=False))
        rapprochement = hasattr(self.env['account.journal'],
                                'action_open_reconcile')
        for compte in self:
            banque = compte.journal_ids.filtered(
                lambda j: j.type in ('bank', 'cash', 'credit'))
            compte.releve_ia_disponible = releve and bool(
                banque.filtered(lambda j: j.type == 'bank'))
            compte.rapprochement_disponible = rapprochement and bool(banque)

    def action_importer_releve(self):
        """Import d'un releve (PDF ou image) par le module de releves IA,
        pour le journal de banque du compte."""
        self.ensure_one()
        if not self.env.ref('releve_bancaire_ia.action_releve_import_ia',
                            raise_if_not_found=False):
            raise UserError(_("Le module d'import des releves par IA n'est "
                              "pas installe."))
        action = self.env['ir.actions.act_window']._for_xml_id(
            'releve_bancaire_ia.action_releve_import_ia')
        journal = self.journal_ids.filtered(lambda j: j.type == 'bank')[:1]
        action['context'] = {'default_journal_id': journal.id}
        return action

    def action_rapprocher(self):
        """Rapprochement bancaire du journal du compte (lignes non
        rapprochees) : c'est ce qui fiabilise le solde « rapproche »."""
        self.ensure_one()
        journal = self.journal_ids.filtered(
            lambda j: j.type in ('bank', 'cash', 'credit'))[:1]
        if not journal or not hasattr(journal, 'action_open_reconcile'):
            raise UserError(_("Aucun journal de banque a rapprocher pour ce "
                              "compte."))
        return journal.action_open_reconcile()
