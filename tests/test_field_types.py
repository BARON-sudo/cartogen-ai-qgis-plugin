"""core/field_types.py: type words to QMetaType.Type members and back (audit 2026-12-18, replacing the deprecated QVariant.Type)."""
import sys
import types
import unittest
from unittest.mock import patch

from cartogen_ai.core import field_types


class _Type:
    Double, Int, LongLong, Bool = 6, 2, 4, 1
    QString, QDate, QDateTime = 10, 14, 16


class _QMetaType:
    Type = _Type


def _stub():
    qt = types.ModuleType("qgis.PyQt.QtCore")
    qt.QMetaType = _QMetaType
    pyqt = types.ModuleType("qgis.PyQt")
    pyqt.QtCore = qt
    qgis = types.ModuleType("qgis")
    qgis.PyQt = pyqt
    return {"qgis": qgis, "qgis.PyQt": pyqt, "qgis.PyQt.QtCore": qt}


class _Field:
    def __init__(self, data_type):
        self._t = data_type

    def type(self):
        return self._t


class TestFieldTypes(unittest.TestCase):
    def setUp(self):
        patcher = patch.dict(sys.modules, _stub())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_words_map_to_the_qmetatype_member(self):
        self.assertEqual(field_types.field_type("Double"), 6)
        self.assertEqual(field_types.field_type("LongLong"), 4)

    def test_text_and_date_words_use_the_qt_class_names(self):
        self.assertEqual(field_types.field_type("String"), 10)
        self.assertEqual(field_types.field_type("Date"), 14)
        self.assertEqual(field_types.field_type("DateTime"), 16)

    def test_an_unknown_word_is_none_and_never_matches(self):
        self.assertIsNone(field_types.field_type("Banana"))
        self.assertFalse(field_types.has_type(_Field(None), "Banana"))

    def test_has_type_compares_the_data_type_as_member_or_number(self):
        class _Member:
            value = 10

        self.assertTrue(field_types.has_type(_Field(_Member()), "String"))
        self.assertTrue(field_types.has_type(_Field(10), "String"))
        self.assertFalse(field_types.has_type(_Field(6), "String"))


class TestNoDeprecatedQVariantTypes(unittest.TestCase):
    def test_shipped_code_does_not_use_qvariant_types(self):
        import pathlib
        import re
        root = pathlib.Path(__file__).resolve().parents[1] / "src"
        pattern = re.compile(r"QVariant\.(Double|Int|LongLong|Bool|String|DateTime|Date)\b")
        offenders = [str(p.relative_to(root)) for p in root.rglob("*.py")
                     if p.name != "field_types.py" and any(pattern.search(line) and not line.lstrip().startswith("#")
                                                           for line in p.read_text(encoding="utf-8").splitlines())]
        self.assertEqual(offenders, [], "use core/field_types.py (QMetaType.Type)")


if __name__ == "__main__":
    unittest.main()
