"""The attribute values of a layer's first features, for get_attributes(first=N).

Second Haiku run, 2026-12-28 (C51A): "Show the attribute values of the first three features of sites" came back as field names only, because no tool returned
values. get_attributes keeps its plain list of names without `first`."""

MAX_FEATURES = 20


def plain_value(value):
    """A field value as JSON can carry it: NULL as None, numbers, text and booleans as they are, a date or time as ISO text, anything else as its text. Pure."""
    if value is None or (hasattr(value, "isNull") and value.isNull()):
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    try:
        from qgis.PyQt.QtCore import Qt
        text = value.toString(Qt.DateFormat.ISODate)        # QDate, QTime and QDateTime
    except (AttributeError, TypeError, ImportError):
        text = None
    return text if isinstance(text, str) else str(value)


def attribute_values(layer, first):
    """{'fields', 'features', 'shown', 'feature_count'} for the first `first` features of `layer` (1 to MAX_FEATURES)."""
    names = list(layer.fields().names())
    count = max(1, min(int(first), MAX_FEATURES))
    rows = [{name: plain_value(value) for name, value in zip(names, feature.attributes(), strict=False)}
            for _, feature in zip(range(count), layer.getFeatures(), strict=False)]
    return {"fields": names, "features": rows, "shown": len(rows), "feature_count": layer.featureCount()}
