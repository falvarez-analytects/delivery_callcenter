# -*- coding: utf-8 -*-
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # ─── Geolocation Fields ─────────────────────────────────────────────────────
    # base_geolocalize ya añade partner_latitude y partner_longitude,
    # los redefinimos aquí sólo para asegurar que están disponibles y
    # añadimos campos auxiliares propios del módulo.

    delivery_notes = fields.Text(
        string='Notas de Entrega',
        help=(
            'Instrucciones especiales para el repartidor: piso, referencia, '
            'código de acceso, etc.'
        ),
    )
    preferred_pos_id = fields.Many2one(
        comodel_name='pos.config',
        string='POS Preferido',
        domain=[('delivery_enabled', '=', True)],
        help='POS asignado habitualmente a este cliente para sus pedidos de delivery.',
    )
    delivery_order_count = fields.Integer(
        string='Pedidos de Delivery',
        compute='_compute_delivery_order_count',
    )

    # ─── Computed Fields ────────────────────────────────────────────────────────

    @api.depends()
    def _compute_delivery_order_count(self):
        DeliveryOrder = self.env['pos.delivery.order']
        for partner in self:
            partner.delivery_order_count = DeliveryOrder.search_count([
                ('partner_id', '=', partner.id),
            ])

    # ─── Actions ────────────────────────────────────────────────────────────────

    def action_view_delivery_orders(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': f'Pedidos de Delivery - {self.name}',
            'res_model': 'pos.delivery.order',
            'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.id)],
            'context': {'default_partner_id': self.id},
        }

    # ─── Geolocalize Override ────────────────────────────────────────────────────

    def geo_localize(self):
        """Extiende la geolocalización base para actualizar el POS sugerido."""
        result = super().geo_localize()
        # Después de geocodificar, sugerir POS más cercano si tiene coordenadas
        for partner in self.filtered(lambda p: p.partner_latitude and p.partner_longitude):
            closest_pos = self.env['pos.delivery.order']._find_closest_pos(
                partner.partner_latitude,
                partner.partner_longitude,
            )
            if closest_pos and not partner.preferred_pos_id:
                partner.preferred_pos_id = closest_pos
        return result
