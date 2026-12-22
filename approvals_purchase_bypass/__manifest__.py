{
    'name': 'Approvals Purchase Bypass',
    'version': '1.0.0',
    'author': 'mchejrosey',
    'category': 'Purchases',
    'summary': 'Bypass vendor-required validation when creating RFQs from approvals (non-destructive minimal wrapper)',
    'description': 'Intercepts vendor-selection errors raised when creating RFQs from approval requests and shows a notification instead of failing. Does not add any supplier automatically.',
    'depends': ['base', 'approvals'],
    'data': [],
    'installable': True,
    'application': False,
}
