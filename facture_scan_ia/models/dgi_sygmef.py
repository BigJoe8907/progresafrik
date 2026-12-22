# -*- coding: utf-8 -*-
"""Verification d'une facture normalisee (Benin) aupres de la DGI.

La DGI ne publie pas d'API de verification : le module interroge son
formulaire public https://sygmef.impots.bj/verification (code MECeF/DGI et
NIM de la machine), comme le ferait un utilisateur, puis lit la page de
resultat. Aucune logique Odoo ici.
"""
import logging
import re
import time

import requests
from lxml import html

_logger = logging.getLogger(__name__)

URL = 'https://sygmef.impots.bj'
# (connexion, lecture) en secondes : une plateforme hors service est vite reperee.
DELAI = (5, 15)
ENTETES = {'User-Agent': 'Odoo (verification de factures normalisees)'}
LONGUEUR_CODE = 24
# Apres une panne reseau, la plateforme n'est pas rappelee pendant ce delai :
# un lot de documents n'attend pas la meme panne a chaque document.
PAUSE_APRES_PANNE = 60
_derniere_panne = [None]


class ServiceIndisponible(Exception):
    """La plateforme de la DGI n'a pas pu etre interrogee."""


class ReponseInattendue(ServiceIndisponible):
    """La plateforme a repondu par une page qui n'est pas un resultat de
    verification (maintenance, page modifiee)."""


class FormulaireRenvoye(ReponseInattendue):
    """La plateforme a renvoye le formulaire de verification : elle a refuse
    la saisie (NIM absent, format du code ou du NIM)."""


def normaliser_code(code):
    """Code MECeF/DGI sans separateur, en majuscules (24 caracteres)."""
    return re.sub(r'[^0-9A-Za-z]', '', code or '').upper()


def code_affiche(code):
    """Code par groupes de 4, comme sur la facture : ABCD-EFGH-..."""
    brut = normaliser_code(code)
    return '-'.join(brut[i:i + 4] for i in range(0, len(brut), 4))


def normaliser_nim(nim):
    return re.sub(r'[^0-9A-Za-z]', '', nim or '').upper()


def chiffres(identifiant):
    """Chiffres d'un IFU, pour comparer deux saisies."""
    return re.sub(r'\D', '', identifiant or '')


def montant(texte):
    """Montant affiche par la DGI : « *1.250.000 », « *0,00 », « *118.000 FCFA »."""
    trouve = re.search(r'-?\d[\d.\s\u00a0]*(?:,\d+)?', texte or '')
    if not trouve:
        return None
    brut = re.sub(r'[.\s\u00a0]', '', trouve.group()).replace(',', '.')
    try:
        return float(brut)
    except ValueError:
        return None


def _texte(element):
    return ' '.join(element.text_content().split())


def _etiquette(element):
    return _texte(element).replace('\u2019', "'").rstrip(':').strip().lower()


