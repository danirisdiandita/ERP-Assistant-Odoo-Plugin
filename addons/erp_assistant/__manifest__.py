{
    "name": "ERP Assistant",
    "version": "17.0.1.0.0",
    "summary": "AI assistant that works inside Odoo",
    "category": "Tools",
    "author": "Wicara",
    "license": "LGPL-3",
    "depends": ["base", "mail"],
    "data": [
        "security/ir.model.access.csv",
        "views/my_record_views.xml",
        "views/menus.xml",
    ],
    "installable": True,
    "application": True,
}
