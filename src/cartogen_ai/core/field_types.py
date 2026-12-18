"""Field types for QgsField, spelled the way QGIS 4 wants them.

`QgsField(name, QVariant.Double)` and `field.type() == QVariant.String` use `QVariant.Type`, which QGIS deprecated in 3.38 in favour of
`QMetaType.Type` (the constructor takes it, and in QGIS 4 `QgsField.type()` returns it; there is no `dataType()`, which CI's live job showed on 4.2.2). Audit 2026-12-18 moved every call site here so one
place knows the mapping. Words are the ones the tools already use: String, Int, LongLong, Double, Bool, Date, DateTime.

Needs QGIS only when called; importing this module never imports qgis."""

# QMetaType names its text, date and date-time members after the Qt class; the numeric ones keep the plain word.
_MEMBER_NAME = {"String": "QString", "Date": "QDate", "DateTime": "QDateTime"}


def field_type(word):
    """The QMetaType.Type member for a type word (`"Double"`, `"String"`, ...), or None for a word QGIS has no member for."""
    from qgis.PyQt.QtCore import QMetaType
    return getattr(QMetaType.Type, _MEMBER_NAME.get(word, word), None)


def has_type(field, word):
    """True when the QgsField `field` is of the type `word` names. False for an unknown word, so a typo never reads as a match."""
    expected = field_type(word)
    # Compare the integer values: depending on the QGIS build `type()` hands back a QMetaType.Type member or a plain int, and a member of one
    # enum never equals a member of another even when the number is the same.
    return expected is not None and same_type(field.type(), expected)


def same_type(first, second):
    """True when two field types are the same, whether each is an enum member or a plain number."""
    return getattr(first, "value", first) == getattr(second, "value", second)
