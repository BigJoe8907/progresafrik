{
    "name": "Vendor Bill from Receipt",
    "version": "19.0.1.4.0",
    "category": "Inventory/Inventory",
    "summary": "Upload the vendor invoice on a receipt to get a draft bill",
    "description": """
Vendor Bill from Receipt
========================

Lets an inventory receipt that was encoded directly in Inventory (without a
purchase order) be turned into a vendor bill in one step, so the accounting
entries are posted from the receipt itself.

* A *Create Vendor Bill* button on validated incoming transfers.
* A wizard pre-filled with the received quantities, the last vendor price,
  the purchase taxes and the account driven by the product category.
* The scanned vendor invoice can be uploaded and is attached to the bill.
* The receipt and the bill are linked both ways through smart buttons, and a
  receipt can only be billed once.

Receipts coming from a purchase order are left untouched: they keep the
standard purchase billing flow.
""",
    "author": "Usage Interne",
    "license": "LGPL-3",
    "depends": [
        "stock",
        "account",
        "stock_account",
    ],
    "data": [
        "security/ir.model.access.csv",
        "wizard/stock_receipt_bill_wizard_views.xml",
        "views/stock_picking_views.xml",
        "views/account_move_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "stock_receipt_vendor_bill/static/src/js/upload_flow.js",
            "stock_receipt_vendor_bill/static/src/js/receipt_bill_uploader.js",
            "stock_receipt_vendor_bill/static/src/js/receipt_bill_upload_action.js",
            "stock_receipt_vendor_bill/static/src/xml/receipt_bill_uploader.xml",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}
