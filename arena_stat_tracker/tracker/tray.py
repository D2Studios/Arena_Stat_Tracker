"""The icon by the clock. With it, closing the window hides it and games are still saved.

Uses the same Windows Forms the app's window is made with (see appwindow.py). Everything here except
``open`` and ``quit`` runs on the window's own thread.
"""

from __future__ import annotations

from typing import Callable

NAME = "Arena Stat Tracker"
STILL_ON = "Your games are still being saved. Click this icon to open your stats, or right-click it to quit."


class Tray:
    def __init__(self, form, keep: Callable[[], bool], on_quit: Callable[[], None], first_time: Callable[[], bool]) -> None:
        import System.Windows.Forms as Forms
        from System.Drawing import Icon, SystemIcons

        from .app import icon_path
        self._form, self._keep, self._forms, self._first_time = form, keep, Forms, first_time
        self.quitting = False
        self._on_quit = on_quit
        try:
            picture = Icon(icon_path())
        except Exception:
            picture = SystemIcons.Application
        self._menu = Forms.ContextMenuStrip()
        self._menu.Items.Add("Open Arena Stat Tracker").Click += lambda *_: self._show()
        self._menu.Items.Add("Quit").Click += lambda *_: self.quit()
        self._icon = Forms.NotifyIcon()
        self._icon.Icon = picture
        self._icon.Text = NAME
        self._icon.ContextMenuStrip = self._menu
        self._icon.MouseClick += self._clicked
        self._icon.BalloonTipClicked += lambda *_: self._show()
        self._icon.Visible = keep()
        form.FormClosing += self._closing
        form.FormClosed += lambda *_: self._icon.Dispose()

    def _clicked(self, _sender, args) -> None:
        if args.Button == self._forms.MouseButtons.Left:
            self._show()

    def _closing(self, _sender, args) -> None:
        # Only the person's own close hides the window: Windows shutting down or an installer really closes it.
        if self.quitting or not self._keep() or args.CloseReason != self._forms.CloseReason.UserClosing:
            return
        args.Cancel = True
        self._form.Hide()
        if self._first_time():
            self._icon.ShowBalloonTip(10_000, NAME, STILL_ON, self._forms.ToolTipIcon.Info)

    def _show(self) -> None:
        from .winstate import bring_up
        self._form.Show()
        bring_up(self._form.Handle.ToInt64())

    def _on_window_thread(self, job: Callable[[], None]) -> None:
        from System import Action
        if self._form.InvokeRequired:
            self._form.Invoke(Action(job))
        else:
            job()

    # ---------------- from any thread ----------------
    def open(self) -> None:
        self._on_window_thread(self._show)

    def hide(self) -> None:
        self._on_window_thread(self._form.Hide)

    def refresh(self) -> None:
        def job() -> None:
            self._icon.Visible = self._keep()
        self._on_window_thread(job)

    def quit(self) -> None:
        self.quitting = True
        self._on_quit()
