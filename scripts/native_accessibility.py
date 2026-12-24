#!/usr/bin/python3
"""Exercise the live demo through XTest, libatspi and optionally Orca."""

import ctypes as c
import json
import os
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def launch():
    with tempfile.TemporaryDirectory(
        dir="/tmp/opencode" if Path("/tmp/opencode").is_dir() else None
    ) as home:
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "LANG", "LC_ALL")}
        env["OZAGIA_NATIVE_DIR"] = (
            os.getenv("OZAGIA_NATIVE_DIR")
            or sp.check_output(
                [
                    ROOT / ".venv/bin/python",
                    "-c",
                    'from ozagia.native_host import SDK; from pathlib import Path; print(Path.home()/".cache/ozagia"/f"native-{SDK}")',
                ],
                text=True,
            ).strip()
        )
        env["TMPDIR"] = home
        env.update(
            HOME=home,
            OZAGIA_ATSPI_ISOLATED=home,
            XDG_RUNTIME_DIR=home,
            QT_LINUX_ACCESSIBILITY_ALWAYS_ON="1",
            QT_QPA_PLATFORM="xcb",
            GSETTINGS_BACKEND="memory",
            PULSE_SERVER="unix:/nonexistent",
        )
        return sp.call(
            [
                "xvfb-run",
                "-a",
                "-s",
                "-screen 0 1600x1000x24 -nolisten tcp",
                "dbus-run-session",
                "--",
                "/usr/bin/python3",
                "-u",
                str(Path(__file__).resolve()),
                *sys.argv[1:],
            ],
            cwd=ROOT,
            env=env,
        )


def keyboard():
    x = c.CDLL("libX11.so.6")
    xt = c.CDLL("libXtst.so.6")
    x.XOpenDisplay.restype = c.c_void_p
    display = c.c_void_p(x.XOpenDisplay(None))
    assert display
    windows = sp.check_output(["xwininfo", "-root", "-tree"], text=True)
    wid = next(line.split()[0] for line in windows.splitlines() if '"Demo · Ozagia"' in line)
    x.XSetInputFocus(display, int(wid, 16), 2, 0)
    x.XSync(display, 0)

    def send(keys):
        codes = [
            x.XKeysymToKeycode(display, x.XStringToKeysym(k.encode())) for k in keys.split("+")
        ]
        assert all(codes)
        for pressed, seq in [(1, codes), (0, reversed(codes))]:
            for code in seq:
                xt.XTestFakeKeyEvent(display, code, pressed, 0)
        x.XSync(display, 0)

    return send


