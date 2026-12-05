"""Desktop notification delivery, independent of task execution and MCP clients."""
import json


class NotificationPump:
    def __init__(self, store, send):
        self.store, self.send = store, send

    def poll(self):
        # A Windows toast sits at the bottom right, over the game's own buttons:
        # hold it until the run pauses for the user or ends.
        if self.store.driving_game():
            return
        for item in self.store.notifications(pending=True)['items'][:1]:
            # Mark only after handing it to the Windows tray successfully.
            if self.send(item['message'], item['title'], item['run_id']) is not False:
                self.store.mark_notification_shown(item['seq'])


def clickable_tray_class(base):
    class ClickableTray(base):
        notification_click = None

        def _on_notify(self, wparam, lparam):
            if lparam == 0x405:  # NIN_BALLOONUSERCLICK, Windows Shell notification.
                if self.notification_click:
                    self.notification_click()
            else:
                return super()._on_notify(wparam, lparam)
    return ClickableTray


def show_run_script(run_id):
    return "window.dispatchEvent(new CustomEvent('hub-notification-click',{detail:"+json.dumps({'run_id':run_id})+"}))"
