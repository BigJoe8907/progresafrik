from odoo import models, fields, api
import qrcode
import base64
from io import BytesIO

class AccountMove(models.Model):
   _inherit = 'account.move'
   
   secu_qr_code_image = fields.Binary(string="QR Code Image", compute='_compute_secu_qr_code_image')
   
   @api.depends('secu_qrcode')
   def _compute_secu_qr_code_image(self):
       for record in self:
           print(f"Processing record {record.id}, secu_qrcode: {record.secu_qrcode}")
           if record.secu_qrcode:
               qr = qrcode.QRCode(
                   version=1,
                   error_correction=qrcode.constants.ERROR_CORRECT_L,
                   box_size=10,
                   border=4
               )
               qr.add_data(record.secu_qrcode)
               qr.make(fit=True)
               
               img = qr.make_image()
               buffer = BytesIO()
               img.save(buffer, format='PNG')
               record.secu_qr_code_image = base64.b64encode(buffer.getvalue())
           else:
               record.secu_qr_code_image = False
