{
    "name": "journaux comptables",
    "version": "1.8",
    "category": "Custom",
    "summary": "Modification des journaux comptables",
    'depends': ['account'],
    'data': [
        "security/ir.model.access.csv",
        'data/ir_sequence_fund_transfer.xml',
        'views/fund_transfer_views.xml',
        'reports/fund_transfer_report.xml',
    ],
    "installable": True
}