def run():
    import dbus

    status = dbus.SessionBus().get_object("org.a11y.Bus", "/org/a11y/bus")
    for prop in ("IsEnabled", "ScreenReaderEnabled"):
        status.Set(
            "org.a11y.Status",
            prop,
            dbus.Boolean(True),
            dbus_interface="org.freedesktop.DBus.Properties",
        )
    import gi

    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi, GLib

    Atspi.init()
    events = []

    def focused(event, *_):
        if event.detail1:
            events.append(event.source.path)

    listener = Atspi.EventListener.new(focused)
    listener.register("object:state-changed:focused")
    desktop = Atspi.get_desktop(0)
    address = str(status.GetAddress(dbus_interface="org.a11y.Bus"))
    sp.run(["xprop", "-root", "-f", "AT_SPI_BUS", "8s", "-set", "AT_SPI_BUS", address], check=True)

    def pump(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            GLib.MainContext.default().iteration(False)
            time.sleep(0.002)

    def tree(node):
        yield node
        for i in range(node.get_child_count()):
            yield from tree(node.get_child_at_index(i))

    log = Path.home() / "orca.log"
    processes = []
    try:
        if "--speech" in sys.argv:
            reader(processes, log, pump)
        app = sp.Popen([ROOT / ".venv/bin/python", "-m", "ozagia.native_workspace", "--demo"])
        processes.append(app)
        for _ in range(150):
            pump(0.1)
            if app.poll() is not None:
                raise RuntimeError(app.returncode)
            client = next(
                (
                    n
                    for n in tree(desktop)
                    if n.get_role_name() == "application" and n.get_process_id() == app.pid
                ),
                None,
            )
            if client and client.get_child_count():
                break
        else:
            raise RuntimeError("Demo did not register with AT-SPI")
        send = keyboard()
        required_speech = (
            'Confirm rejection', 'Review installation instructions', 'Awaiting accessibility review',
            'Pinned tree ID', 'Diff read-only text', 'Project members', 'Task · question',
        )

        def step(key, expected):
            current = []
            if key:
                events.clear()
                send(key)
            for attempt in range(30):
                pump(0.45 if not attempt else 0.1)
                try:
                    # The first dialog can also be listed as a top-level child.
                    nodes = {n.path: n for n in tree(client)}
                    controls = [
                        n for n in nodes.values() if n.get_role_name() in ("text", "push button")
                    ]
                    focused_nodes = [
                        n
                        for n in nodes.values()
                        if n.get_state_set().contains(Atspi.StateType.FOCUSED)
                    ]
                    current = (
                        [n for n in focused_nodes if n.path in events and n.get_name()]
                        if expected is None
                        else [n for n in focused_nodes if n in controls]
                    )
                    if (
                        len(current) == 1
                        and current[0].get_name().startswith(expected or "")
                        and current[0].path in events
                    ):
                        break
                except GLib.Error:
                    continue
            else:
                raise RuntimeError(
                    f"{key}: expected {expected}, got {[n.get_name() for n in current]}"
                )
            node = current[0]
            assert node.path in events, (key, expected, events)
            assert all(n.get_name().strip() for n in controls)
            row = dict(
                key=key,
                role=node.get_role_name(),
                name=node.get_name(),
                description=node.get_description(),
                other_focus=[n.get_role_name() for n in focused_nodes if n != node],
            )
            if row["role"] == "text":
                row["value"] = Atspi.Text.get_text(node, 0, -1)
            print(json.dumps(row, ensure_ascii=False))
            # AT-SPI can report focus before Orca has spoken the new control.
            # Avoid sending the next key while an assertion target is pending.
            if '--speech' in sys.argv:
                wanted = [s for s in required_speech if s in row['name'] or s in row['description']
                          or (s == 'Diff read-only text' and row['name'] == 'Diff')]
                if wanted:
                    for _ in range(30):
                        output = [line for line in log.read_text(errors='replace').splitlines()
                                  if 'SPEECH OUTPUT: ' in line]
                        if all(any(s in line for line in output) for s in wanted):
                            break
                        pump(0.1)
            return row, [n.get_name() for n in controls]

        journey(step)
        step("Control_L+f", "Search")
        wrap, _ = step("Shift_L+Tab", None)
        assert wrap["name"] == "Close"
        step("Tab", "Search")
        if "--speech" in sys.argv:
            pump(0.6)
            lines = log.read_text(errors="replace").splitlines()
            speech = [
                line.split("SPEECH OUTPUT: ")[1].split(" {")[0]
                for line in lines
                if "SPEECH OUTPUT: " in line
            ]
            print(json.dumps(dict(orca=speech), ensure_ascii=False))
            assert any("SPEECH DISPATCHER: Speaking" in line for line in lines)
            for phrase in required_speech:
                assert any(phrase in line for line in speech), phrase
    finally:
        for process in reversed(processes):
            process.terminate()
            try:
                process.wait(3)
            except sp.TimeoutExpired:
                process.kill()
                process.wait()


def journey(step):
    step("", "Needs you")
    step("Shift_L+Tab", "Search")
    step("Tab", "Needs you")
    step("space", "index · review-source")
    step("Tab", "release · check-tests")
    step("Return", "release · check-tests")
    step("Tab", "Review rejection")
    step("space", "Cancel")
    step("Tab", "Confirm rejection")
    step("space", "Return to queue")
    _, queue = step("Return", "index · review-source")
    assert "release · check-tests" not in queue
    step("Escape", "Needs you")
    step("Tab", "Projects")
    step("Return", "Publish approved instructions")
    card = "Review installation instructions"
    row, _ = step("Tab", card)
    assert "queued" in row["description"]
    assert "Awaiting accessibility review" in row["description"] and "high" in row["description"]
    step("Return", "Human change history")
    step("Escape", card)
    step("Escape", "Projects")
    for name in ("Linked delivery", "Sessions", "Code", "Changes"):
        step("Tab", name)
    for name in ("Delta review inbox", "change-1", "Review changes", "modified · file:README.md"):
        step("Return", name)
    diff, _ = step("Tab", "Diff")
    assert "README.md" in diff["description"] and "@@" in diff["value"]
    step("Tab", "Browse pinned tree")
    tree_id, _ = step("Tab", "Pinned tree ID")
    assert len(tree_id["value"]) == 64
    for name in ("Review changes", "change-1", "Delta review inbox", "Changes"):
        step("Escape", name)
    step("Tab", "Inference")
    step("Return", "inference_candidate")
    step("Tab", "Task · question")
    _, choices = step("Return", "local_inference_candidate")
    assert "Task · change" in choices
    step("Escape", "Inference")
    step("Tab", "Settings")
    step("Return", "Project members")
    step("Return", "Return to settings")
    step("Escape", "Project members")
    step("Escape", "Settings")


def reader(processes, log, pump):
    conf = Path.home() / "speechd.conf"
    conf.write_text(
        'AudioOutputMethod "alsa"\nAudioALSADevice "null"\nAddModule "espeak-ng" "sd_espeak-ng" "/etc/speech-dispatcher/modules/espeak-ng.conf"\nDefaultModule espeak-ng\n'
    )
    os.environ["SPEECHD_ADDRESS"] = "unix_socket:" + str(Path.home() / "sock")
    speech = sp.Popen(
        [
            "speech-dispatcher",
            "-s",
            "-C",
            str(Path.home()),
            "-S",
            str(Path.home() / "sock"),
            "-t",
            "15",
        ],
        stderr=sp.DEVNULL,
    )
    processes.append(speech)
    pump(0.4)
    orca = sp.Popen(["orca", "--debug-file", str(log), "-e", "speech", "-d", "braille"])
    processes.append(orca)
    pump(2)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--speech"]):
        sys.exit("usage: native_accessibility.py [--speech]")
    if os.getenv("OZAGIA_ATSPI_ISOLATED") != str(Path.home()):
        sys.exit(launch())
    run()
