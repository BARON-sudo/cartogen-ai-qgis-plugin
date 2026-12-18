"""Quoting for names and values written into a QGIS expression or a layer filter. Pure (no QGIS), so it works in the plain unit-test job.

Why (audit 2026-12-18): several tools built an expression as f'"{field}"'. A field name is data (a GeoPackage or a shapefile
column can legally contain a double quote), and one that does turns the expression into a syntax error or, worse, a different
expression. QGIS's own rule is the one `QgsExpression.quotedColumnRef` and `quotedValue` follow: double the quote character.
Code that already has QGIS imported may keep calling those; this module is for the places that build a string without it."""


def quote_column(name):
    """`name` as a column reference: "name", with any double quote inside doubled."""
    return '"' + str(name).replace('"', '""') + '"'


def quote_text(value):
    """`value` as a text literal: 'value', with any single quote inside doubled."""
    return "'" + str(value).replace("'", "''") + "'"
