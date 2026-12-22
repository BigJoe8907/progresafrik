from odoo import models, api, fields, _

class ReportRapportCA(models.AbstractModel):
    _name = 'report.rapport_ca.report_ca_template'
    _description = 'Rapport CA par Caissier'

    @api.model
    def _get_report_values(self, docids, data=None):
        if not data or 'form_data' not in data:
            return {}

        form = data['form_data']
        filter_type = form.get('filter_type') or 'date_order'
        # Les datetimes arrivent en chaine UTC apres le passage par le client.
        date_start = fields.Datetime.to_datetime(form['date_start'])
        date_end = fields.Datetime.to_datetime(form['date_end'])

        # Bornes exprimees dans le fuseau de l'utilisateur (pour l'affichage
        # et pour le filtre sur la date de normalisation, qui est un Date).
        date_start_local = fields.Datetime.context_timestamp(self, date_start)
        date_end_local = fields.Datetime.context_timestamp(self, date_end)

        domain = [('state', 'in', ['paid', 'done', 'invoiced'])]
        if filter_type == 'normalization_date':
            # normalization_date est un champ Date : on compare sur les jours.
            # Les commandes non normalisees (champ vide) sont exclues d'office.
            domain += [
                ('normalization_date', '>=', date_start_local.date()),
                ('normalization_date', '<=', date_end_local.date()),
            ]
            filter_label = _('par date de normalisation')
        else:
            domain += [
                ('date_order', '>=', date_start),
                ('date_order', '<=', date_end),
            ]
            filter_label = _('par date de commande')
        orders = self.env['pos.order'].search(domain)

        global_totals = {
            'ventes': {'ca_ht': 0.0, 'tva': 0.0, 'ca_ttc': 0.0, 'qty': 0.0, 'marge': 0.0},
            'avoirs': {'ca_ht': 0.0, 'tva': 0.0, 'ca_ttc': 0.0, 'qty': 0.0, 'marge': 0.0},
            'net': {'ca_ht': 0.0, 'tva': 0.0, 'ca_ttc': 0.0, 'qty': 0.0, 'marge': 0.0},
        }

        # Grouper les donnees
        cashiers_data = {}
        for order in orders:
            # Identifier caissier
            if hasattr(order, 'employee_id') and order.employee_id:
                cashier_id = order.employee_id.id
                cashier_name = order.employee_id.name
            else:
                cashier_id = order.user_id.id
                cashier_name = order.user_id.name
            
            if not cashier_name:
                cashier_name = _('Inconnu')

            if cashier_id not in cashiers_data:
                cashiers_data[cashier_id] = {
                    'name': cashier_name,
                    'categories': {},
                    'total_ventes': {
                        'ca_ht': 0.0, 'tva': 0.0, 'ca_ttc': 0.0, 'qty': 0.0, 'marge': 0.0
                    },
                    'total_avoirs': {
                        'ca_ht': 0.0, 'tva': 0.0, 'ca_ttc': 0.0, 'qty': 0.0, 'marge': 0.0
                    },
                    'total_general': {
                        'ca_ht': 0.0, 'tva': 0.0, 'ca_ttc': 0.0, 'qty': 0.0, 'marge': 0.0
                    }
                }
            
            c_data = cashiers_data[cashier_id]

            for line in order.lines:
                # Categorie du produit
                categ = line.product_id.categ_id
                categ_id = categ.id if categ else 0
                categ_name = categ.name if categ else _('Sans Famille')
                
                if hasattr(categ, 'code') and getattr(categ, 'code'):
                    code_famille = str(getattr(categ, 'code'))
                else:
                    code_famille = str(categ_id) if categ_id else ""

                if categ_id not in c_data['categories']:
                    c_data['categories'][categ_id] = {
                        'code_famille': code_famille,
                        'name': categ_name,
                        'ca_ht': 0.0,
                        'tva': 0.0,
                        'ca_ttc': 0.0,
                        'qty': 0.0,
                        'marge': 0.0,
                    }
                
                cat = c_data['categories'][categ_id]
                
                # Calculs
                ca_ht = line.price_subtotal
                ca_ttc = line.price_subtotal_incl
                tva = ca_ttc - ca_ht
                qty = line.qty
                
                # Marge
                marge = 0.0
                if hasattr(line, 'margin'):
                    marge = line.margin
                else:
                    cost = line.product_id.standard_price * qty
                    marge = ca_ht - cost

                # Ajouter a la categorie
                cat['ca_ht'] += ca_ht
                cat['tva'] += tva
                cat['ca_ttc'] += ca_ttc
                cat['qty'] += qty
                cat['marge'] += marge

                # Totaux generaux locaux
                if qty >= 0:
                    c_data['total_ventes']['ca_ht'] += ca_ht
                    c_data['total_ventes']['tva'] += tva
                    c_data['total_ventes']['ca_ttc'] += ca_ttc
                    c_data['total_ventes']['qty'] += qty
                    c_data['total_ventes']['marge'] += marge
                    
                    # Globaux
                    global_totals['ventes']['ca_ht'] += ca_ht
                    global_totals['ventes']['tva'] += tva
                    global_totals['ventes']['ca_ttc'] += ca_ttc
                    global_totals['ventes']['qty'] += qty
                    global_totals['ventes']['marge'] += marge
                else:
                    c_data['total_avoirs']['ca_ht'] += abs(ca_ht)
                    c_data['total_avoirs']['tva'] += abs(tva)
                    c_data['total_avoirs']['ca_ttc'] += abs(ca_ttc)
                    c_data['total_avoirs']['qty'] += abs(qty)
                    c_data['total_avoirs']['marge'] += abs(marge)
                    
                    # Globaux
                    global_totals['avoirs']['ca_ht'] += abs(ca_ht)
                    global_totals['avoirs']['tva'] += abs(tva)
                    global_totals['avoirs']['ca_ttc'] += abs(ca_ttc)
                    global_totals['avoirs']['qty'] += abs(qty)
                    global_totals['avoirs']['marge'] += abs(marge)

        # Calcul des totaux nets globaux (Ventes - Avoirs)
        for key in ['ca_ht', 'tva', 'ca_ttc', 'qty', 'marge']:
            global_totals['net'][key] = global_totals['ventes'][key] - global_totals['avoirs'][key]

        # Calculer le % de marge
        for c_id, c_data in cashiers_data.items():
            # Calcul des totaux nets locaux (Ventes - Avoirs)
            for key in ['ca_ht', 'tva', 'ca_ttc', 'qty', 'marge']:
                c_data['total_general'][key] = c_data['total_ventes'][key] - c_data['total_avoirs'][key]

            for cat_id, cat in c_data['categories'].items():
                cat['pourcentage_marge'] = (cat['marge'] / cat['ca_ht'] * 100) if cat['ca_ht'] else 0.0
            
            c_data['total_ventes']['pourcentage_marge'] = (c_data['total_ventes']['marge'] / c_data['total_ventes']['ca_ht'] * 100) if c_data['total_ventes']['ca_ht'] else 0.0
            c_data['total_avoirs']['pourcentage_marge'] = (c_data['total_avoirs']['marge'] / c_data['total_avoirs']['ca_ht'] * 100) if c_data['total_avoirs']['ca_ht'] else 0.0
            c_data['total_general']['pourcentage_marge'] = (c_data['total_general']['marge'] / c_data['total_general']['ca_ht'] * 100) if c_data['total_general']['ca_ht'] else 0.0

            c_data['categories'] = sorted(list(c_data['categories'].values()), key=lambda x: x['code_famille'])

        now = fields.Datetime.now()
        tz_now = fields.Datetime.context_timestamp(self, now)
        print_time = tz_now.strftime('%d/%m/%Y à %H:%M:%S')

        return {
            'doc_ids': docids,
            'doc_model': 'rapport.ca.wizard',
            'filter_type': filter_type,
            'filter_label': filter_label,
            'date_start': date_start_local.date(),
            'date_end': date_end_local.date(),
            'cashiers_data': list(cashiers_data.values()),
            'global_totals': global_totals,
            'print_time': print_time,
        }
