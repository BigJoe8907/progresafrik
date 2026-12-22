# -*- coding: utf-8 -*-
#############################################################################
#
#    Beyondata Solution Pvt. Ltd.
#
#    Copyright (C) Beyondata Solution Pvt. Ltd.(<http://beyondatagroup.com/>)
#    Author: Beyondata Solution Pvt. Ltd.(<http://beyondatagroup.com/>)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
#############################################################################
{
    "name": "POS Payment Reference & Details",
    "summary": """
        add payment reference and other details in point of sale
        """,
    "description": """
        add payment reference and other details in point of sale
    """,
    "author": "BeyonData Solutions Private Limited",
    "website": "https://www.beyondatagroup.com",
    "category": "point_of_sale",
    "version": "1.0",
    "sequence": 1,
    "license": "OPL-1",
    # "price": "26.78",
    "price": "19.39",
    "currency": "EUR",
    "depends": ["point_of_sale"],
    "data": [
        "views/views.xml",
    ],
    "assets": {
        "point_of_sale._assets_pos": [
            'bd_pos_payment_reference/static/src/app/pos_payment_screen.js',
            "bd_pos_payment_reference/static/src/xml/pos_payment_reference.xml",
            "bd_pos_payment_reference/static/src/popup/two_input_popup.js",
            "bd_pos_payment_reference/static/src/popup/two_input_popup.xml",
            "bd_pos_payment_reference/static/src/app/pos_paymet_reference.js",
        ],
    },
    # 'images': ['static/description/banner.gif'],
    'images': ['static/description/banner_50%.gif'],
    "live_test_url": "https://www.beyondatagroup.com/contactus",
    "installable": True,
    "auto_install": False,
    "application": True,
}
