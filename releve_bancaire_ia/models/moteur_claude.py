# -*- coding: utf-8 -*-
"""Extraction d'un releve bancaire par l'API Claude (Anthropic).

N'est appelee que lorsque la lecture deterministe n'est pas applicable
(scan, photo, PDF image, banque au format inconnu) ou qu'elle n'a pas boucle.

Le fichier est transmis a l'API Anthropic : c'est le seul chemin ou les
donnees bancaires sortent du serveur Odoo.
"""
import base64
import datetime as dt
import json
import logging
import os

from odoo.exceptions import UserError
from odoo.tools.translate import _

_logger = logging.getLogger(__name__)

try:
    import anthropic
except ImportError:  # pragma: no cover - dependance optionnelle
    anthropic = None

MODELE_DEFAUT = "claude-opus-5"
EFFORT_DEFAUT = "medium"
MAX_TOKENS = 32000

TYPES_IMAGE = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

CONSIGNE = """Tu extrais les ecritures d'un releve de compte bancaire.

Regles imperatives :
- Une entree par ligne d'operation du releve, dans l'ordre d'apparition.
- `montant` est SIGNE : negatif pour un debit (sortie), positif pour un credit
  (entree). N'utilise jamais deux colonnes separees.
- Si le releve affiche une colonne de solde progressif, reporte-la dans `solde`
  et mets `soldes_disponibles` a true. Sinon mets 0 dans `solde` et
  `soldes_disponibles` a false.
- Ne recopie PAS la ligne « solde a l'ouverture » parmi les operations : son
  montant va dans `solde_initial`.
- Recopie les totaux debit / credit et le solde de cloture imprimes sur le
  releve. `total_debits` est un nombre positif.
- Les montants sont des nombres sans separateur de milliers.
- `date` et `date_valeur` au format AAAA-MM-JJ. Chaine vide si absente.
- `numero_cheque` : numero porte par la colonne « cheque » du releve, ou, a
  defaut de colonne dediee, le numero lisible dans le libelle (CHQ 1234567,
  CHEQUE N 1234567). Chaine vide pour toute operation qui n'est pas un
  cheque. Ne recopie jamais une reference d'operation a la place.
- Ne devine aucun chiffre : si une valeur est illisible, laisse le libelle
  intact et signale-le dans le libelle plutot que d'inventer un montant.
"""

SCHEMA = {
    "type": "object",
    "properties": {
        "solde_initial": {"type": "number"},
        "solde_final": {"type": "number"},
        "total_debits": {"type": "number"},
        "total_credits": {"type": "number"},
        "soldes_disponibles": {"type": "boolean"},
        "devise": {"type": "string"},
        "lignes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "date": {"type": "string"},
                    "date_valeur": {"type": "string"},
                    "libelle": {"type": "string"},
                    "reference": {"type": "string"},
                    "numero_cheque": {"type": "string"},
                    "montant": {"type": "number"},
                    "solde": {"type": "number"},
                },
                "required": ["date", "date_valeur", "libelle", "reference",
                             "numero_cheque", "montant", "solde"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["solde_initial", "solde_final", "total_debits",
                 "total_credits", "soldes_disponibles", "devise", "lignes"],
    "additionalProperties": False,
}


def _bloc_document(contenu, nom_fichier):
    """Construit le bloc de contenu adapte au type de fichier."""
    donnees = base64.b64encode(contenu).decode("ascii")
    extension = os.path.splitext(nom_fichier)[1].lower()
    if extension == ".pdf":
        return {
            "type": "document",
            "source": {"type": "base64", "media_type": "application/pdf",
                       "data": donnees},
        }
    if extension in TYPES_IMAGE:
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": TYPES_IMAGE[extension],
                       "data": donnees},
        }
    raise UserError(_(
        "Format de fichier non pris en charge : %s.\n"
        "Formats acceptes : PDF, JPG, PNG, GIF, WEBP.", extension or nom_fichier))


def _to_date(txt):
    if not txt:
        return None
    try:
        return dt.datetime.strptime(txt.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def lire(contenu, nom_fichier, cle_api, modele=None, effort=None):
    """Extrait le releve via l'API Claude.

    Renvoie le meme dictionnaire que le parseur deterministe, enrichi des
    totaux declares sur le releve.
    """
    if anthropic is None:
        raise UserError(_(
            "La bibliotheque Python « anthropic » n'est pas installee sur ce "
            "serveur. Ajoutez-la au fichier requirements.txt du depot, ou "
            "n'utilisez que des PDF texte (lecture deterministe)."))
    if not cle_api:
        raise UserError(_(
            "Aucune cle API Anthropic n'est configuree.\n"
            "Comptabilite > Configuration > Parametres > Import de releves (IA)."))

    client = anthropic.Anthropic(api_key=cle_api)
    message = [{
        "role": "user",
        "content": [
            _bloc_document(contenu, nom_fichier),
            {"type": "text", "text": CONSIGNE},
        ],
    }]

    try:
        # streaming impose au-dela de ~16k tokens de sortie (delai HTTP)
        with client.messages.stream(
            model=modele or MODELE_DEFAUT,
            max_tokens=MAX_TOKENS,
            output_config={
                "effort": effort or EFFORT_DEFAUT,
                "format": {"type": "json_schema", "schema": SCHEMA},
            },
            messages=message,
        ) as flux:
            reponse = flux.get_final_message()
    except anthropic.APIError as err:
        _logger.exception("Echec de l'appel a l'API Anthropic")
        raise UserError(_("L'API Anthropic a renvoye une erreur : %s", err)) from err

    if reponse.stop_reason == "refusal":
        raise UserError(_(
            "Le modele a refuse de traiter ce document. Verifiez qu'il s'agit "
            "bien d'un releve bancaire, ou saisissez les lignes manuellement."))
    if reponse.stop_reason == "max_tokens":
        raise UserError(_(
            "Le releve est trop volumineux pour etre extrait en une passe. "
            "Decoupez le PDF et importez-le en plusieurs fois."))

    texte = next((bloc.text for bloc in reponse.content if bloc.type == "text"), "")
    if not texte:
        raise UserError(_("L'API n'a renvoye aucun contenu exploitable."))
    donnees = json.loads(texte)

    lignes = []
    for brut in donnees.get("lignes", []):
        date = _to_date(brut.get("date"))
        if not date:
            continue
        lignes.append({
            "date": date,
            "date_valeur": _to_date(brut.get("date_valeur")),
            "libelle": (brut.get("libelle") or "").strip(),
            "reference": (brut.get("reference") or "").strip(),
            "numero_cheque": (brut.get("numero_cheque") or "").strip(),
            "montant": brut.get("montant") or 0.0,
            "solde": brut.get("solde") if donnees.get("soldes_disponibles") else None,
        })
    if not lignes:
        raise UserError(_(
            "Aucune operation n'a pu etre extraite de ce fichier. Verifiez la "
            "lisibilite du document."))

    return {
        "lignes": lignes,
        "soldes_disponibles": bool(donnees.get("soldes_disponibles")),
        "solde_initial": donnees.get("solde_initial") or 0.0,
        "solde_final_declare": donnees.get("solde_final"),
        "total_debits_declare": donnees.get("total_debits"),
        "total_credits_declare": donnees.get("total_credits"),
        "jetons": {
            "entree": reponse.usage.input_tokens,
            "sortie": reponse.usage.output_tokens,
        },
    }
