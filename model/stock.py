from odoo import models, fields, api, _
import logging

_logger = logging.getLogger(__name__)


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _get_vendedor_desde_picking(self, picking):
        """
        Busca el vendedor con dos estrategias:
        1. Si el picking viene de una orden de compra vinculada a una venta (sale_id)
        2. Si no, busca órdenes de venta por producto, ordenadas por fecha (FIFO)
        Retorna: (sale_order, vendedor) o (None, None)
        """
        sale_order = None

        # ── ESTRATEGIA 1: picking → purchase → sale_id ──────────────────
        purchase_order = picking.purchase_id
        if purchase_order and purchase_order.sale_id:
            sale_order = purchase_order.sale_id
            _logger.info(
                "Vendedor encontrado por sale_id directo: %s → %s",
                purchase_order.name,
                sale_order.name,
            )

        # ── ESTRATEGIA 2: Buscar por productos en órdenes de venta (FIFO) ─
        if not sale_order:
            productos_picking = picking.move_ids.mapped('product_id')

            if productos_picking:
                sale_lines = self.env['sale.order.line'].search([
                    ('product_id', 'in', productos_picking.ids),
                    ('order_id.state', 'in', ['sale', 'done']),
                ], order='order_id asc')

                if sale_lines:
                    sale_order = sale_lines[0].order_id
                    _logger.info(
                        "Vendedor encontrado por producto FIFO: %s",
                        sale_order.name,
                    )

        if not sale_order:
            return None, None

        vendedor = sale_order.user_id
        return sale_order, vendedor

    def _build_productos_html(self, productos_email):
        """Construye las filas HTML de productos (reutilizable en correo y chatter)."""
        filas_html = ""
        for p in productos_email:
            product = self.env['product.product'].browse(p['product_id'])
            estado = "✅ Completo" if p['is_total'] else "⚠️ Parcial"
            color = "#e8f5e9" if p['is_total'] else "#fff8e1"
            filas_html += f"""
                <tr style="background:{color};">
                    <td style="padding:8px; border:1px solid #ddd;">{product.display_name}</td>
                    <td style="padding:8px; border:1px solid #ddd; text-align:center;">{p['cantidad']}</td>
                    <td style="padding:8px; border:1px solid #ddd; text-align:center;">{estado}</td>
                </tr>
            """
        return filas_html

    def _build_email_body(self, picking, sale_order, productos_email):
        """Construye el HTML completo del correo."""
        filas_html = self._build_productos_html(productos_email)

        return f"""
        <div style="font-family: Arial, sans-serif; max-width: 650px; margin: auto;">
            <h2 style="color: #1565c0;">📦 Recepción de Mercancía Validada</h2>
            <p>Estimado/a <strong>{sale_order.user_id.name if sale_order else 'Vendedor'}</strong>,</p>
            <p>Se ha validado la siguiente recepción de almacén:</p>

            <table style="width:100%; border-collapse:collapse; margin: 10px 0;">
                <tr style="background:#f5f5f5;">
                    <td style="padding:8px; border:1px solid #ddd;"><strong>Referencia</strong></td>
                    <td style="padding:8px; border:1px solid #ddd;">{picking.name}</td>
                </tr>
                <tr>
                    <td style="padding:8px; border:1px solid #ddd;"><strong>Proveedor</strong></td>
                    <td style="padding:8px; border:1px solid #ddd;">{picking.partner_id.name or '-'}</td>
                </tr>
                <tr style="background:#f5f5f5;">
                    <td style="padding:8px; border:1px solid #ddd;"><strong>Orden de Compra</strong></td>
                    <td style="padding:8px; border:1px solid #ddd;">{picking.purchase_id.name if picking.purchase_id else '-'}</td>
                </tr>
                <tr>
                    <td style="padding:8px; border:1px solid #ddd;"><strong>Orden de Venta</strong></td>
                    <td style="padding:8px; border:1px solid #ddd;">{sale_order.name if sale_order else '-'}</td>
                </tr>
            </table>

            <h3 style="color:#333; margin-top:20px;">Productos Recibidos</h3>
            <table style="width:100%; border-collapse:collapse;">
                <thead>
                    <tr style="background:#1565c0; color:white;">
                        <th style="padding:8px; border:1px solid #ddd; text-align:left;">Producto</th>
                        <th style="padding:8px; border:1px solid #ddd;">Cantidad</th>
                        <th style="padding:8px; border:1px solid #ddd;">Estado</th>
                    </tr>
                </thead>
                <tbody>
                    {filas_html}
                </tbody>
            </table>

            <p style="margin-top:20px; color:#555;">
                Por favor tome las acciones necesarias según corresponda.
            </p>
            <p><strong>{picking.company_id.name}</strong></p>
        </div>
        """

    def _notify_chatter_sale_order(self, picking, sale_order, vendedor, productos_email):
        """
        Publica un mensaje en el chatter de la orden de venta
        y notifica al vendedor con una actividad pendiente.
        """
        filas_html = self._build_productos_html(productos_email)

        # ── 1. Mensaje en el chatter de la orden de venta ──────────────
        body_chatter = f"""
        <div style="font-family: Arial, sans-serif;">
            <p>📦 <strong>Mercancía recibida en almacén</strong></p>
            <table style="width:100%; border-collapse:collapse;">
                <tr style="background:#f5f5f5;">
                    <td style="padding:6px; border:1px solid #ddd;"><strong>Recepción</strong></td>
                    <td style="padding:6px; border:1px solid #ddd;">{picking.name}</td>
                </tr>
                <tr>
                    <td style="padding:6px; border:1px solid #ddd;"><strong>Proveedor</strong></td>
                    <td style="padding:6px; border:1px solid #ddd;">{picking.partner_id.name or '-'}</td>
                </tr>
                <tr style="background:#f5f5f5;">
                    <td style="padding:6px; border:1px solid #ddd;"><strong>Orden de Compra</strong></td>
                    <td style="padding:6px; border:1px solid #ddd;">{picking.purchase_id.name if picking.purchase_id else '-'}</td>
                </tr>
            </table>

            <br/>
            <table style="width:100%; border-collapse:collapse;">
                <thead>
                    <tr style="background:#1565c0; color:white;">
                        <th style="padding:6px; border:1px solid #ddd; text-align:left;">Producto</th>
                        <th style="padding:6px; border:1px solid #ddd;">Cantidad</th>
                        <th style="padding:6px; border:1px solid #ddd;">Estado</th>
                    </tr>
                </thead>
                <tbody>
                    {filas_html}
                </tbody>
            </table>
        </div>
        """

        # Posteamos en el chatter mencionando al vendedor para que reciba notificación
        sale_order.message_post(
            body=body_chatter,
            subject=f'Recepción Validada - {picking.name}',
            message_type='comment',
            subtype_xmlid='mail.mt_note',        # nota interna (no sale al cliente)
            partner_ids=[vendedor.partner_id.id], # menciona al vendedor → notificación en Odoo
            author_id=self.env.ref('base.user_root').partner_id.id,
        )

        _logger.info(
            "Notificación en chatter publicada en %s para vendedor %s",
            sale_order.name,
            vendedor.name,
        )

        # ── 2. Actividad pendiente para el vendedor ─────────────────────
        # Buscamos el tipo de actividad "To Do" (tarea)
        activity_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        if not activity_type:
            activity_type = self.env['mail.activity.type'].search([], limit=1)

        if activity_type:
            # Resumen de productos parciales para la actividad
            parciales = [
                self.env['product.product'].browse(p['product_id']).display_name
                for p in productos_email if not p['is_total']
            ]
            nota = (
                f"Recepción {picking.name} validada."
                + (f" Productos con entrega parcial: {', '.join(parciales)}." if parciales else " Todos los productos recibidos completos.")
            )

            sale_order.activity_schedule(
                activity_type_id=activity_type.id,
                summary=f'📦 Mercancía recibida - {picking.name}',
                note=nota,
                user_id=vendedor.id,
            )

            _logger.info(
                "Actividad creada en %s asignada a %s",
                sale_order.name,
                vendedor.name,
            )

    def _send_email_vendedor(self, picking, sale_order, vendedor, productos_email):
        """Envía el correo al vendedor usando el servidor SMTP de la empresa."""

        if not vendedor or not vendedor.email:
            _logger.warning(
                "No se pudo enviar correo: vendedor sin email en picking %s",
                picking.name,
            )
            return

        company = picking.company_id or self.env.company

        mail_server = self.env['ir.mail_server'].sudo().search([
            ('company_ids', 'in', company.id),
        ], limit=1)
        if not mail_server:
            mail_server = self.env['ir.mail_server'].sudo().search([], limit=1)

        body_html = self._build_email_body(picking, sale_order, productos_email)

        mail_vals = {
            'subject': f'Recepción Validada - {picking.name}',
            'email_from': company.email or (mail_server.smtp_user if mail_server else ''),
            'email_to': vendedor.email,
            'body_html': body_html,
            'auto_delete': True,
        }

        try:
            mail = self.env['mail.mail'].sudo().create(mail_vals)
            if mail_server:
                mail.sudo().with_context(mail_server_id=mail_server.id).send()
            else:
                mail.sudo().send()
            _logger.info(
                "Correo enviado a vendedor %s (%s) para picking %s",
                vendedor.name,
                vendedor.email,
                picking.name,
            )
        except Exception as e:
            _logger.exception(
                "Error al enviar correo para picking %s: %s",
                picking.name,
                str(e),
            )

    def button_validate(self):
        res = super().button_validate()

        for picking in self:
            if picking.picking_type_code != 'incoming':
                continue

            productos_email = []

            for move in picking.move_ids:
                purchase_line = move.purchase_line_id
                if not purchase_line:
                    continue

                qty_recibida = move.quantity
                qty_pedida = purchase_line.product_qty

                if qty_recibida <= 0:
                    continue

                productos_email.append({
                    "product_id": move.product_id.id,
                    "cantidad": qty_recibida,
                    "is_total": qty_recibida >= qty_pedida,
                })

            if not productos_email:
                continue

            sale_order, vendedor = self._get_vendedor_desde_picking(picking)

            if not vendedor:
                _logger.info(
                    "No se encontró vendedor para picking %s, no se envía correo.",
                    picking.name,
                )
                continue

            # ── Correo externo al vendedor ──────────────────────────────
            self._send_email_vendedor(picking, sale_order, vendedor, productos_email)

            # ── Notificación interna en la orden de venta ───────────────
            if sale_order:
                self._notify_chatter_sale_order(picking, sale_order, vendedor, productos_email)

        return res