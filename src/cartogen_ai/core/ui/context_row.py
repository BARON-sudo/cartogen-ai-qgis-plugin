"""The context row (UI-15; dock UI spec, "Context row").

One line under the header that says which layers the next question will use: layers icon, "Context:", the summary, and "Change" (the same
picker as the composer's Layers button). The selection is keyed by layer ID, so two layers with the same name can never be confused (A05,
R10); wherever a name repeats, a qualifier is added: the layer-tree group, then the file name, then the provider and storage type.

The pure half (layer_qualifiers, context_summary) is unit tested offline; the widget reads the live project.
"""
from qgis.PyQt.QtCore import QCoreApplication, Qt, pyqtSignal
from qgis.PyQt.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QToolButton, QWidget

from . import design_tokens
from .context_model import context_description, context_summary, layer_qualifiers  # noqa: F401  (re-exported for the dock)


def _tr(text):
    return QCoreApplication.translate("CartogenAI", text)


def project_layers():
    """[{id, name, group, file, provider, protected}] for the open project, in the layer tree's order where it has one. Needs QGIS."""
    from qgis.core import QgsProject

    project = QgsProject.instance()
    root = project.layerTreeRoot()
    order = [node.layerId() for node in root.findLayers()] if root is not None else []
    layers_by_id = project.mapLayers()
    ids = [i for i in order if i in layers_by_id] + [i for i in layers_by_id if i not in order]
    result = []
    for layer_id in ids:
        layer = layers_by_id[layer_id]
        node = root.findLayer(layer_id) if root is not None else None
        parent = node.parent() if node is not None else None
        group = parent.name() if parent is not None and parent is not root and hasattr(parent, "name") else ""
        source = str(layer.source() or "").split("|", 1)[0].replace("\\", "/")
        file_name = source.rsplit("/", 1)[-1] if "/" in source else ""
        level = None
        try:
            from ..models import sensitivity
            level = sensitivity.get_layer_sensitivity(layer).get("level")
        except (ImportError, AttributeError, TypeError, ValueError):
            level = None
        result.append({"id": layer_id, "name": layer.name(), "group": group, "file": file_name,
                       "provider": layer.providerType() if hasattr(layer, "providerType") else "", "protected": bool(level)})
    return result


class ContextRow(QWidget):
    changeRequested = pyqtSignal()

    def __init__(self, tokens, parent=None):
        super().__init__(parent)
        self.setObjectName("contextRow")
        self._tokens = tokens
        row = QHBoxLayout(self)
        side = design_tokens.SPACE["side"]
        row.setContentsMargins(side, design_tokens.SPACE["context_v"], side, design_tokens.SPACE["context_v"])
        row.setSpacing(design_tokens.SPACE["context_gap"])
        from .dock_header import scaled_font
        from .icons import themed_icon
        self.icon = QLabel(self)
        self.icon.setPixmap(themed_icon("layers", tokens["muted"], 13).pixmap(13, 13))
        self.label = QLabel(_tr("Context:"), self)
        self.label.setFont(scaled_font("small"))
        self.summary = QLabel(self)
        self.summary.setFont(scaled_font("small"))
        self.summary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)     # the list is cut, never the count or Change
        self.summary.installEventFilter(self)          # v5 run C53A: the tester's clicks on Change opened nothing; the layer list opens the picker too
        self.summary.setCursor(Qt.CursorShape.PointingHandCursor)
        self.change = QToolButton(self)
        self.change.setText(_tr("Change"))
        self.change.setAutoRaise(True)
        self.change.setFont(scaled_font("small"))
        self.change.setAccessibleName(_tr("Change context layers"))
        self.change.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.change.clicked.connect(self.changeRequested.emit)
        row.addWidget(self.icon)
        row.addWidget(self.label)
        row.addWidget(self.summary, 1)
        row.addWidget(self.change)
        self._text = ""
        self.setStyleSheet(f"QWidget#contextRow {{ background: {tokens['panel']}; }} QWidget#contextRow QLabel {{ color: {tokens['muted']}; }}"
                           f"QToolButton {{ color: {tokens['teal']}; }}")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

    def eventFilter(self, watched, event):  # noqa: N802 (Qt override)
        from qgis.PyQt.QtCore import QEvent
        if watched is self.summary and event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            self.changeRequested.emit()
            return True
        return super().eventFilter(watched, event)

    def apply_mode(self, mode):
        """UI-17: Narrow mode names the first layer and the count; wider modes up to two names, then '+N'."""
        self._max_names = 1 if mode == "narrow" else 2
        if getattr(self, "_last", None) is not None:
            self.show_context(*self._last)

    def show_context(self, layers, selection):
        self._last = (layers, selection)
        self._text = _tr(context_summary(layers, selection, max_names=getattr(self, "_max_names", 2)))
        description = _tr(context_description(layers, selection))
        self.summary.setToolTip(description)
        self.change.setAccessibleDescription(description)
        self.summary.setAccessibleName(_tr("Context") + ": " + self._text)
        self._fit()

    def _fit(self):
        """At a narrow width the layer list is cut in the middle of the names, never the ' · N layers' count."""
        text = self._text
        metrics = self.summary.fontMetrics()
        room = max(0, self.summary.width())
        if metrics.horizontalAdvance(text) <= room or " · " not in text:
            self.summary.setText(text)
            return
        names, rest = text.split(" · ", 1)
        tail = " · " + rest
        left = max(0, room - metrics.horizontalAdvance(tail))
        self.summary.setText(metrics.elidedText(names, Qt.TextElideMode.ElideRight, left) + tail)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit()
