# -*- coding: utf-8 -*-
"""Lecture d'une facture fournisseur ou d'un justificatif par l'API Claude.

Module sans dependance Odoo (hors exceptions) : il recoit le fichier et le
contexte de la societe, renvoie un dictionnaire normalise. Toute la logique
comptable (fournisseur, comptes, taxes, controles) vit dans les modeles Odoo.

Le fichier est transmis a l'API Anthropic : c'est le seul chemin par lequel
le document sort du serveur Odoo.
"""
import base64
import io
import json
import logging

from PIL import Image

from odoo.exceptions import UserError
from odoo.tools.image import image_process
from odoo.tools.translate import _

_logger = logging.getLogger(__name__)

try:
    import anthropic
except ImportError:  # pragma: no cover - dependance declaree dans requirements.txt
    anthropic = None

MODELE_DEFAUT = "claude-opus-5-5"
EFFORT_DEFAUT = "medium"
MAX_TOKENS = 32000
BETA_FALLBACK = "server-side-fallback-2026-07-01"
# L'appel bloque un processus Odoo pendant la lecture d'un document seul :
# delai borne et une seule nouvelle tentative (le SDK en fait 2 par defaut).
DELAI_API = 180
NOUVELLES_TENTATIVES = 1
# Photos de telephone : au-dela, l'image est reduite avant l'envoi (l'API
# refuse les images de plus de 5 Mo ou 8000 pixels de cote).
IMAGE_COTE_MAX = 2576
IMAGE_POIDS_MAX = 3_500_000
# Tarif public en dollars par million de jetons : entree, sortie, lecture du
# cache. L'ecriture du cache (5 minutes) coute 1,25 fois l'entree.
TARIFS = {
    'claude-opus-5-5': (4.0, 20.0, 0.20),
    'claude-opus-5': (5.0, 25.0, 0.50),
    'claude-opus-4-8': (5.0, 25.0, 0.50),
    'claude-sonnet-5-5': (2.0, 10.0, 0.10),
    'claude-sonnet-5': (2.0, 10.0, 0.20),
    'claude-haiku-5-5': (0.10, 0.50, 0.01),
    'claude-fable-5-2': (8.0, 40.0, 0.20),
}
FACTEUR_ECRITURE_CACHE = 1.25

TYPES_MIME = {
    "application/pdf": "document",
    "image/jpeg": "image",
    "image/png": "image",
    "image/gif": "image",
    "image/webp": "image",
}

# Types de facture : servent a la proposition de comptes et aux regles.
TYPES_FACTURE = [
    ('marchandises', "Achat de marchandises"),
    ('matieres_fournitures', "Matieres et fournitures consommables"),
    ('fournitures_bureau', "Fournitures de bureau"),
    ('petit_materiel', "Petit materiel et outillage"),
    ('eau_electricite', "Eau et electricite"),
    ('carburant_energie', "Carburant et autres energies"),
    ('telecom_internet', "Telephone et internet"),
    ('loyer', "Loyer et charges locatives"),
    ('entretien_reparation', "Entretien et reparations"),
    ('assurance', "Assurance"),
    ('transport_deplacement', "Transport, voyages et deplacements"),
    ('restauration_reception', "Restauration et receptions"),
    ('honoraires_prestations', "Honoraires et prestations de services"),
    ('informatique_logiciel', "Informatique, logiciels et abonnements"),
    ('publicite', "Publicite et communication"),
    ('formation', "Formation"),
    ('frais_bancaires', "Frais bancaires"),
    ('immobilisation', "Immobilisation (investissement)"),
    ('autre', "Autre"),
]

TYPES_DOCUMENT = ['facture', 'avoir', 'recu', 'ticket', 'proforma', 'autre']
NATURES_TAXE = ['tva', 'aib', 'timbre', 'autre']

