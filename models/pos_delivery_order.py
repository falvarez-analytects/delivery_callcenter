# -*- coding: utf-8 -*-
import json
import logging
import math
import uuid
from datetime import datetime

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


# ─── Haversine Distance Utility ─────────────────────────────────────────────────

def haversine_distance(lat1, lon1, lat2, lon2):
    """
    Calcula la distancia en kilómetros entre dos puntos GPS usando
    la fórmula de Haversine.
    """
    R = 6371.0  # Radio de la Tierra en kilómetros

    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return R * c


def point_in_polygon(lat, lon, polygon_coords):
    """
    Verifica si un punto (lat, lon) cae dentro de un polígono.
    Algoritmo Ray-Casting.
    """
    poly = [(p[1], p[0]) for p in polygon_coords]
    n = len(poly)
    inside = False
    x, y = lat, lon
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


# ─── Order Line Model ────────────────────────────────────────────────────────────

class PosDeliveryOrderLine(models.Model):
    _name = 'pos.delivery.order.line'
    _description = 'Línea de Pedido de Delivery'
    _order = 'sequence, id'

    sequence = fields.Integer(string='Secuencia', default=10)
    order_id = fields.Many2one(
        comodel_name='pos.delivery.order',
        string='Pedido',
        required=True,
        ondelete='cascade',
    )
    product_id = fields.Many2one(
        comodel_name='product.product',
        string='Producto',
        required=True,
        domain=[('available_in_pos', '=', True), ('sale_ok', '=', True)],
    )
    product_uom_id = fields.Many2one(
        comodel_name='uom.uom',
        string='Unidad de Medida',
        related='product_id.uom_id',
        readonly=True,
    )
    qty = fields.Float(
        string='Cantidad',
        required=True,
        default=1.0,
        digits='Product Unit of Measure',
    )
    price_unit = fields.Float(
        string='Precio Unitario',
        digits='Product Price',
    )
    discount = fields.Float(
        string='Descuento (%)',
        digits='Discount',
        default=0.0,
    )
    price_subtotal = fields.Float(
        string='Subtotal',
        compute='_compute_price_subtotal',
        store=True,
        digits='Product Price',
    )
    note = fields.Char(string='Nota / Personalización')
    tax_ids = fields.Many2many(
        comodel_name='account.tax',
        string='Impuestos',
        related='product_id.taxes_id',
        readonly=True,
    )

    @api.depends('qty', 'price_unit', 'discount')
    def _compute_price_subtotal(self):
        for line in self:
            base = line.qty * line.price_unit
            line.price_subtotal = base * (1 - line.discount / 100.0)

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if not self.product_id:
            self.price_unit = 0.0
            return
        pricelist = self.order_id.pricelist_id
        if pricelist:
            price = pricelist._get_product_price(
                self.product_id,
                self.qty or 1.0,
                currency=pricelist.currency_id,
            )
        else:
            price = self.product_id.lst_price
        self.price_unit = price

    @api.onchange('qty')
    def _onchange_qty(self):
        if self.product_id and self.order_id.pricelist_id:
            pricelist = self.order_id.pricelist_id
            self.price_unit = pricelist._get_product_price(
                self.product_id,
                self.qty or 1.0,
                currency=pricelist.currency_id,
            )


# ─── Main Delivery Order Model ───────────────────────────────────────────────────