def lire_resultat(contenu):
    """Lit la page de resultat de la verification.

    :param contenu: page HTML (str de preference, ou bytes)
    :return: {'trouvee': False} ou, si la facture est trouvee, ses
        elements : nom et IFU du vendeur, IFU et nom de l'acheteur, total
        (None s'il n'a pas pu etre lu), code, NIM, compteurs, date et heure,
        contenu du QR code.
    :raises ReponseInattendue: page qui n'est pas un resultat
    """
    if isinstance(contenu, str):
        # lxml refuse une chaine qui annonce son propre encodage.
        contenu = re.sub(r'^\s*<\?xml[^>]*\?>', '', contenu)
    try:
        document = html.fromstring(contenu)
    except (ValueError, TypeError) as err:
        raise ReponseInattendue(f"page illisible : {err}") from err
    # Le texte des scripts et des styles n'est pas celui de la page.
    for element in document.xpath('//script|//style'):
        element.drop_tree()
    texte = _texte(document).lower()
    if 'facture non trouv' in texte:
        return {'trouvee': False}
    if 'facture trouv' not in texte:
        if document.xpath('//input[@name="signature"]'):
            raise FormulaireRenvoye("la plateforme SyGMEF a renvoye le formulaire de verification")
        raise ReponseInattendue("la plateforme SyGMEF n'a pas renvoye de resultat de verification")

    # Lignes « etiquette : valeur » de la facture affichee.
    valeurs = {}
    for ligne in document.xpath('//div[contains(concat(" ", normalize-space(@class), " "), " row ")]'):
        colonnes = ligne.xpath('./div[contains(@class, "col-xs-")]')
        if len(colonnes) == 2:
            valeurs.setdefault(_etiquette(colonnes[0]), _texte(colonnes[1]))

    # Contenu du QR code : F;NIM;CODE;IFU du vendeur;AAAAMMJJHHMMSS
    qr = next((alt for alt in document.xpath('//img/@alt') if alt.startswith('F;')), '')
    morceaux = qr.split(';') if qr.count(';') == 4 else [''] * 5

    # Nom du vendeur : premiere ligne en gras centree (le code MECeF, plus
    # bas, est en grands caracteres).
    entetes = document.xpath(
        '//div[contains(concat(" ", normalize-space(@class), " "), " bold ")'
        ' and contains(concat(" ", normalize-space(@class), " "), " center ")'
        ' and not(contains(@class, "font-large"))]')
    total = next((valeurs[cle] for cle in ('total', 'total ttc', 'montant total') if cle in valeurs), None)
    return {
        'trouvee': True,
        'nom_vendeur': _texte(entetes[0]) if entetes else '',
        'ifu_vendeur': valeurs.get('ifu') or morceaux[3],
        'ifu_acheteur': valeurs.get("ifu de l'acheteur", ''),
        'nom_acheteur': valeurs.get("nom de l'acheteur", ''),
        'total': montant(total) if total is not None else None,
        'code': code_affiche(morceaux[2]) if morceaux[2] else '',
        'nim': valeurs.get('mecef nim') or morceaux[1],
        'compteurs': valeurs.get('mecef compteurs', ''),
        'heure': valeurs.get('mecef heure', ''),
        'qr': qr,
    }


def _decoder(reponse):
    """Texte de la page : UTF-8 (celui du site), sinon l'encodage annonce."""
    try:
        return reponse.content.decode('utf-8')
    except UnicodeDecodeError:
        return reponse.content.decode(getattr(reponse, 'encoding', None) or 'latin-1', errors='replace')


def verifier(code, nim, delai=DELAI):
    """Verifie une facture normalisee sur la plateforme SyGMEF.

    :return: voir `lire_resultat`
    :raises ServiceIndisponible: plateforme injoignable
    :raises ReponseInattendue: reponse qui n'est pas un resultat
    """
    panne = _derniere_panne[0]
    if panne is not None and time.monotonic() - panne < PAUSE_APRES_PANNE:
        raise ServiceIndisponible("plateforme injoignable il y a moins d'une minute")
    try:
        with requests.Session() as session:
            session.headers.update(ENTETES)
            # Le formulaire est protege par un jeton anti-falsification lie
            # au cookie de session : on le lit sur la page avant d'envoyer.
            page = session.get(f'{URL}/verification', timeout=delai)
            page.raise_for_status()
            jeton = html.fromstring(_decoder(page)).xpath(
                '//input[@name="__RequestVerificationToken"]/@value')
            if not jeton:
                raise ReponseInattendue("formulaire de verification introuvable")
            reponse = session.post(f'{URL}/Verification/Verification', data={
                '__RequestVerificationToken': jeton[0],
                'signature': code_affiche(code),
                'mrc': normaliser_nim(nim),
            }, timeout=delai)
            reponse.raise_for_status()
    except requests.RequestException as err:
        _derniere_panne[0] = time.monotonic()
        _logger.info("Plateforme SyGMEF injoignable : %s", err)
        raise ServiceIndisponible(str(err)) from err
    _derniere_panne[0] = None
    return lire_resultat(_decoder(reponse))
