from odoo import models, fields, api, _
import logging

_logger = logging.getLogger(__name__)


class StockPicking(models.Model):
    _inherit = "stock.picking"

    def _get_sale_order_por_producto_fifo(self, product_id, qty_recibida):
        """
        Busca la orden de venta con cantidad pendiente de entrega (FIFO).
        qty_to_deliver no es stored en Odoo 19, filtramos en Python.
        Retorna: (sale_order, qty_pendiente) o (None, 0)
        """
        sale_lines = self.env['sale.order.line'].search([
            ('product_id', '=', product_id),
            ('order_id.state', 'in', ['sale', 'done']),
        ], order='order_id asc')

        # Filtramos en Python las que tienen cantidad pendiente de entregar
        pendientes = sale_lines.filtered(
            lambda l: (l.product_uom_qty - l.qty_delivered) > 0
        )

        if not pendientes:
            _logger.info(
                "No hay órdenes de venta pendientes para producto ID %s",
                product_id,
            )
            return None, 0

        sale_line = pendientes[0]
        sale_order = sale_line.order_id
        qty_pendiente = sale_line.product_uom_qty - sale_line.qty_delivered

        _logger.info(
            "FIFO: producto %s → venta %s (fecha: %s, pendiente: %s)",
            sale_line.product_id.name,
            sale_order.name,
            sale_order.date_order,
            qty_pendiente,
        )

        return sale_order, qty_pendiente

    def _get_ventas_desde_picking(self, picking):
        """
        Retorna dict {sale_order: [productos]} agrupado por orden de venta.

        Estrategias por orden de prioridad para cada move:
          1. purchase_line → sale_line_id (MTO directo)
          2. purchase_order → sale_id (solo si existe el campo)
          3. FIFO por producto: primera venta confirmada con qty pendiente
        """
        resultado = {}

        for move in picking.move_ids:
            purchase_line = move.purchase_line_id
            if not purchase_line:
                continue

            qty_recibida = move.quantity
            qty_pedida = purchase_line.product_qty

            if qty_recibida <= 0:
                continue

            sale_order = None

            # ── ESTRATEGIA 1: MTO — purchase_line tiene sale_line_id directo ──
            if hasattr(purchase_line, 'sale_line_id') and purchase_line.sale_line_id:
                sale_order = purchase_line.sale_line_id.order_id
                _logger.info(
                    "[E1-MTO] %s → venta %s",
                    move.product_id.name, sale_order.name,
                )

            # ── ESTRATEGIA 2: OC vinculada a una sola venta (sale_id) ─────────
            # Verificamos con hasattr porque en Odoo 19 este campo no existe siempre
            if not sale_order:
                purchase_order = picking.purchase_id
                if (
                    purchase_order
                    and hasattr(purchase_order, 'sale_id')
                    and purchase_order.sale_id
                ):
                    sale_order = purchase_order.sale_id
                    _logger.info(
                        "[E2-sale_id] %s → venta %s",
                        move.product_id.name, sale_order.name,
                    )

            # ── ESTRATEGIA 3: FIFO — primera venta con qty pendiente ──────────
            if not sale_order:
                sale_order, qty_pendiente = self._get_sale_order_por_producto_fifo(
                    move.product_id.id, qty_recibida
                )
                if sale_order:
                    _logger.info(
                        "[E3-FIFO] %s → venta %s (pendiente: %s, recibido: %s)",
                        move.product_id.name, sale_order.name,
                        qty_pendiente, qty_recibida,
                    )

            if not sale_order:
                _logger.info(
                    "Sin orden de venta para producto %s en picking %s — se omite.",
                    move.product_id.name, picking.name,
                )
                continue

            if sale_order not in resultado:
                resultado[sale_order] = []

            resultado[sale_order].append({
                "product_id": move.product_id.id,
                "cantidad": qty_recibida,
                "is_total": qty_recibida >= qty_pedida,
            })

        return resultado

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
            <p>Se ha validado la siguiente recepción de almacén con productos de tu orden de venta:</p>

            <table style="width:100%; border-collapse:collapse; margin: 10px 0;">
                <tr style="background:#f5f5f5;">
                    <td style="padding:8px; border:1px solid #ddd;"><strong>Recepción</strong></td>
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
                    <td style="padding:8px; border:1px solid #ddd;"><strong>Tu Orden de Venta</strong></td>
                    <td style="padding:8px; border:1px solid #ddd;">{sale_order.name}</td>
                </tr>
            </table>

            <h3 style="color:#333; margin-top:20px;">Tus Productos Recibidos</h3>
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
        """Publica mensaje en chatter y crea actividad en la orden de venta."""
        filas_html = self._build_productos_html(productos_email)

        body_chatter = f"""
        <div style="font-family: Arial, sans-serif;">
            <p>📦 <strong>Mercancía recibida en almacén para esta orden</strong></p>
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
                <tbody>{filas_html}</tbody>
            </table>
        </div>
        """

        # ── FIX: usar Markup para que Odoo no escape el HTML ──────────────
        from markupsafe import Markup

        sale_order.message_post(
            body=Markup(body_chatter),          # ← Markup evita el escape del HTML
            message_type='comment',
            subtype_xmlid='mail.mt_note',       # nota interna
            partner_ids=[vendedor.partner_id.id],
            author_id=self.env.ref('base.user_root').partner_id.id,
        )

        _logger.info(
            "Notificación en chatter publicada en %s para vendedor %s",
            sale_order.name, vendedor.name,
        )

        # ── Actividad pendiente ────────────────────────────────────────────
        activity_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        if not activity_type:
            activity_type = self.env['mail.activity.type'].search([], limit=1)

        if activity_type:
            parciales = [
                self.env['product.product'].browse(p['product_id']).display_name
                for p in productos_email if not p['is_total']
            ]
            nota = (
                f"Recepción {picking.name} validada."
                + (f" Productos parciales: {', '.join(parciales)}." if parciales else " Todo recibido completo.")
            )
            sale_order.activity_schedule(
                activity_type_id=activity_type.id,
                summary=f'📦 Mercancía recibida - {picking.name}',
                note=nota,
                user_id=vendedor.id,
            )

            _logger.info(
                "Actividad creada en %s asignada a %s",
                sale_order.name, vendedor.name,
            )

    def _send_email_vendedor(self, picking, sale_order, vendedor, productos_email):
        """Envía el correo al vendedor usando el servidor SMTP de la empresa."""
        if not vendedor or not vendedor.email:
            _logger.warning(
                "Vendedor sin email en picking %s", picking.name
            )
            return

        company = picking.company_id or self.env.company
        mail_server = self.env['ir.mail_server'].sudo().search(
            [('company_ids', 'in', company.id)], limit=1
        )
        if not mail_server:
            mail_server = self.env['ir.mail_server'].sudo().search([], limit=1)

        body_html = self._build_email_body(picking, sale_order, productos_email)

        mail_vals = {
            'subject': f'Recepción de productos para tu venta - {picking.name}',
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
                "Correo enviado a %s (%s) para picking %s - venta %s",
                vendedor.name, vendedor.email, picking.name, sale_order.name,
            )
        except Exception as e:
            _logger.exception(
                "Error al enviar correo picking %s venta %s: %s",
                picking.name, sale_order.name, str(e),
            )

    def button_validate(self):
        res = super().button_validate()

        for picking in self:
            if picking.picking_type_code != 'incoming':
                continue

            ventas_productos = self._get_ventas_desde_picking(picking)

            if not ventas_productos:
                _logger.info(
                    "No se encontraron órdenes de venta para picking %s",
                    picking.name,
                )
                continue

            _logger.info(
                "Picking %s → %d orden(es) de venta: %s",
                picking.name,
                len(ventas_productos),
                [so.name for so in ventas_productos.keys()],
            )

            for sale_order, productos_email in ventas_productos.items():
                vendedor = sale_order.user_id

                if not vendedor:
                    _logger.info(
                        "Orden %s sin vendedor asignado, se omite.",
                        sale_order.name,
                    )
                    continue

                self._send_email_vendedor(picking, sale_order, vendedor, productos_email)
                self._notify_chatter_sale_order(picking, sale_order, vendedor, productos_email)

        return res