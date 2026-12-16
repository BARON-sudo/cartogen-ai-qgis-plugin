"""rc14 live run, row B4 (2026-12-15), real QGIS (CI live job): every "You" bubble logs where its text came from, as a label and a length, never the text.

The tester said a "You" message asking for print_map was not typed by them, and the model acted on it. Which way it reached the chat could not be told from the evidence; now the log
names it (typed, a staged starter, refinement card, chat link or chip, a queued job, a restored conversation)."""
import unittest
from unittest.mock import patch

from tests.test_chat_widget_live import _boot_qgis, _FakeAgent

try:
    from qgis.PyQt.QtCore import QUrl
    LIVE = True
except ImportError:
    LIVE = False


@unittest.skipUnless(LIVE, "requires real QGIS")
class TestUserMessageSourceLogged(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _boot_qgis()
        from cartogen_ai.core.ui.dock_widget import CartogenAiDockWidget
        cls.DockCls = CartogenAiDockWidget

    def setUp(self):
        from cartogen_ai.core.agent.chat_persistence import clear_saved_chat_history
        clear_saved_chat_history()
        self.dock = self.DockCls(agent_provider=lambda: _FakeAgent(script=[]))
        self.dock.show()
        self.addCleanup(self.dock.close)
        self.ct = self.dock.chat_tab_widget

    def _sources_logged_while(self, action):
        events = []
        with patch("cartogen_ai.core.ui.chat_tab_widget.log_event", side_effect=lambda name, **kw: events.append((name, kw))):
            action()
        return [kw for name, kw in events if name == "chat_user_message"]

    def test_a_message_the_person_types_is_logged_as_typed_with_its_length_and_no_text(self):
        logged = self._sources_logged_while(lambda: self.ct._add_message("user", "How many layers are open?"))
        self.assertEqual(len(logged), 1)
        self.assertEqual(logged[0]["source"], "typed")
        self.assertEqual(logged[0]["chars"], len("How many layers are open?"))
        self.assertNotIn("How many", repr(logged[0]))

    def test_text_staged_from_a_prompt_link_is_logged_as_that_link_only_if_sent_unchanged(self):
        self.ct._on_step_anchor_clicked(QUrl("cartogen://prompt/Print%20the%20map"))
        self.assertEqual(self.ct.input_edit.toPlainText(), "Print the map")
        logged = self._sources_logged_while(lambda: self.ct._add_message("user", "Print the map"))
        self.assertEqual(logged[0]["source"], "staged_prompt_link")
        self.ct._on_step_anchor_clicked(QUrl("cartogen://prompt/Print%20the%20map"))
        logged = self._sources_logged_while(lambda: self.ct._add_message("user", "Print the map at A3"))
        self.assertEqual(logged[0]["source"], "typed", "an edited message is the person's own")

    def test_the_label_is_used_once_not_for_the_next_message_too(self):
        self.ct._on_step_anchor_clicked(QUrl("cartogen://prompt/Print%20the%20map"))
        first = self._sources_logged_while(lambda: self.ct._add_message("user", "Print the map"))
        second = self._sources_logged_while(lambda: self.ct._add_message("user", "Print the map"))
        self.assertEqual((first[0]["source"], second[0]["source"]), ("staged_prompt_link", "typed"))

    def test_a_queued_job_is_logged_as_a_job(self):
        self.ct._job_queue_running = True
        logged = self._sources_logged_while(lambda: self.ct._add_message("user", "2. print the map"))
        self.assertEqual(logged[0]["source"], "job_queue")

    def test_an_assistant_message_logs_nothing(self):
        self.assertEqual(self._sources_logged_while(lambda: self.ct._add_message("assistant", "done")), [])


if __name__ == "__main__":
    unittest.main()
