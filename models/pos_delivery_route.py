# -*- coding: utf-8 -*-
import logging
from datetime import datetime, timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class PosDeliveryRoute(models.Model):
    _name = 'pos.delivery.route'
    _description = 'Ruta de Delivery'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'name desc'
    _rec_name = 'name'

    # ─── Identity ────────────────────────────────────────────────────────────────

    name = fields.Char(
        string='Referencia de Ruta',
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
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        string='Moneda',
        related='company_id.currency_id',
        readonly=True,
    )

    # ─── POS / Branch ────────────────────────────────────────────────────────────

    pos_config_id = fields.Many2one(
        comodel_name='pos.config',
        string='Sucursal',
        required=True,
        domain=[('delivery_enabled', '=', True)],
        tracking=True,
    )

    # ─── Driver ──────────────────────────────────────────────────────────────────

    driver_id = fields.Many2one(
        comodel_name='hr.employee',
        string='Repartidor',
        tracking=True,
        domain=[('job_id.name', 'ilike', 'delivery')],
    )
    driver_user_id = fields.Many2one(
        comodel_name='res.users',
        string='Usuario Repartidor',
        related='driver_id.user_id',
        readonly=True,
    )
    driver_phone = fields.Char(
        string='Teléfono Repartidor',
        related='driver_id.work_phone',
        readonly=True,
    )
    driver_mobile = fields.Char(
        string='Móvil Repartidor',
        related='driver_id.mobile_phone',
        readonly=True,
    )

    # ─── Orders ──────────────────────────────────────────────────────────────────

    order_ids = fields.One2many(
        comodel_name='pos.delivery.order',
        inverse_name='delivery_route_id',
        string='Pedidos Asignados',
    )
    order_count = fields.Integer(
        string='Nº de Pedidos',
        compute='_compute_order_stats',
        store=True,
    )
    delivered_count = fields.Integer(
        string='Pedidos Entregados',
        compute='_compute_order_stats',
        store=True,
    )
    total_amount = fields.Float(
        string='Total de la Ruta',
        compute='_compute_order_stats',
        store=True,
        digits='Product Price',
    )

    # ─── Batch Config ────────────────────────────────────────────────────────────

    max_orders = fields.Integer(
        string='Máx. Pedidos',
        default=3,
        help='Número máximo de pedidos en esta ruta.',
    )
    timer_start = fields.Datetime(
        string='Inicio del Timer de Batch',
        help='Momento en que se creó la ruta. Determina el cierre del batch.',
    )
    batch_deadline = fields.Datetime(
        string='Cierre del Batch',
        compute='_compute_batch_deadline',
        store=True,
    )
    elapsed_minutes = fields.Float(
        string='Minutos Transcurridos',
        compute='_compute_elapsed_minutes',
    )
    batch_is_open = fields.Boolean(
        string='Batch Abierto',
        compute='_compute_batch_is_open',
        help='Indica si aún se pueden agregar pedidos a esta ruta.',
    )

    # ─── State ───────────────────────────────────────────────────────────────────

    state = fields.Selection(
        selection=[
            ('draft', 'En Preparación'),
            ('ready', 'Listo para Despacho'),
            ('en_ruta', 'En Ruta'),
            ('completado', 'Completado'),
            ('cancel', 'Cancelado'),
        ],
        string='Estado',
        default='draft',
        required=True,
        tracking=True,
        index=True,
    )

    # ─── Dates ───────────────────────────────────────────────────────────────────

    date_dispatched = fields.Datetime(
        string='Fecha de Despacho',
        readonly=True,
        tracking=True,
    )
    date_completed = fields.Datetime(
        string='Fecha de Completado',
        readonly=True,
        tracking=True,
    )

    # ─── Notes ───────────────────────────────────────────────────────────────────

    dispatcher_notes = fields.Text(
        string='Notas del Despachador',
    )

    # ─── Priority / Kanban Color ─────────────────────────────────────────────────

    priority = fields.Selection(
        selection=[('0', 'Normal'), ('1', 'Urgente')],
        string='Prioridad',
        default='0',
    )
    kanban_state = fields.Selection(
        selection=[
            ('normal', 'En Proceso'),
            ('done', 'Listo'),
            ('blocked', 'Bloqueado'),
        ],
        string='Estado Kanban',
        default='normal',
    )
    color = fields.Integer(
        string='Color Kanban',
        compute='_compute_kanban_color',
    )

    # ─── Computed Methods ────────────────────────────────────────────────────────

    @api.depends('order_ids', 'order_ids.state', 'order_ids.amount_total')
    def _compute_order_stats(self):
        for route in self:
            orders = route.order_ids
            route.order_count = len(orders)
            route.delivered_count = len(orders.filtered(
                lambda o: o.state == 'delivered'
            ))
            route.total_amount = sum(orders.mapped('amount_total'))

    @api.depends('timer_start', 'pos_config_id.batch_wait_minutes')
    def _compute_batch_deadline(self):
        for route in self:
            if route.timer_start and route.pos_config_id:
                wait = route.pos_config_id.batch_wait_minutes or 12
                route.batch_deadline = route.timer_start + timedelta(minutes=wait)
            else:
                route.batch_deadline = False

    def _compute_elapsed_minutes(self):
        now = datetime.now()
        for route in self:
            if route.timer_start:
                delta = now - fields.Datetime.from_string(str(route.timer_start))
                route.elapsed_minutes = delta.total_seconds() / 60.0
            else:
                route.elapsed_minutes = 0.0

    @api.depends('state', 'order_count', 'max_orders', 'batch_deadline')
    def _compute_batch_is_open(self):
        now = fields.Datetime.now()
        for route in self:
            if route.state != 'draft':
                route.batch_is_open = False
                continue
            if route.order_count >= route.max_orders:
                route.batch_is_open = False
                continue
            if route.batch_deadline and now > route.batch_deadline:
                route.batch_is_open = False
                continue
            route.batch_is_open = True

    def _compute_kanban_color(self):
        color_map = {
            'draft': 0,      # Gris
            'ready': 4,      # Azul
            'en_ruta': 10,   # Verde
            'completado': 0, # Gris
            'cancel': 1,     # Rojo
        }
        for route in self:
            if route.priority == '1':
                route.color = 2  # Naranja urgente
            else:
                route.color = color_map.get(route.state, 0)

    # ─── ORM ─────────────────────────────────────────────────────────────────────

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code(
                    'pos.delivery.route'
                ) or '/'
            if not vals.get('timer_start'):
                vals['timer_start'] = fields.Datetime.now()
        return super().create(vals_list)

    # ─── State Transitions ────────────────────────────────────────────────────────

    def action_mark_ready(self):
        """Marca la ruta como lista para despacho y cierra el batch."""
        for route in self:
            if route.state != 'draft':
                raise UserError(
                    f'La ruta {route.name} no está en preparación.'
                )
            if not route.order_ids:
                raise UserError(
                    f'La ruta {route.name} no tiene pedidos asignados.'
                )
            if not route.driver_id:
                raise UserError(
                    f'Asigne un repartidor a la ruta {route.name} antes de despacharla.'
                )
            route.write({'state': 'ready'})
            route.message_post(
                body=f'Ruta lista para despacho con {route.order_count} pedidos. '
                     f'Repartidor: {route.driver_id.name}. '
                     f'Total: {route.total_amount:.2f}.',
                message_type='notification',
            )

    def action_dispatch(self):
        """Despacha la ruta: cambia estado a 'en_ruta' y actualiza pedidos."""
        for route in self:
            if route.state not in ('draft', 'ready'):
                raise UserError(
                    f'La ruta {route.name} no puede despacharse en su estado actual.'
                )
            if not route.driver_id:
                raise UserError(
                    f'Asigne un repartidor a la ruta {route.name} antes de despacharla.'
                )
            now = fields.Datetime.now()
            route.write({
                'state': 'en_ruta',
                'date_dispatched': now,
            })
            # Actualizar todos los pedidos de la ruta
            route.order_ids.filtered(
                lambda o: o.state in ('confirmed', 'assigned')
            ).write({'state': 'en_ruta'})

            route.message_post(
                body=f'Ruta despachada. Repartidor: {route.driver_id.name}. '
                     f'Pedidos: {route.order_count}. '
                     f'Total: {route.total_amount:.2f}.',
                message_type='notification',
            )

    def action_complete(self):
        """Marca la ruta y todos sus pedidos como completados/entregados."""
        for route in self:
            if route.state != 'en_ruta':
                raise UserError(
                    f'La ruta {route.name} no está en ruta. '
                    'Solo pueden completarse rutas en estado "En Ruta".'
                )
            now = fields.Datetime.now()
            route.write({
                'state': 'completado',
                'date_completed': now,
            })
            # Marcar pedidos como entregados
            pending_orders = route.order_ids.filtered(
                lambda o: o.state == 'en_ruta'
            )
            pending_orders.write({
                'state': 'delivered',
                'date_delivered': now,
            })
            # Sincronizar con POS: marcar órdenes relacionadas
            for delivery_order in pending_orders:
                if delivery_order.pos_order_id:
                    try:
                        delivery_order.pos_order_id.write({
                            'state': 'done',
                        })
                    except Exception as e:
                        _logger.warning(
                            'No se pudo actualizar la orden POS %s: %s',
                            delivery_order.pos_order_id.name, e,
                        )

            route.message_post(
                body=f'Ruta completada. {len(pending_orders)} pedido(s) entregado(s).',
                message_type='notification',
            )

    def action_cancel(self):
        """Cancela la ruta y libera los pedidos para reasignación."""
        for route in self:
            if route.state == 'completado':
                raise UserError(
                    f'La ruta {route.name} ya está completada y no puede cancelarse.'
                )
            # Liberar pedidos asignados (volver a 'confirmed')
            route.order_ids.filtered(
                lambda o: o.state in ('assigned', 'en_ruta')
            ).write({
                'state': 'confirmed',
                'delivery_route_id': False,
            })
            route.write({'state': 'cancel'})
            route.message_post(
                body='Ruta cancelada. Los pedidos han sido liberados para reasignación.',
                message_type='notification',
            )

    # ─── Cron / Batch Auto-Dispatch ──────────────────────────────────────────────

    @api.model
    def _cron_auto_close_batches(self):
        """
        Tarea programada que cierra automáticamente los batches cuyo timer
        ha expirado, marcándolos como 'ready' para despacho.

        Se ejecuta cada 5 minutos.
        """
        now = fields.Datetime.now()
        expired_routes = self.search([
            ('state', '=', 'draft'),
            ('batch_deadline', '<=', now),
            ('order_count', '>', 0),
        ])

        for route in expired_routes:
            _logger.info(
                'Cron batch: cerrando ruta %s (timer expirado, %d pedidos).',
                route.name, route.order_count,
            )
            try:
                if route.driver_id:
                    route.action_mark_ready()
                else:
                    # Sin repartidor: solo cerrar el batch, no marcar ready
                    route.write({'state': 'ready'})
                    route.message_post(
                        body=f'Batch cerrado automáticamente ({route.order_count} pedidos). '
                             f'Pendiente de asignar repartidor.',
                        message_type='notification',
                    )
            except Exception as e:
                _logger.error(
                    'Error cerrando batch ruta %s: %s', route.name, e
                )

    @api.model
    def _cron_check_full_batches(self):
        """
        Verifica si algún batch ha alcanzado el máximo de pedidos y lo cierra.
        Se ejecuta cada 2 minutos.
        """
        full_routes = self.search([
            ('state', '=', 'draft'),
        ])
        for route in full_routes.filtered(lambda r: r.order_count >= r.max_orders):
            _logger.info(
                'Cron batch: ruta %s llena (%d/%d pedidos), cerrando batch.',
                route.name, route.order_count, route.max_orders,
            )
            route.write({'state': 'ready'})
            route.message_post(
                body=f'Batch completado ({route.order_count}/{route.max_orders} pedidos). '
                     f'Listo para asignar repartidor y despachar.',
                message_type='notification',
            )

    # ─── Actions ─────────────────────────────────────────────────────────────────

    def action_view_orders(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': f'Pedidos de Ruta {self.name}',
            'res_model': 'pos.delivery.order',
            'view_mode': 'list,form',
            'domain': [('delivery_route_id', '=', self.id)],
            'context': {'default_delivery_route_id': self.id},
        }

    def action_send_all_to_pos(self):
        """Envía todos los pedidos de la ruta al POS de una sola vez."""
        self.ensure_one()
        orders_to_send = self.order_ids.filtered(
            lambda o: o.state in ('confirmed', 'assigned') and not o.pos_order_id
        )
        if not orders_to_send:
            raise UserError('No hay pedidos pendientes de enviar al POS en esta ruta.')
        return orders_to_send.action_send_to_pos()
