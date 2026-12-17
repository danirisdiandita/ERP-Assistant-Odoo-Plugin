{
    "name": "My Module",
    "version": "17.0.1.0.0",
    "summary": "Starter module for Odoo 17",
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
