# -*- coding: utf-8 -*-
{
    'name': 'Delivery POS Call Center & Logistics',
    'version': '19.0.1.0.0',
    'summary': 'Integración de Call Center con POS y optimización inteligente de rutas de delivery',
    'description': """
        Módulo que conecta un flujo de Call Center con el Punto de Venta (POS) y un
        sistema inteligente de optimización de rutas de entrega (Batching de pedidos).

        Características principales:
        - Gestión de pedidos de delivery desde Call Center
        - Asignación automática de POS por geolocalización (Haversine / Polígono)
        - Agrupación automática de pedidos en rutas (Batching)
        - Panel Kanban/Lista para despachadores
        - Inyección directa de órdenes en sesión activa de POS
    """,
    'author': 'Restaurante Custom Dev',
    'website': 'https://www.example.com',
    'category': 'Point of Sale',
    'license': 'LGPL-3',
    'depends': [
        'point_of_sale',
        'base_geolocalize',
        'contacts',
        'mail',
        'hr',
    ],
    'data': [
        # Security
        'security/pos_delivery_security.xml',
        'security/ir.model.access.csv',

        # Data (sequences, cron)
        'data/pos_delivery_sequence.xml',
        'data/pos_delivery_cron.xml',

        # Views
        'views/pos_config_views.xml',
        'views/pos_delivery_order_views.xml',
        'views/pos_delivery_route_views.xml',
        'views/menu_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'pos_delivery_callcenter/static/src/css/delivery_callcenter.css',
        ],
    },
    'installable': True,
    'application': True,
    'auto_install': False,
}
