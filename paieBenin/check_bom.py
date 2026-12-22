
import os

files = [
    r"c:\Users\Lenevo\Desktop\Module odoo\code\mod\paieBenin\data\hr_payroll_data.xml",
    r"c:\Users\Lenevo\Desktop\Module odoo\code\mod\paieBenin\views\hr_payslip_views.xml",
    r"c:\Users\Lenevo\Desktop\Module odoo\code\mod\paieBenin\views\hr_contract_views.xml"
]

for f in files:
    print(f"File: {f}")
    try:
        with open(f, 'rb') as fd:
            content = fd.read()
            print(f"Prefix: {content[:20]!r}")
            if content.startswith(b'\xef\xbb\xbf'):
                print("BOM detected!")
            else:
                print("No BOM.")
    except Exception as e:
        print(f"Error: {e}")
