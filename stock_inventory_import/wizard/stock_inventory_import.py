# -*- coding: utf-8 -*-
import base64
import csv
import io
import logging
import re
import unicodedata

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

try:
    import openpyxl
except ImportError:  # pragma: no cover
    openpyxl = None


# --------------------------------------------------------------------------
# Utilitaires de normalisation
# --------------------------------------------------------------------------

def normalize_key(value):
    """Normalise un libellé d'en-tête : sans accent, sans séparateur, en majuscules."""
    if value is None:
        return ''
    text = unicodedata.normalize('NFKD', str(value).strip())
    text = ''.join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r'[^A-Za-z0-9]', '', text)
    return text.upper()


def parse_float(value):
    """Convertit une cellule en float. Gère « 1 234,56 » et « 1.234,56 ». None si illisible."""
    if value is None or value == '':
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    text = text.replace('\u00a0', '').replace(' ', '')
    if ',' in text and '.' in text:
        # Le dernier séparateur rencontré est le séparateur décimal
        if text.rfind(',') > text.rfind('.'):
            text = text.replace('.', '').replace(',', '.')
        else:
            text = text.replace(',', '')
    else:
        text = text.replace(',', '.')
    try:
        return float(text)
    except ValueError:
        return None


def extract_bracket_code(value):
    """Extrait REF d'un libellé du type « [REF] Nom » ou « [REF]Nom »."""
    if not value:
        return None
    match = re.match(r'^\s*\[([^\]]+)\]', str(value))
    return match.group(1).strip() if match else None


# Libellés de colonnes reconnus, normalisés via normalize_key()
COLUMN_ALIASES = {
    'code': {
        'REFERENCE', 'REF', 'REFERENCEINTERNE', 'DEFAULTCODE', 'CODE',
        'CODEARTICLE', 'CODEPRODUIT', 'INTERNALREFERENCE',
        'PRODUCTIDDEFAULTCODE', 'PRODUCTDEFAULTCODE',
    },
    'barcode': {'BARCODE', 'CODEBARRE', 'CODEBARRES', 'EAN', 'EAN13'},
    'name': {
        'NAME', 'NOM', 'PRODUIT', 'PRODUCT', 'ARTICLE', 'DESIGNATION',
        'LIBELLE', 'PRODUCTID', 'NOMDUPRODUIT',
    },
    'quantity': {
        'COMPTAGE', 'QUANTITE', 'QTE', 'QTY', 'QUANTITY', 'QUANTITECOMPTEE',
        'INVENTORYQUANTITY', 'COUNTEDQUANTITY', 'STOCK', 'QUANTITEPHYSIQUE',
        'QUANTITEREELLE',
    },
    'location': {
        'EMPLACEMENT', 'LOCATION', 'LOCATIONID', 'EMPLACEMENTID',
        'STOCKLOCATION', 'LIEU',
    },
    'lot': {
        'LOT', 'NUMEROLOT', 'NOLOT', 'LOTID', 'LOTSERIE', 'LOTNUMBER',
        'SERIE', 'SERIAL', 'NUMEROSERIE',
    },
}


class StockInventoryImportLine(models.TransientModel):
    _name = 'stock.inventory.import.line'
    _description = "Ligne du rapport d'import d'inventaire"
    _order = 'sequence, id'

    wizard_id = fields.Many2one('stock.inventory.import.wizard', ondelete='cascade', required=True)
    sequence = fields.Integer()
    source = fields.Char(string="Origine")
    row_number = fields.Integer(string="Ligne")
    raw_code = fields.Char(string="Référence lue")
    raw_name = fields.Char(string="Libellé lu")
    # « Product Unit » depuis Odoo 18 ; « Product Unit of Measure » avant.
    quantity = fields.Float(string="Quantité comptée", digits='Product Unit')
    product_id = fields.Many2one('product.product', string="Produit")
    location_id = fields.Many2one('stock.location', string="Emplacement")
    state = fields.Selection(
        [('ok', "Importée"), ('warning', "Avertissement"), ('error', "Erreur")],
        string="Statut",
    )
    message = fields.Char(string="Message")


