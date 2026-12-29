"""The app's window: what its Settings page can ask for, and when the browser is used instead."""
import re

from arena_stat_tracker.tracker import app, appwindow, dashboard, db, settings_page, share, stream, update, winstate


def _api(tmp_path, monkeypatch):
    monkeypatch.setenv("ARENA_STATS_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ARENA_STATS_ARENA_LOG_DIR", str(tmp_path / "arena"))
    return appwindow.Api()


def test_settings_only_calls_what_the_app_offers():
    """Every button on the page has a method behind it, and nothing private is reachable."""
    page = settings_page.body() + settings_page.stream_body() + settings_page.JS + dashboard.SETUP
    asked = set(re.findall(r'data-do="?(\w+)', page)) | set(re.findall(r"(?:run|api)\('(\w+)'", page))
    offered = {n for n in dir(appwindow.Api) if not n.startswith("_")}
    assert asked <= offered and "state" in asked and "read_games" in asked


def test_state_and_switches(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch)
    s = api.state()
    assert s["log_found"] is False and s["games"] == 0 and s["watching"] is False and s["version"] == update.__version__
    assert s["sharing"]["on"] is False and s["stream"]["on"] is False
    api.set_stream({"on": True, "layout": "card", "scope": "nonsense", "path": "C:\\x"})
    now = stream.load_settings()
    assert now["on"] is True and now["layout"] == "card" and now["scope"] == "session" and "path" not in now
    monkeypatch.setattr(share, "share_from_history", lambda: 0)
    assert api.set_sharing(True)["ok"] and share.load()["enabled"] is True
    assert api.set_sharing(False)["ok"] and share.load()["enabled"] is False


def test_jobs_say_what_went_wrong_and_run_one_at_a_time(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch)

    def no_meta():
        raise app.MetaError("the deck website could not be read")
    monkeypatch.setattr(app, "update_meta", no_meta)
    assert api.update_meta() == {"ok": False, "text": "Meta not updated: the deck website could not be read."}
    seen = []
    assert api._run("Outer", lambda: seen.append(api._run("Inner", lambda: None, "")), "Done.")["ok"]
    assert seen[0]["ok"] is False and "outer" in seen[0]["text"]
    assert api.set_style("Some Deck", "nonsense")["ok"] is False
    assert api.set_style("Some Deck", "combo")["ok"] is True


def test_small_window_when_the_page_cannot_be_shown(monkeypatch):
    used = []
    monkeypatch.setattr(app, "small_window", lambda minimized=False, copy=None: used.append(minimized) or 0)
    monkeypatch.setattr(appwindow, "available", lambda: False)
    app.run_window(True)
    monkeypatch.setattr(appwindow, "available", lambda: True)
    monkeypatch.setattr(appwindow, "run", lambda minimized, copy: False)      # the page never came up
    app.run_window(False)
    monkeypatch.setattr(appwindow, "run", lambda minimized, copy: True)
    app.run_window(False)
    assert used == [True, False]


def test_a_second_start_leaves_the_first_one_open(monkeypatch):
    monkeypatch.setattr(app, "small_window", lambda *a: 1 / 0)
    monkeypatch.setattr(appwindow, "available", lambda: 1 / 0)
    asked = []
    monkeypatch.setattr(winstate, "claim", lambda quiet: asked.append(quiet))
    assert app.run_window(False) == 0 and app.run_window(True) == 0 and asked == [False, True]


def test_window_place_is_only_used_when_it_makes_sense(tmp_path, monkeypatch):
    _api(tmp_path, monkeypatch)
    assert winstate.load_place() is None
    path = tmp_path / "data" / "tracker" / "window.json"
    path.parent.mkdir(parents=True)
    for bad in ("", "[]", '{"rect": [0, 0, 10]}', '{"rect": [0, 0, 10, 10]}', '{"rect": null}'):
        path.write_text(bad)
        assert winstate.load_place() is None
    path.write_text('{"rect": [-1500, 20, -300, 800], "maximized": true}')
    assert winstate.load_place() == {"rect": [-1500, 20, -300, 800], "maximized": True}


def test_old_meta_list_is_known(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch)
    assert api.state()["meta_days"] is None             # no list yet, so nothing to remind about
    page = dashboard.render_html(dashboard.build_data(db.connect(":memory:")))
    assert page.count("metaold\"") == 2 and page.count("id=metalater") == 1


def test_closing_keeps_tracking_unless_turned_off(tmp_path, monkeypatch):
    api = _api(tmp_path, monkeypatch)
    api.set_stream({"on": True})
    assert api.state()["keep"] is True
    api.set_keep(False)
    assert appwindow.keep_tracking() is False and stream.load_settings()["on"] is True      # the other switches stay
    assert appwindow._first_close() is True and appwindow._first_close() is False


def test_startup_switch_only_in_the_installed_app():
    from arena_stat_tracker.tracker import startup
    assert startup.state() == "" and startup.set_on(True) == "" and startup.started_by_windows() is False


def test_quit_argument_asks_the_running_copy(monkeypatch):
    asked = []
    monkeypatch.setattr(winstate, "ask_to_quit", lambda: asked.append(1) or True)
    monkeypatch.setattr(app, "run_window", lambda minimized=False: asked.append("opened"))
    assert app.main(["--quit"]) == 0 and asked == [1]


def test_a_file_that_is_busy_for_a_moment(tmp_path, monkeypatch):
    """Windows refuses to replace a file another program has open: wait for it instead of failing the start."""
    import os
    from arena_stat_tracker import paths
    real, tries = os.replace, []

    def busy(a, b):
        tries.append(b)
        if len(tries) < 3:
            raise PermissionError(13, "Access is denied")
        real(a, b)
    monkeypatch.setattr(paths.os, "replace", busy)
    monkeypatch.setattr(paths.time, "sleep", lambda s: None)
    (tmp_path / "a").write_text("new")
    (tmp_path / "b").write_text("old")
    paths.replace_file(str(tmp_path / "a"), str(tmp_path / "b"))
    assert (tmp_path / "b").read_text() == "new" and len(tries) == 3
