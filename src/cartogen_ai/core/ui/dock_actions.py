"""Small actions the dock header's menus run (UI-04), kept out of the larger dialog modules."""
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtWidgets import QMessageBox

from .dialog_messages import push_dialog_message


def clear_saved_chat_question(count):
    """The confirmation text for deleting the conversation saved in the project file. Pure."""
    return (f"Permanently delete the conversation saved in this project's file ({count} messages)?\n\n"
            "The conversation on screen is not affected, and copies of the project file that were already shared keep their own copy.")


def confirm_and_clear_saved_chat(parent):
    """Asks first (No is the default), then deletes the saved conversation and says what happened. Returns True when it was deleted."""
    from ..agent import chat_persistence
    title = QCoreApplication.translate("CartogenAI", "Clear Saved Chat")
    stored = len(chat_persistence.load_chat_transcript())
    reply = QMessageBox.question(parent, title, clear_saved_chat_question(stored),
                                 QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
    if reply != QMessageBox.StandardButton.Yes:
        return False
    result = chat_persistence.clear_saved_chat_history()
    if result.get("success"):
        push_dialog_message(parent, "Clear Saved Chat",
                            f"Deleted {result.get('removed', 0)} saved messages from this project. Save the project to keep the change.", "success")
        return True
    push_dialog_message(parent, "Clear Saved Chat", "Could not delete the saved conversation.", "warning")
    return False