CONSIGNE = """Tu es un assistant comptable. Tu lis une facture fournisseur, un \
avoir, un recu ou un ticket de caisse et tu en extrais les donnees pour la \
saisie comptable de la societe destinataire decrite plus bas.

Regles imperatives :
- Le FOURNISSEUR est l'emetteur du document. La societe destinataire (le \
client) ne doit JAMAIS etre recopiee comme fournisseur, meme si son nom, son \
IFU ou son adresse apparaissent sur le document.
- Ne devine aucun chiffre ni aucun identifiant. Une information absente ou \
illisible donne une chaine vide (texte) ou 0 (nombre), et tu le signales \
dans `remarques`.
- Les montants sont des nombres, sans separateur de milliers ni symbole \
monetaire (1 250 000 FCFA -> 1250000).
- Les dates sont au format AAAA-MM-JJ.
- `devise` est le code ISO 4217 (FCFA, CFA ou F CFA -> XOF).
- `ifu` : identifiant fiscal du fournisseur (IFU au Benin, NIF, numero de \
TVA...), recopie sans espace. `rccm` : registre du commerce.
- `code_pays` : code ISO 3166 a deux lettres du pays du fournisseur.
- `code_mecef` : code de securite de la facture normalisee (MECeF / e-MCF / \
code DGI, souvent sous le QR code). Chaine vide s'il n'y en a pas.
- `nim_mecef` : NIM de la machine qui a emis la facture normalisee \
(« MECeF NIM », deux lettres puis huit chiffres, par exemple EM01234567), \
imprime pres du code MECeF. Chaine vide s'il n'y en a pas.
- Une entree dans `lignes` par ligne d'article ou de prestation, dans \
l'ordre. `prix_unitaire` et `montant_ht` sont HORS TAXES quand le document \
les donne hors taxes. Si le document n'affiche que des prix TTC (ticket, \
recu), recopie-les tels quels et mets `montants_lignes_ttc` a true.
- `taux_tva` est le taux de TVA applique a la ligne en pourcentage (18 pour \
18 %), 0 si la ligne est exoneree ou sans TVA.
- `taxes` : chaque taxe imprimee en pied de facture (TVA, AIB, timbre, \
taxe specifique...) avec sa nature, son taux, sa base et son montant. L'AIB \
(acompte sur impot assis sur les benefices, 1 % ou 5 % au Benin) a la nature \
`aib`.
- `montant_ht`, `montant_tva` et `montant_ttc` sont les totaux imprimes. \
`montant_ttc` est le net a payer, toutes taxes comprises.
- Pour un avoir, donne tous les montants en valeur absolue (positifs), meme \
si le document les imprime en negatif.
- `compte_propose` : pour chaque ligne, le code du compte de charge ou \
d'immobilisation le plus adapte, choisi UNIQUEMENT dans le plan comptable \
fourni plus bas. Un bien durable de valeur significative (ordinateur, \
vehicule, mobilier, climatiseur...) va en immobilisation.
- `categorie_depense` : pour chaque ligne, le nom exact de la categorie de \
depense la plus adaptee, choisi dans la liste fournie, ou chaine vide.
- `type_facture` : la nature dominante de la depense.
- `description_courte` : un libelle de 3 a 8 mots pour la depense \
(ex. « Carburant vehicule de service », « Dejeuner client »).
- `lisibilite` : `faible` si une partie importante est floue, coupee ou \
manuscrite et difficile a lire.
- `decoupage` : un fichier peut contenir plusieurs documents distincts (une \
pile de factures ou de recus scannee en un seul PDF). Liste chaque document \
dans l'ordre du fichier, avec sa premiere et sa derniere page (numerotees a \
partir de 1) et un court libelle (fournisseur et numero). Une facture de \
plusieurs pages est UN seul document ; les pages qui l'accompagnent (suite, \
bon de livraison, conditions generales, verso, page blanche) en font partie. \
Un fichier d'un seul document, ou une image, donne une seule entree.
- S'il y a plusieurs documents, tous les autres champs portent UNIQUEMENT \
sur le premier document de `decoupage` : les suivants seront lus separement.
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "type_document": {"type": "string", "enum": TYPES_DOCUMENT},
        "type_facture": {"type": "string",
                         "enum": [code for code, _libelle in TYPES_FACTURE]},
        "fournisseur": {
            "type": "object",
            "properties": {
                "nom": {"type": "string"},
                "ifu": {"type": "string"},
                "rccm": {"type": "string"},
                "adresse": {"type": "string"},
                "ville": {"type": "string"},
                "code_pays": {"type": "string"},
                "telephone": {"type": "string"},
                "email": {"type": "string"},
                "site_web": {"type": "string"},
                "compte_bancaire": {"type": "string"},
            },
            "required": ["nom", "ifu", "rccm", "adresse", "ville", "code_pays",
                         "telephone", "email", "site_web", "compte_bancaire"],
            "additionalProperties": False,
        },
        "numero_facture": {"type": "string"},
        "date_facture": {"type": "string"},
        "date_echeance": {"type": "string"},
        "reference_commande": {"type": "string"},
        "devise": {"type": "string"},
        "code_mecef": {"type": "string"},
        "nim_mecef": {"type": "string"},
        "montants_lignes_ttc": {"type": "boolean"},
        "montant_ht": {"type": "number"},
        "montant_tva": {"type": "number"},
        "montant_ttc": {"type": "number"},
        "taxes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nature": {"type": "string", "enum": NATURES_TAXE},
                    "libelle": {"type": "string"},
                    "taux": {"type": "number"},
                    "base": {"type": "number"},
                    "montant": {"type": "number"},
                },
                "required": ["nature", "libelle", "taux", "base", "montant"],
                "additionalProperties": False,
            },
        },
        "lignes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "libelle": {"type": "string"},
                    "quantite": {"type": "number"},
                    "prix_unitaire": {"type": "number"},
                    "remise_pct": {"type": "number"},
                    "montant_ht": {"type": "number"},
                    "taux_tva": {"type": "number"},
                    "compte_propose": {"type": "string"},
                    "categorie_depense": {"type": "string"},
                },
                "required": ["libelle", "quantite", "prix_unitaire",
                             "remise_pct", "montant_ht", "taux_tva",
                             "compte_propose", "categorie_depense"],
                "additionalProperties": False,
            },
        },
        "description_courte": {"type": "string"},
        "lisibilite": {"type": "string", "enum": ["bonne", "moyenne", "faible"]},
        "remarques": {"type": "string"},
        "decoupage": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "page_debut": {"type": "integer"},
                    "page_fin": {"type": "integer"},
                    "libelle": {"type": "string"},
                },
                "required": ["page_debut", "page_fin", "libelle"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["type_document", "type_facture", "fournisseur",
                 "numero_facture", "date_facture", "date_echeance",
                 "reference_commande", "devise", "code_mecef", "nim_mecef",
                 "montants_lignes_ttc", "montant_ht", "montant_tva",
                 "montant_ttc", "taxes", "lignes", "description_courte",
                 "lisibilite", "remarques", "decoupage"],
    "additionalProperties": False,
}


class ErreurLecture(UserError):
    """Echec apres une reponse de l'API : la lecture a ete facturee, ses
    jetons sont gardes pour le tableau de bord."""

    def __init__(self, message, jetons=None):
        super().__init__(message)
        self.jetons = jetons


def cout_estime(jetons):
    """Cout estime en dollars d'une lecture, 0 si le modele n'a pas de tarif
    connu. Le modele renvoye par l'API peut porter un suffixe : le tarif est
    celui du nom connu le plus long qui le prefixe."""
    jetons = jetons or {}
    modele = jetons.get('modele') or ''
    connus = [nom for nom in TARIFS if modele.startswith(nom)]
    if not connus:
        return 0.0
    entree, sortie, cache_lu = TARIFS[max(connus, key=len)]
    total = (
        (jetons.get('entree') or 0) * entree
        + (jetons.get('sortie') or 0) * sortie
        + (jetons.get('cache_lu') or 0) * cache_lu
        + (jetons.get('cache_ecrit') or 0) * entree * FACTEUR_ECRITURE_CACHE
    )
    return round(total / 1_000_000, 6)


def _preparer_image(contenu, mimetype):
    """Reduit (en JPEG) une photo trop lourde ou trop grande pour l'API ; une
    image dans les limites est envoyee telle quelle."""
    if mimetype == "image/gif":
        return contenu, mimetype
    try:
        cote = max(Image.open(io.BytesIO(contenu)).size)
    except Exception:  # noqa: BLE001 - image illisible : l'API tranchera
        return contenu, mimetype
    if len(contenu) <= IMAGE_POIDS_MAX and cote <= IMAGE_COTE_MAX:
        return contenu, mimetype
    try:
        reduite = image_process(
            contenu, size=(IMAGE_COTE_MAX, IMAGE_COTE_MAX), quality=85,
            output_format="JPEG")
    except Exception:  # noqa: BLE001 - on tente l'envoi de l'original
        _logger.warning("Reduction de l'image impossible, envoi de l'original", exc_info=True)
        return contenu, mimetype
    return reduite, "image/jpeg"


def _bloc_document(contenu, mimetype, nom_fichier):
    """Construit le bloc de contenu (PDF ou image) attendu par l'API."""
    mimetype = (mimetype or "").lower()
    type_bloc = TYPES_MIME.get(mimetype)
    if not type_bloc:
        raise UserError(_(
            "Le fichier « %(nom)s » (%(type)s) n'est pas pris en charge.\n"
            "Formats acceptes : PDF, JPG, PNG, GIF, WEBP.",
            nom=nom_fichier, type=mimetype or "?"))
    if type_bloc == "image":
        contenu, mimetype = _preparer_image(contenu, mimetype)
    return {
        "type": type_bloc,
        "source": {
            "type": "base64",
            "media_type": mimetype,
            "data": base64.b64encode(contenu).decode("ascii"),
        },
    }


