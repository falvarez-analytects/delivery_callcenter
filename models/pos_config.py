# -*- coding: utf-8 -*-
import json
import logging

from odoo import api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class PosConfig(models.Model):
    _inherit = 'pos.config'

    # ─── Delivery Zone Configuration ────────────────────────────────────────────

    delivery_enabled = fields.Boolean(
        string='Habilitar Delivery',
        default=False,
        help='Activa las funciones de delivery y call center para este POS.',
    )
    delivery_radius = fields.Float(
        string='Radio de Entrega (km)',
        default=5.0,
        digits=(10, 4),
        help=(
            'Radio máximo de cobertura de delivery en kilómetros, medido desde '
            'la ubicación GPS de esta sucursal. Se usa la fórmula de Haversine '
            'para calcular la distancia real.'
        ),
    )
    delivery_zone_polygon = fields.Text(
        string='Polígono de Zona de Entrega (JSON)',
        help=(
            'Coordenadas GeoJSON del polígono de cobertura. Si se define, tiene '
            'prioridad sobre el radio circular. Formato: lista de pares '
            '[longitude, latitude], ej: [[lon1,lat1],[lon2,lat2],...]'
        ),
    )
    delivery_pricelist_id = fields.Many2one(
        comodel_name='product.pricelist',
        string='Lista de Precios para Delivery',
        help='Lista de precios aplicada automáticamente a los pedidos de delivery.',
    )
    branch_latitude = fields.Float(
        string='Latitud de Sucursal',
        digits=(10, 7),
        help='Coordenada GPS de latitud de la sucursal.',
    )
    branch_longitude = fields.Float(
        string='Longitud de Sucursal',
        digits=(10, 7),
        help='Coordenada GPS de longitud de la sucursal.',
    )
    max_batch_orders = fields.Integer(
        string='Máx. Pedidos por Ruta',
        default=3,
        help='Número máximo de pedidos que se agrupan en una ruta de delivery.',
    )
    batch_wait_minutes = fields.Integer(
        string='Tiempo de Espera para Batch (min)',
        default=12,
        help=(
            'Minutos máximos que el sistema espera para agrupar pedidos en una '
            'misma ruta antes de despachar.'
        ),
    )

    # ─── Validations ────────────────────────────────────────────────────────────

    @api.constrains('delivery_radius')
    def _check_delivery_radius(self):
        for record in self:
            if record.delivery_radius < 0:
                raise ValidationError('El radio de entrega no puede ser negativo.')

    @api.constrains('delivery_zone_polygon')
    def _check_delivery_zone_polygon(self):
        for record in self:
            if not record.delivery_zone_polygon:
                continue
            try:
                data = json.loads(record.delivery_zone_polygon)
                if not isinstance(data, list) or len(data) < 3:
                    raise ValueError('El polígono requiere al menos 3 puntos.')
                for point in data:
                    if not isinstance(point, (list, tuple)) or len(point) != 2:
                        raise ValueError('Cada punto debe ser [longitude, latitude].')
                    float(point[0])
                    float(point[1])
            except (json.JSONDecodeError, ValueError, TypeError) as e:
                raise ValidationError(
                    f'El polígono JSON no es válido: {e}\n'
                    'Formato esperado: [[lon1,lat1],[lon2,lat2],...]'
                )

    @api.constrains('max_batch_orders')
    def _check_max_batch_orders(self):
        for record in self:
            if record.max_batch_orders < 1:
                raise ValidationError('El máximo de pedidos por ruta debe ser al menos 1.')

    @api.constrains('batch_wait_minutes')
    def _check_batch_wait_minutes(self):
        for record in self:
            if record.batch_wait_minutes < 1:
                raise ValidationError('El tiempo de espera mínimo es 1 minuto.')

    # ─── Helpers ────────────────────────────────────────────────────────────────

    def get_polygon_coordinates(self):
        """Retorna la lista de coordenadas del polígono o None si no está definido."""
        self.ensure_one()
        if not self.delivery_zone_polygon:
            return None
        try:
            return json.loads(self.delivery_zone_polygon)
        except (json.JSONDecodeError, TypeError):
            return None
