from odoo import models, fields, api


class ComprasState(models.Model):
    _inherit = "purchase.order"
    _description = "Estado de orden de compra"


    state_recepcion = fields.Selection(
        [
            ('parcial', 'Recepción Parcial'),
            ('recepcionado', 'Recepcionado'),
            ('devuelto', 'Devuelto'),  # opcional
        ], string="Estado de recepcion"
    )


    def _compute_entrega_state(self):
        """Calcula y actualiza el estado de recepción según el estado de los pickings."""
        for order in self:
            group = self.id
            if not group:
                continue

            pickings = self.env["stock.picking"].search([('purchase_id', '=', group)])
            if not pickings:
                continue

            done_count = 0
            cancelled_count = 0
            partial = False

            for picking in pickings:
                if picking.state == 'done':
                    done_count += 1
                elif picking.state in ('assigned', 'confirmed', 'waiting'):
                    partial = True
                elif picking.state == 'cancel':
                    cancelled_count += 1

            # Lógica corregida fuera del bucle
            if cancelled_count == len(pickings):
                order.state_recepcion = 'devuelto'
            elif done_count == len(pickings):
                order.state_recepcion = 'recepcionado'
            elif done_count > 0 or partial:
                order.state_recepcion = 'parcial'
            else:
                order.state_recepcion = 'pendiente'



    def open_wizard_descuento(self):
        self.ensure_one()
        return {
            'name': 'Aplicar Descuento',
            'type': 'ir.actions.act_window',
            'res_model': 'wizard.descuento.compras',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'compra_id': self.id,
            },
        }




class StockPicking(models.Model):
    _inherit = 'stock.picking'

    def button_validate(self):
        res = super().button_validate()
        if self.purchase_id:
            purchase_order = self.env['purchase.order'].search([('id', '=', self.purchase_id.id)], limit=1)
            if purchase_order:
                purchase_order._compute_entrega_state()
        return res

    def action_cancel(self):
        res = super().action_cancel()
        if self.purchase_id:
            purchase_order = self.env['purchase.order'].search([('id', '=', self.purchase_id.id)], limit=1)
            if purchase_order:
                purchase_order._compute_entrega_state()
        return res
