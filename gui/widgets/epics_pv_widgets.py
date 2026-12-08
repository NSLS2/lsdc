"""
Thread-safe replacements for ``qt_epics.QtEpicsPVLabel`` / ``QtEpicsPVEntry``.

The ``qt_epics`` widgets update Qt widgets (``setText``/``setStyleSheet``)
directly from the pyepics Channel Access callback thread. Qt widgets are not
thread-safe, so these replacements keep every widget access on the GUI thread:

* Value updates go through :class:`utils.custom_pv.SignalQtBridge`, whose CA
  callback only stores the latest value; a main-thread ``QTimer`` coalesces and
  applies it.
* Connection changes are emitted as a Qt signal from the CA thread and
  delivered (queued) to a slot on the GUI thread.

Constructor signature and public API (``getEntry``, ``getBasePV``,
``getField``, ``setField``, ``setColor``) match ``qt_epics`` so call sites do
not change.
"""

import logging

from epics import PV
from qtpy import QtCore, QtWidgets

from utils.custom_pv import SignalQtBridge

logger = logging.getLogger()

DEFAULT_COALESCE_INTERVAL_MS = 100
DEFAULT_HIGHLIGHT_INTERVAL_MS = 2000
DEFAULT_CONNECT_TIMEOUT_S = 1.0

HIGHLIGHT_COLOR = "#99FF66"
CONNECTED_COLOR = "None"
DISCONNECTED_COLOR = "white"
DISCONNECTED_TEXT = "-----"


class _EpicsPVWidgetBase(QtCore.QObject):
    """Common implementation for EPICS PV bound label/entry widgets."""

    _connection_changed = QtCore.Signal(bool)

    def __init__(
        self,
        pvname,
        parent,
        input_width,
        precision=2,
        highlight_on_change=True,
        *,
        editable,
        highlight_interval_ms=DEFAULT_HIGHLIGHT_INTERVAL_MS,
        coalesce_interval_ms=DEFAULT_COALESCE_INTERVAL_MS,
        connect_timeout=DEFAULT_CONNECT_TIMEOUT_S,
    ):
        super().__init__()
        self.pvname = pvname
        self.parent = parent
        self.precision = precision
        self.editable = editable
        self.highlight_on_change = highlight_on_change
        self.entry_var = ""

        if editable:
            self.entry = QtWidgets.QLineEdit(parent)
        else:
            self.entry = QtWidgets.QLabel(parent)
        if input_width != 0:
            self.entry.setFixedWidth(input_width)

        self._highlight_timer = QtCore.QTimer(self.entry)
        self._highlight_timer.setSingleShot(True)
        self._highlight_timer.setInterval(highlight_interval_ms)
        self._highlight_timer.timeout.connect(self._reset_color)

        # Connected before the PV exists so early connection events are not lost.
        # Emitted from the CA thread; delivered queued on the GUI thread.
        self._connection_changed.connect(self._on_connection_changed)

        self.base_pv = self.entry_pv = PV(pvname, connection_callback=self._conCB)

        # Initial value, read on the GUI thread with a bounded wait.
        if self.base_pv.wait_for_connection(timeout=connect_timeout):
            initial = self.base_pv.get(as_string=True, timeout=connect_timeout)
            if initial is None:
                self._show_disconnected()
            else:
                self._apply_value(initial, skip_highlight=True)
        else:
            logger.warning("EPICS_PV_WIDGET_CONNECT_TIMEOUT pv=%s", pvname)
            self._show_disconnected()

        # Value monitor: CA callback stores latest char_value, main-thread timer
        # applies it. use_char=True also gives enum PVs their string value.
        self._bridge = SignalQtBridge(
            self.base_pv,
            self._apply_value,
            use_char=True,
            coalesce_interval_ms=coalesce_interval_ms,
        )

    # ------------------------------------------------------------------
    # CA thread: must not touch any widget
    # ------------------------------------------------------------------

    def _conCB(self, conn=None, **kwargs):
        self._connection_changed.emit(bool(conn))

    # ------------------------------------------------------------------
    # GUI thread
    # ------------------------------------------------------------------

    def _on_connection_changed(self, conn):
        if conn:
            self.setColor(CONNECTED_COLOR)
        else:
            self._show_disconnected()

    def _show_disconnected(self):
        self._highlight_timer.stop()
        self.entry_var = DISCONNECTED_TEXT
        self.entry.setText(self.entry_var)
        self.setColor(DISCONNECTED_COLOR)

    def _apply_value(self, char_value, skip_highlight=False):
        if char_value is None:
            return
        self._highlight_timer.stop()
        self.entry_var = self._format(char_value)
        self.entry.setText(self.entry_var)
        if self.highlight_on_change and not skip_highlight:
            self.setColor(HIGHLIGHT_COLOR)
            self._highlight_timer.start()

    def _reset_color(self):
        self.setColor("None")

    def _format(self, value):
        # Same rules as qt_epics: numeric -> fixed precision, else str().
        try:
            val = float(value)
        except (TypeError, ValueError):
            return str(value)
        if self.precision in range(0, 5):
            return ("%." + str(self.precision) + "f") % val
        return "%.5f" % val

    # ------------------------------------------------------------------
    # Public API (compatible with qt_epics)
    # ------------------------------------------------------------------

    def getEntry(self):
        return self.entry

    def getBasePV(self):
        return self.base_pv

    def getField(self):
        return self.entry_var

    def setField(self, value):
        self.entry_var = value

    def setColor(self, color_s="pink"):
        self.entry.setStyleSheet("background-color: %s;" % color_s)

    def close(self):
        """Stop updates. Does not disconnect the underlying CA channel."""
        self._highlight_timer.stop()
        self._bridge.close()
        try:
            self.base_pv.connection_callbacks.remove(self._conCB)
        except ValueError:
            pass


class EpicsPVLabel(_EpicsPVWidgetBase):
    """Read-only ``QLabel`` bound to an EPICS PV."""

    def __init__(self, pvname, parent, input_width, precision=2, highlight_on_change=True, **kwargs):
        super().__init__(
            pvname, parent, input_width, precision, highlight_on_change, editable=False, **kwargs
        )


class EpicsPVEntry(_EpicsPVWidgetBase):
    """Editable ``QLineEdit`` bound to an EPICS PV.

    PV updates overwrite the text even while the user is editing (same as
    ``qt_epics``).
    """

    def __init__(self, pvname, parent, input_width, precision=2, highlight_on_change=True, **kwargs):
        super().__init__(
            pvname, parent, input_width, precision, highlight_on_change, editable=True, **kwargs
        )