class StockInventoryImportWizard(models.TransientModel):
    _name = 'stock.inventory.import.wizard'
    _description = "Import d'inventaire physique"

    # ---------------------------------------------------------------- champs
    state = fields.Selection(
        [('config', "Configuration"), ('done', "Terminé")],
        default='config',
        readonly=True,
    )

    warehouse_id = fields.Many2one(
        'stock.warehouse',
        string="Entrepôt",
        required=True,
        default=lambda self: self._default_warehouse(),
    )
    allowed_location_ids = fields.Many2many(
        'stock.location',
        compute='_compute_allowed_location_ids',
        string="Emplacements autorisés",
    )
    location_id = fields.Many2one(
        'stock.location',
        string="Emplacement par défaut",
        required=True,
        domain="[('id', 'in', allowed_location_ids)]",
        default=lambda self: self._default_location(),
        help="Emplacement appliqué aux lignes du fichier qui n'en précisent pas.",
    )

    file_data = fields.Binary(string="Fichier", required=True, attachment=False)
    file_name = fields.Char(string="Nom du fichier")

    match_by = fields.Selection(
        [
            ('auto', "Automatique (référence, puis code-barres, puis nom)"),
            ('default_code', "Référence interne uniquement"),
            ('barcode', "Code-barres uniquement"),
            ('name', "Nom du produit uniquement"),
        ],
        string="Rapprochement des produits",
        default='auto',
        required=True,
    )
    aggregate_duplicates = fields.Boolean(
        string="Cumuler les doublons",
        default=True,
        help="Si un même produit apparaît plusieurs fois pour le même emplacement, "
             "les quantités sont additionnées. Sinon, la dernière ligne lue l'emporte.",
    )
    skip_zero = fields.Boolean(
        string="Ignorer les lignes à 0",
        default=False,
        help="Attention : une ligne à 0 est un comptage valide qui met le stock à zéro. "
             "Ne cochez que si les 0 de votre fichier signifient « non compté ».",
    )
    auto_apply = fields.Boolean(
        string="Appliquer immédiatement",
        default=False,
        help="Valide l'inventaire dès l'import et génère les mouvements de stock. "
             "Laissez décoché pour contrôler les écarts avant application.",
    )

    # ------------------------------------------------------------- résultats
    line_ids = fields.One2many('stock.inventory.import.line', 'wizard_id', string="Rapport")
    quant_ids = fields.Many2many('stock.quant', string="Quants générés")
    count_ok = fields.Integer(string="Lignes importées", readonly=True)
    count_warning = fields.Integer(string="Avertissements", readonly=True)
    count_error = fields.Integer(string="Erreurs", readonly=True)
    summary = fields.Text(string="Synthèse", readonly=True)

    # ------------------------------------------------------------- défauts
    @api.model
    def _default_warehouse(self):
        return self.env['stock.warehouse'].search(
            [('company_id', '=', self.env.company.id)], limit=1)

    @api.model
    def _default_location(self):
        warehouse = self._default_warehouse()
        return warehouse.lot_stock_id if warehouse else False

    @api.depends('warehouse_id')
    def _compute_allowed_location_ids(self):
        location_model = self.env['stock.location']
        for wizard in self:
            if wizard.warehouse_id:
                wizard.allowed_location_ids = location_model.search([
                    ('id', 'child_of', wizard.warehouse_id.view_location_id.id),
                    ('usage', '=', 'internal'),
                ])
            else:
                wizard.allowed_location_ids = location_model.browse()

    @api.onchange('warehouse_id')
    def _onchange_warehouse_id(self):
        for wizard in self:
            if wizard.warehouse_id:
                wizard.location_id = wizard.warehouse_id.lot_stock_id

    # ------------------------------------------------------- lecture fichier
    def _read_file(self):
        """Retourne une liste de tuples (nom_feuille, lignes), où chaque
        ligne est un couple (numéro dans le fichier, cellules).

        Le numéro est celui du fichier d'origine, pas celui de la ligne
        après filtrage des lignes vides : le rapport d'import renvoie ainsi
        au bon endroit dans le tableur."""
        self.ensure_one()
        content = base64.b64decode(self.file_data)
        extension = (self.file_name or '').lower().rsplit('.', 1)[-1]

        if extension in ('xlsx', 'xlsm'):
            return self._read_xlsx(content)
        if extension in ('csv', 'txt'):
            return self._read_csv(content)
        if extension == 'xls':
            raise UserError(_(
                "Le format .xls (Excel 97-2003) n'est pas pris en charge. "
                "Enregistrez le fichier au format .xlsx ou .csv."))
        raise UserError(_(
            "Extension de fichier non reconnue (%s). Formats acceptés : .xlsx, .csv.",
            extension or _("aucune")))

    def _read_xlsx(self, content):
        if openpyxl is None:
            raise UserError(_(
                "La bibliothèque Python « openpyxl » est requise pour lire les fichiers "
                "XLSX. Installez-la sur le serveur (pip3 install openpyxl) puis "
                "redémarrez le service Odoo, ou convertissez votre fichier en CSV."))
        try:
            workbook = openpyxl.load_workbook(
                io.BytesIO(content), read_only=True, data_only=True)
        except Exception as error:
            raise UserError(_("Fichier XLSX illisible : %s", error))

        sheets = []
        for sheet in workbook.worksheets:
            rows = []
            for number, row in enumerate(
                    sheet.iter_rows(values_only=True), start=1):
                cells = list(row)
                if any(cell not in (None, '') for cell in cells):
                    rows.append((number, cells))
            if rows:
                sheets.append((sheet.title, rows))
        workbook.close()
        if not sheets:
            raise UserError(_("Le fichier ne contient aucune donnée exploitable."))
        return sheets

    def _read_csv(self, content):
        text = None
        for encoding in ('utf-8-sig', 'utf-8', 'cp1252', 'latin-1'):
            try:
                text = content.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise UserError(_("Encodage du fichier CSV non reconnu."))

        sample = text[:4096]
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=';,\t|')
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ';' if sample.count(';') >= sample.count(',') else ','

        rows = [
            (number, row)
            for number, row in enumerate(
                csv.reader(io.StringIO(text), delimiter=delimiter), start=1)
            if any(cell.strip() for cell in row)
        ]
        if not rows:
            raise UserError(_("Le fichier CSV est vide."))
        return [(self.file_name or 'CSV', rows)]

    # ------------------------------------------------- détection des colonnes
    @api.model
    def _detect_columns(self, header_row):
        """Retourne {role: index} à partir d'une ligne d'en-tête."""
        mapping = {}
        for index, cell in enumerate(header_row):
            key = normalize_key(cell)
            if not key:
                continue
            for role, aliases in COLUMN_ALIASES.items():
                if key in aliases and role not in mapping:
                    mapping[role] = index
        return mapping

    # ------------------------------------------------- résolution des données
    @api.model
    def _storable_domain(self):
        """Domaine des produits stockables.

        Odoo 18 a remplacé type='product' par le booléen is_storable ;
        on détecte le champ présent plutôt que de figer une version.
        """
        if 'is_storable' in self.env['product.product']._fields:
            return [('is_storable', '=', True)]
        return [('type', '=', 'product')]

    def _resolve_product(self, code, name, cache):
        """Retourne (product, message_erreur)."""
        cache_key = (code or '', name or '')
        if cache_key in cache:
            return cache[cache_key]

        product_model = self.env['product.product']
        # Les produits d'une autre société ne doivent jamais être candidats :
        # sans ce filtre, un même code présent dans deux sociétés rend le
        # rapprochement ambigu et la ligne est rejetée.
        base_domain = self._storable_domain() + [
            ('company_id', 'in', [False, self.env.company.id])]
        product = product_model.browse()
        error = None

        # « =ilike » sans joker = égalité insensible à la casse : le fichier
        # de comptage écrit rarement les références comme la base.
        candidates = []
        if self.match_by in ('auto', 'default_code') and code:
            candidates.append(('default_code', '=', code))
            candidates.append(('default_code', '=ilike', code))
        if self.match_by in ('auto', 'barcode') and code:
            candidates.append(('barcode', '=', code))
        if self.match_by == 'barcode' and not code and name:
            candidates.append(('barcode', '=', name))
        if self.match_by in ('auto', 'name') and name:
            candidates.append(('name', '=', name))
            candidates.append(('name', '=ilike', name))

        for field_name, operator, value in candidates:
            found = product_model.search(
                base_domain + [(field_name, operator, value)])
            if len(found) == 1:
                product = found
                break
            if len(found) > 1:
                error = _("%s valeurs de produit correspondent à « %s » (%s). "
                          "Le rapprochement est ambigu.", len(found), value, field_name)
                break

        if not product and not error:
            error = _("Aucun produit stockable ne correspond à « %s ».", code or name)

        cache[cache_key] = (product, error)
        return cache[cache_key]

    def _resolve_location(self, raw_location, cache):
        """Retourne (location, message_erreur). Chaîne vide -> emplacement par défaut."""
        if not raw_location:
            return self.location_id, None
        key = str(raw_location).strip()
        if key in cache:
            return cache[key]

        allowed = self.allowed_location_ids
        location = allowed.filtered(lambda loc: loc.complete_name == key)
        if not location:
            location = allowed.filtered(lambda loc: loc.name == key)
        if not location:
            location = allowed.filtered(
                lambda loc: normalize_key(loc.complete_name) == normalize_key(key))

        if len(location) == 1:
            cache[key] = (location, None)
        elif len(location) > 1:
            cache[key] = (self.env['stock.location'], _(
                "Plusieurs emplacements de l'entrepôt portent le nom « %s ».", key))
        else:
            cache[key] = (self.env['stock.location'], _(
                "L'emplacement « %s » est introuvable dans l'entrepôt %s.",
                key, self.warehouse_id.display_name))
        return cache[key]

    def _resolve_lot(self, raw_lot, product, cache):
        lot_model = self.env['stock.lot']
        if not raw_lot:
            return lot_model.browse(), None
        key = (product.id, str(raw_lot).strip())
        if key in cache:
            return cache[key]
        lot = lot_model.search([
            ('name', '=', key[1]),
            ('product_id', '=', product.id),
            ('company_id', 'in', [self.env.company.id, False]),
        ], limit=1)
        if not lot:
            lot = lot_model.create({
                'name': key[1],
                'product_id': product.id,
                'company_id': self.env.company.id,
            })
        cache[key] = (lot, None)
        return cache[key]

    # ------------------------------------------------------------ traitement
    def action_import(self):
        self.ensure_one()
        if not self.file_data:
            raise UserError(_("Veuillez sélectionner un fichier."))

        sheets = self._read_file()
        product_cache = {}
        location_cache = {}
        lot_cache = {}
        report = []
        counted = {}          # (product_id, location_id, lot_id) -> quantité
        sequence = 0

        for sheet_name, rows in sheets:
            header_index = None
            columns = {}
            for index, (_number, row) in enumerate(rows[:10]):
                candidate = self._detect_columns(row)
                if 'quantity' in candidate and (
                        'code' in candidate or 'barcode' in candidate or 'name' in candidate):
                    header_index = index
                    columns = candidate
                    break

            if header_index is None:
                sequence += 1
                report.append({
                    'sequence': sequence,
                    'source': sheet_name,
                    'state': 'error',
                    'message': _(
                        "Aucune ligne d'en-tête exploitable trouvée dans les 10 premières "
                        "lignes. Il faut au minimum une colonne de quantité (COMPTAGE, "
                        "QUANTITE...) et une colonne d'identification (REFERENCE, "
                        "CODE BARRE ou NOM)."),
                })
                continue

            for row_number, row in rows[header_index + 1:]:
                sequence += 1
                entry = {
                    'sequence': sequence,
                    'source': sheet_name,
                    'row_number': row_number,
                }

                def cell(role):
                    index = columns.get(role)
                    if index is None or index >= len(row):
                        return None
                    value = row[index]
                    if isinstance(value, str):
                        value = value.strip()
                    # Ne pas écrire « value or None » : un comptage à 0 est
                    # une valeur légitime (mise à zéro du stock) que ce
                    # raccourci transformait en « quantité illisible ».
                    return None if value in (None, '') else value

                raw_code = cell('code') or cell('barcode')
                raw_name = cell('name')
                if not raw_code and raw_name:
                    raw_code = extract_bracket_code(raw_name)
                if raw_name:
                    bracket = extract_bracket_code(raw_name)
                    if bracket:
                        raw_name = re.sub(r'^\s*\[[^\]]+\]\s*', '', raw_name)

                entry['raw_code'] = raw_code
                entry['raw_name'] = raw_name

                quantity = parse_float(cell('quantity'))
                if quantity is None:
                    entry.update(state='error', message=_("Quantité absente ou illisible."))
                    report.append(entry)
                    continue
                entry['quantity'] = quantity

                if self.skip_zero and not quantity:
                    entry.update(state='warning', message=_("Ligne à 0 ignorée (option activée)."))
                    report.append(entry)
                    continue

                if not raw_code and not raw_name:
                    entry.update(state='error', message=_("Aucun identifiant produit sur la ligne."))
                    report.append(entry)
                    continue

                product, error = self._resolve_product(raw_code, raw_name, product_cache)
                if error:
                    entry.update(state='error', message=error)
                    report.append(entry)
                    continue
                entry['product_id'] = product.id

                location, error = self._resolve_location(cell('location'), location_cache)
                if error:
                    entry.update(state='error', message=error)
                    report.append(entry)
                    continue
                entry['location_id'] = location.id

                lot = self.env['stock.lot'].browse()
                raw_lot = cell('lot')
                if raw_lot:
                    lot, error = self._resolve_lot(raw_lot, product, lot_cache)
                    if error:
                        entry.update(state='error', message=error)
                        report.append(entry)
                        continue
                elif product.tracking != 'none':
                    entry['state'] = 'warning'
                    entry['message'] = _(
                        "Produit suivi par %s : aucun lot/série indiqué, le comptage "
                        "est affecté au quant sans lot.", product.tracking)

                key = (product.id, location.id, lot.id or False)
                if key in counted and self.aggregate_duplicates:
                    counted[key] += quantity
                    entry.setdefault('state', 'warning')
                    entry['message'] = _("Doublon cumulé avec une ligne précédente.")
                else:
                    counted[key] = quantity

                entry.setdefault('state', 'ok')
                report.append(entry)

        if not counted:
            self.write({
                'state': 'done',
                'line_ids': [(5, 0, 0)] + [(0, 0, values) for values in report],
                'count_ok': 0,
                'count_warning': sum(1 for r in report if r.get('state') == 'warning'),
                'count_error': sum(1 for r in report if r.get('state') == 'error'),
                'summary': _("Aucune ligne n'a pu être importée. Consultez le rapport ci-dessous."),
            })
            return self._reopen()

        quants = self._write_quants(counted)

        if self.auto_apply:
            quants.action_apply_inventory()

        self.write({
            'state': 'done',
            'line_ids': [(5, 0, 0)] + [(0, 0, values) for values in report],
            'quant_ids': [(6, 0, quants.ids)],
            'count_ok': sum(1 for r in report if r.get('state') == 'ok'),
            'count_warning': sum(1 for r in report if r.get('state') == 'warning'),
            'count_error': sum(1 for r in report if r.get('state') == 'error'),
            'summary': self._build_summary(len(counted), report),
        })
        return self._reopen()

    def _write_quants(self, counted):
        """Crée ou met à jour les quants en mode inventaire."""
        self.ensure_one()
        quant_model = self.env['stock.quant'].with_context(inventory_mode=True)
        quants = quant_model.browse()

        for (product_id, location_id, lot_id), quantity in counted.items():
            domain = [
                ('product_id', '=', product_id),
                ('location_id', '=', location_id),
                ('lot_id', '=', lot_id or False),
                ('package_id', '=', False),
                ('owner_id', '=', False),
            ]
            quant = quant_model.search(domain, limit=1)
            values = {
                'inventory_quantity': quantity,
                # Indispensable : l'onchange qui positionne ce booléen dans
                # l'interface ne se déclenche pas lors d'une écriture ORM.
                'inventory_quantity_set': True,
            }
            if quant:
                quant.write(values)
            else:
                values.update({
                    'product_id': product_id,
                    'location_id': location_id,
                    'lot_id': lot_id or False,
                })
                quant = quant_model.create(values)
            quants |= quant
        return quants

    def _build_summary(self, quant_count, report):
        errors = sum(1 for r in report if r.get('state') == 'error')
        warnings = sum(1 for r in report if r.get('state') == 'warning')
        parts = [
            _("%s quant(s) mis à jour dans l'entrepôt %s.",
              quant_count, self.warehouse_id.display_name),
        ]
        if errors:
            parts.append(_("%s ligne(s) en erreur n'ont pas été importées.", errors))
        if warnings:
            parts.append(_("%s avertissement(s) à vérifier.", warnings))
        if self.auto_apply:
            parts.append(_("L'inventaire a été appliqué : les mouvements de stock sont générés."))
        else:
            parts.append(_(
                "Les quantités sont enregistrées comme « comptées ». Ouvrez les ajustements "
                "d'inventaire et cliquez sur Appliquer pour valider les écarts."))
        return '\n'.join(parts)

    def _reopen(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _("Import d'inventaire physique"),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_open_quants(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Ajustements d'inventaire importés"),
            'res_model': 'stock.quant',
            'view_mode': '%s,form' % self._list_view_tag(),
            'domain': [('id', 'in', self.quant_ids.ids)],
            'context': {'inventory_mode': True},
        }

    @api.model
    def _list_view_tag(self):
        """« list » à partir d'Odoo 18, « tree » avant."""
        selection = self.env['ir.ui.view']._fields['type'].selection
        keys = [item[0] for item in selection] if isinstance(selection, (list, tuple)) else []
        return 'list' if 'list' in keys else 'tree'