class PosDeliveryOrder(models.Model):
    _name = 'pos.delivery.order'
    _description = 'Pedido de Delivery (Call Center)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name desc'
    _rec_name = 'name'

    name = fields.Char(
        string='Referencia',
        required=True,
        copy=False,
        readonly=True,
        default='/',
        tracking=True,
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Empresa',
        required=True,
        default=lambda self: self.env.company,
    )

    partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Cliente',
        required=True,
        tracking=True,
        index=True,
    )
    partner_phone = fields.Char(
        string='Teléfono',
        related='partner_id.phone',
        readonly=True,
    )
    delivery_address_id = fields.Many2one(
        comodel_name='res.partner',
        string='Dirección de Entrega',
        domain="[('id', 'child_of', partner_id)]",
        tracking=True,
    )
    delivery_address_street = fields.Char(
        string='Calle / Dirección Completa',
        compute='_compute_delivery_address_fields',
        store=True,
    )
    delivery_latitude = fields.Float(
        string='Latitud de Entrega',
        digits=(10, 7),
        compute='_compute_delivery_address_fields',
        store=True,
    )
    delivery_longitude = fields.Float(
        string='Longitud de Entrega',
        digits=(10, 7),
        compute='_compute_delivery_address_fields',
        store=True,
    )
    delivery_notes = fields.Text(
        string='Notas de Entrega',
        help='Instrucciones especiales: piso, referencia, portón, etc.',
    )

    pos_config_id = fields.Many2one(
        comodel_name='pos.config',
        string='Sucursal POS Asignada',
        domain=[('delivery_enabled', '=', True)],
        tracking=True,
    )
    pos_session_id = fields.Many2one(
        comodel_name='pos.session',
        string='Sesión POS',
        compute='_compute_pos_session_id',
        store=False,
    )
    pricelist_id = fields.Many2one(
        comodel_name='product.pricelist',
        string='Lista de Precios',
        tracking=True,
    )
    pos_order_id = fields.Many2one(
        comodel_name='pos.order',
        string='Orden POS Generada',
        readonly=True,
        copy=False,
    )

    distance_km = fields.Float(
        string='Distancia al POS (km)',
        digits=(10, 2),
        readonly=True,
    )
    assignment_method = fields.Selection(
        selection=[
            ('radius', 'Radio Haversine'),
            ('polygon', 'Polígono de Zona'),
            ('manual', 'Asignación Manual'),
        ],
        string='Método de Asignación',
        readonly=True,
        default='manual',
    )

    order_line_ids = fields.One2many(
        comodel_name='pos.delivery.order.line',
        inverse_name='order_id',
        string='Líneas del Pedido',
        copy=True,
    )

    amount_untaxed = fields.Float(
        string='Base Imponible',
        compute='_compute_amounts',
        store=True,
        digits='Product Price',
    )
    amount_tax = fields.Float(
        string='Impuestos',
        compute='_compute_amounts',
        store=True,
        digits='Product Price',
    )
    amount_total = fields.Float(
        string='Total',
        compute='_compute_amounts',
        store=True,
        tracking=True,
        digits='Product Price',
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        string='Moneda',
        compute='_compute_currency_id',
        store=True,
    )

    delivery_route_id = fields.Many2one(
        comodel_name='pos.delivery.route',
        string='Ruta Asignada',
        readonly=True,
        tracking=True,
    )

    state = fields.Selection(
        selection=[
            ('draft', 'Borrador'),
            ('confirmed', 'Confirmado'),
            ('assigned', 'Asignado a Ruta'),
            ('en_ruta', 'En Camino'),
            ('delivered', 'Entregado'),
            ('cancel', 'Cancelado'),
        ],
        string='Estado',
        default='draft',
        required=True,
        tracking=True,
        index=True,
    )

    date_order = fields.Datetime(
        string='Fecha del Pedido',
        default=fields.Datetime.now,
        required=True,
    )
    date_confirmed = fields.Datetime(string='Fecha de Confirmación', readonly=True)
    date_delivered = fields.Datetime(string='Fecha de Entrega', readonly=True)

    priority = fields.Selection(
        selection=[('0', 'Normal'), ('1', 'Urgente')],
        string='Prioridad',
        default='0',
    )
    agent_id = fields.Many2one(
        comodel_name='res.users',
        string='Agente Call Center',
        default=lambda self: self.env.user,
        readonly=True,
    )

    @api.depends('pricelist_id', 'pricelist_id.currency_id', 'company_id')
    def _compute_currency_id(self):
        for order in self:
            order.currency_id = (
                order.pricelist_id.currency_id
                or order.company_id.currency_id
                or self.env.company.currency_id
            )

    @api.depends('delivery_address_id', 'partner_id')
    def _compute_delivery_address_fields(self):
        for order in self:
            addr = order.delivery_address_id or order.partner_id
            if addr:
                street_parts = filter(None, [
                    addr.street,
                    addr.street2,
                    addr.city,
                    addr.state_id.name if addr.state_id else '',
                ])
                order.delivery_address_street = ', '.join(street_parts)
                order.delivery_latitude = addr.partner_latitude or 0.0
                order.delivery_longitude = addr.partner_longitude or 0.0
            else:
                order.delivery_address_street = ''
                order.delivery_latitude = 0.0
                order.delivery_longitude = 0.0

    @api.depends('pos_config_id')
    def _compute_pos_session_id(self):
        for order in self:
            if not order.pos_config_id:
                order.pos_session_id = False
                continue
            session = self.env['pos.session'].search([
                ('config_id', '=', order.pos_config_id.id),
                ('state', '=', 'opened'),
            ], limit=1)
            order.pos_session_id = session

    @api.depends('order_line_ids.price_subtotal', 'order_line_ids.tax_ids',
                 'order_line_ids.qty', 'order_line_ids.price_unit')
    def _compute_amounts(self):
        for order in self:
            subtotal = sum(line.price_subtotal for line in order.order_line_ids)
            tax_total = 0.0
            for line in order.order_line_ids:
                if line.tax_ids:
                    taxes = line.tax_ids.compute_all(
                        line.price_unit,
                        currency=order.pricelist_id.currency_id or self.env.company.currency_id,
                        quantity=line.qty,
                        product=line.product_id,
                        partner=order.partner_id,
                    )
                    tax_total += taxes['total_included'] - taxes['total_excluded']
            order.amount_untaxed = subtotal
            order.amount_tax = tax_total
            order.amount_total = subtotal + tax_total

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'pos.delivery.order'
                ) or '/'
        return super().create(vals_list)

    def copy(self, default=None):
        default = default or {}
        default['name'] = '/'
        default['state'] = 'draft'
        default['pos_order_id'] = False
        default['delivery_route_id'] = False
        return super().copy(default)

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        if self.partner_id:
            self.delivery_address_id = self.partner_id
            self.delivery_notes = self.partner_id.delivery_notes or ''
            self._auto_assign_pos()
        else:
            self.delivery_address_id = False

    @api.onchange('delivery_address_id')
    def _onchange_delivery_address_id(self):
        self._auto_assign_pos()

    @api.onchange('pos_config_id')
    def _onchange_pos_config_id(self):
        if self.pos_config_id and self.pos_config_id.delivery_pricelist_id:
            self.pricelist_id = self.pos_config_id.delivery_pricelist_id
        elif self.pos_config_id and self.pos_config_id.pricelist_id:
            self.pricelist_id = self.pos_config_id.pricelist_id
        for line in self.order_line_ids:
            line._onchange_product_id()
        if self.assignment_method != 'manual':
            self.assignment_method = 'manual'

    def _auto_assign_pos(self):
        self.ensure_one()
        addr = self.delivery_address_id or self.partner_id
        if not addr:
            return

        lat = addr.partner_latitude
        lon = addr.partner_longitude
        if not lat or not lon:
            return

        closest_pos, method, distance = self._find_closest_pos_with_details(lat, lon)

        if closest_pos:
            self.pos_config_id = closest_pos
            self.assignment_method = method
            self.distance_km = distance or 0.0
            pricelist = (
                closest_pos.delivery_pricelist_id
                or closest_pos.pricelist_id
            )
            if pricelist:
                self.pricelist_id = pricelist

    @api.model
    def _find_closest_pos(self, lat, lon):
        pos, _, _ = self._find_closest_pos_with_details(lat, lon)
        return pos

    @api.model
    def _find_closest_pos_with_details(self, lat, lon):
        pos_configs = self.env['pos.config'].search([
            ('delivery_enabled', '=', True),
            ('branch_latitude', '!=', 0.0),
            ('branch_longitude', '!=', 0.0),
        ])

        best_pos = False
        best_distance = float('inf')
        best_method = 'manual'

        for pos in pos_configs:
            polygon_coords = pos.get_polygon_coordinates()

            if polygon_coords:
                if point_in_polygon(lat, lon, polygon_coords):
                    distance = haversine_distance(
                        pos.branch_latitude, pos.branch_longitude, lat, lon
                    )
                    if distance < best_distance:
                        best_distance = distance
                        best_pos = pos
                        best_method = 'polygon'
            else:
                if not pos.delivery_radius:
                    continue
                distance = haversine_distance(
                    pos.branch_latitude, pos.branch_longitude, lat, lon
                )
                if distance <= pos.delivery_radius and distance < best_distance:
                    best_distance = distance
                    best_pos = pos
                    best_method = 'radius'

        return (
            best_pos,
            best_method if best_pos else 'manual',
            best_distance if best_distance != float('inf') else 0.0,
        )

    def action_confirm(self):
        for order in self:
            if order.state != 'draft':
                raise UserError(f'El pedido {order.name} no está en estado Borrador.')
            if not order.order_line_ids:
                raise UserError(f'El pedido {order.name} no tiene líneas. Agregue productos.')
            if not order.pos_config_id:
                raise UserError('El pedido no tiene un POS asignado. Verifique la dirección o asigne manualmente.')
            
            order.write({
                'state': 'confirmed',
                'date_confirmed': fields.Datetime.now(),
            })
            order.message_post(
                body=f'Pedido confirmado. POS asignado: {order.pos_config_id.name}.',
                message_type='notification',
            )
            order._trigger_batch_assignment()

    def action_cancel(self):
        for order in self:
            if order.state in ('delivered', 'en_ruta'):
                raise UserError('No se puede cancelar un pedido en ruta o entregado.')
            order.write({'state': 'cancel'})

    def action_reset_to_draft(self):
        for order in self:
            if order.state != 'cancel':
                raise UserError('Solo se pueden reactivar pedidos cancelados.')
            order.write({
                'state': 'draft',
                'date_confirmed': False,
                'delivery_route_id': False,
                'pos_order_id': False,
            })

    def _trigger_batch_assignment(self):
        self.ensure_one()
        Route = self.env['pos.delivery.route']
        pos = self.pos_config_id
        max_orders = pos.max_batch_orders or 3
        wait_minutes = pos.batch_wait_minutes or 12

        existing_route = Route.search([
            ('pos_config_id', '=', pos.id),
            ('state', '=', 'draft'),
        ], order='timer_start asc', limit=1)

        if existing_route:
            current_orders = len(existing_route.order_ids)
            elapsed_minutes = 0.0
            if existing_route.timer_start:
                delta = datetime.now() - fields.Datetime.from_string(str(existing_route.timer_start))
                elapsed_minutes = delta.total_seconds() / 60.0

            if current_orders < max_orders and elapsed_minutes < wait_minutes:
                existing_route.write({'order_ids': [(4, self.id)]})
                self.write({
                    'state': 'assigned',
                    'delivery_route_id': existing_route.id,
                })
                existing_route.message_post(
                    body=f'Pedido {self.name} añadido al batch ({current_orders + 1}/{max_orders}).',
                    message_type='notification',
                )
                return

        new_route = Route.create({
            'pos_config_id': pos.id,
            'order_ids': [(4, self.id)],
            'timer_start': fields.Datetime.now(),
            'max_orders': max_orders,
        })
        self.write({
            'state': 'assigned',
            'delivery_route_id': new_route.id,
        })

    def action_send_to_pos(self):
        for order in self:
            if order.state not in ('draft', 'confirmed', 'assigned'):
                raise UserError('El pedido no puede enviarse al POS en su estado actual.')
            if not order.pos_config_id:
                raise UserError('El pedido no tiene POS asignado.')
            if not order.order_line_ids:
                raise UserError('El pedido no tiene productos.')

            session = self.env['pos.session'].search([
                ('config_id', '=', order.pos_config_id.id),
                ('state', '=', 'opened'),
            ], limit=1)

            if not session:
                raise UserError(f'No hay sesión abierta para "{order.pos_config_id.name}". Abra la sesión primero.')

            pos_order_vals = order._prepare_pos_order_vals(session)
            pos_order = self.env['pos.order'].create(pos_order_vals)

            order.write({
                'pos_order_id': pos_order.id,
                'state': 'confirmed' if order.state == 'draft' else order.state,
            })
            order.message_post(
                body=f'Pedido enviado al POS. Ref: {pos_order.name}. Sesión: {session.name}.',
                message_type='notification',
            )

        return True  # Retorna True sin notificaciones raras que rompan la UI.

    def _prepare_pos_order_vals(self, session):
        self.ensure_one()
        pos_order_lines = []
        
        # OJO AQUÍ: Sin corchetes [ ] al inicio para evitar que Odoo intente leerlo como JSON
        global_notes = (
            f" --- DIRECCIÓN: {self.delivery_address_street} | "
            f"NOTAS: {self.delivery_notes or 'Ninguna'} ---"
        )
        
        for index, line in enumerate(self.order_line_ids):
            tax_ids_list = [(6, 0, line.product_id.taxes_id.ids)] if line.product_id.taxes_id else []
            
            taxes = line.tax_ids.compute_all(
                line.price_unit * (1 - (line.discount or 0.0) / 100.0),
                currency=self.pricelist_id.currency_id or self.env.company.currency_id,
                quantity=line.qty,
                product=line.product_id,
                partner=self.partner_id,
            )
            
            product_note = line.note or ''
            if index == 0:
                product_note += global_notes
                
            pos_line_vals = {
                'uuid': str(uuid.uuid4()), # Código único requerido por el POS
                'name': f"{self.name} - {line.product_id.name}",
                'product_id': line.product_id.id,
                'qty': line.qty,
                'price_unit': line.price_unit,
                'discount': line.discount,
                'tax_ids': tax_ids_list,
                'price_subtotal': taxes['total_excluded'],
                'price_subtotal_incl': taxes['total_included'],
                'customer_note': product_note,
                'full_product_name': f"{line.product_id.name}\n{product_note}",
            }
            pos_order_lines.append((0, 0, pos_line_vals))

        return {
            'uuid': str(uuid.uuid4()), # Código único requerido por el POS
            'session_id': session.id,
            'partner_id': self.partner_id.id,
            'pricelist_id': (
                self.pricelist_id.id
                or session.config_id.pricelist_id.id
            ),
            'lines': pos_order_lines,
            'amount_tax': self.amount_tax,
            'amount_total': self.amount_total,
            'amount_paid': 0.0,
            'amount_return': 0.0,
            'state': 'draft',
        }

    def action_view_pos_order(self):
        self.ensure_one()
        if not self.pos_order_id:
            raise UserError('Este pedido no tiene una orden POS generada aún.')
        return {
            'type': 'ir.actions.act_window',
            'name': 'Orden POS',
            'res_model': 'pos.order',
            'view_mode': 'form',
            'res_id': self.pos_order_id.id,
        }

    def action_view_delivery_route(self):
        self.ensure_one()
        if not self.delivery_route_id:
            raise UserError('Este pedido no tiene una ruta de delivery asignada.')
        return {
            'type': 'ir.actions.act_window',
            'name': 'Ruta de Delivery',
            'res_model': 'pos.delivery.route',
            'view_mode': 'form',
            'res_id': self.delivery_route_id.id,
        }