def _appeler(client, parametres):
    """Appel en streaming, avec repli automatique cote serveur en cas de refus.

    Le repli (`fallbacks`) n'existe que dans les versions recentes du SDK :
    une version plus ancienne leve TypeError sur l'argument inconnu, on
    rejoue alors l'appel sans repli.
    """
    # Seule la construction de l'appel est protegee : une TypeError levee
    # pendant la lecture ne doit pas declencher un second appel (facture).
    try:
        gestionnaire = client.beta.messages.stream(
            betas=[BETA_FALLBACK], fallbacks="default", **parametres)
    except TypeError:
        _logger.info("SDK anthropic sans repli serveur : appel simple")
        gestionnaire = client.messages.stream(**parametres)
    with gestionnaire as flux:
        return flux.get_final_message()


def extraire(contenu, mimetype, nom_fichier, contexte, consigne_document,
             cle_api, modele=None, effort=None):
    """Extrait la facture ou le justificatif.

    :param bytes contenu: contenu brut du fichier
    :param str mimetype: type MIME du fichier
    :param str nom_fichier: nom du fichier (messages d'erreur)
    :param str contexte: description de la societe, plan comptable et
        categories de depense ; stable par societe, donc mis en cache
    :param str consigne_document: precision propre au document (facture
        fournisseur ou note de frais)
    :return: (donnees extraites, consommation de jetons)
    """
    if anthropic is None:
        raise UserError(_(
            "La bibliotheque Python « anthropic » n'est pas installee sur ce "
            "serveur. Ajoutez-la au fichier requirements.txt du depot."))
    if not cle_api:
        raise UserError(_(
            "Aucune cle API Anthropic n'est configuree.\n"
            "Comptabilite > Configuration > Parametres > Scan des factures (IA)."))

    client = anthropic.Anthropic(
        api_key=cle_api, timeout=DELAI_API, max_retries=NOUVELLES_TENTATIVES)
    parametres = {
        "model": modele or MODELE_DEFAUT,
        "max_tokens": MAX_TOKENS,
        "output_config": {
            "effort": effort or EFFORT_DEFAUT,
            "format": {"type": "json_schema", "schema": SCHEMA},
        },
        # Consigne + contexte societe : identiques d'un document a l'autre,
        # ils sont mis en cache pour ne payer le plan comptable qu'une fois.
        "system": [
            {"type": "text", "text": CONSIGNE},
            {"type": "text", "text": contexte,
             "cache_control": {"type": "ephemeral"}},
        ],
        "messages": [{
            "role": "user",
            "content": [
                _bloc_document(contenu, mimetype, nom_fichier),
                {"type": "text", "text": consigne_document},
            ],
        }],
    }

    try:
        reponse = _appeler(client, parametres)
    except anthropic.AuthenticationError as err:
        raise UserError(_("La cle API Anthropic est refusee : %s", err)) from err
    except anthropic.RateLimitError as err:
        raise UserError(_(
            "Limite de debit de l'API Anthropic atteinte, reessayez dans "
            "quelques minutes.")) from err
    except anthropic.APIStatusError as err:
        if err.status_code >= 500:
            _logger.exception("Echec de l'appel a l'API Anthropic")
        else:
            # Document refuse (trop gros, format...) : erreur d'utilisation.
            _logger.warning("Document refuse par l'API Anthropic : %s", err)
        raise UserError(_("L'API Anthropic a renvoye une erreur : %s", err)) from err
    except anthropic.APITimeoutError as err:
        raise UserError(_(
            "L'API Anthropic n'a pas repondu a temps : reessayez dans quelques "
            "instants.")) from err
    except anthropic.APIConnectionError as err:
        raise UserError(_(
            "Impossible de joindre l'API Anthropic depuis le serveur : %s",
            err)) from err

    # Compte avant les controles : une reponse inexploitable est facturee aussi.
    usage = reponse.usage
    jetons = {
        "modele": getattr(reponse, "model", parametres["model"]),
        "entree": usage.input_tokens,
        "sortie": usage.output_tokens,
        "cache_lu": getattr(usage, "cache_read_input_tokens", 0) or 0,
        "cache_ecrit": getattr(usage, "cache_creation_input_tokens", 0) or 0,
    }

    if reponse.stop_reason == "refusal":
        raise ErreurLecture(_(
            "Le modele a refuse de traiter ce document. Verifiez qu'il s'agit "
            "bien d'une facture ou d'un justificatif."), jetons)
    if reponse.stop_reason == "max_tokens":
        raise ErreurLecture(_(
            "Le document est trop long pour etre lu en une passe. Decoupez le "
            "PDF en fichiers plus petits."), jetons)

    texte = next((bloc.text for bloc in reponse.content if bloc.type == "text"), "")
    if not texte:
        raise ErreurLecture(_("L'API n'a renvoye aucun contenu exploitable."), jetons)
    try:
        donnees = json.loads(texte)
    except ValueError as err:
        raise ErreurLecture(_("Reponse de l'API illisible : %s", err), jetons) from err

    return donnees, jetons
