#!/usr/bin/env python3
"""Run with python3; fake pactl/hyprctl/amixer/notify-send leave real audio unchanged."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

SCRIPT = Path(__file__).resolve().parents[1] / "audio"
PCI = "alsa_output.pci-0000_0b_00.4.analog-stereo"
USB = "alsa_output.usb-Apple__Inc._EarPods_X-00.analog-stereo"
FULL = 65536
RATIO = 47659 / FULL

FAKE_PACTL = '''#!/usr/bin/env python3
import json, os, pathlib, sys
path = pathlib.Path(os.environ["TEST_ROOT"]) / "audio.json"
data = json.loads(path.read_text())
sink = lambda name: next(s for s in data["sinks"] if s["name"] == name)
args = sys.argv[1:]
if args[:3] == ["-f", "json", "list"]:
    print(json.dumps(data[args[3]]))
elif args == ["get-default-sink"]:
    print(data["default"])
elif args[0] == "set-default-sink":
    data["default"] = sink(args[1])["name"]
elif args[0] == "set-sink-port":
    sink(args[1])["active_port"] = args[2]
elif args[0] == "set-sink-volume":
    for channel, value in zip(["front-left", "front-right"], args[2:], strict=True):
        # QUANTIZE mimics a hardware mixer that reports a rounded level back.
        step = int(os.environ.get("QUANTIZE", "1"))
        sink(args[1])["volume"][channel]["value"] = int(value) // step * step
elif args[0] == "set-sink-mute":
    sink(args[1])["mute"] = args[2] == "1"
elif args[0] == "move-sink-input":
    next(s for s in data["sink-inputs"] if s["index"] == int(args[1]))["sink"] = sink(args[2])["index"]
elif args[0] == "set-sink-input-volume":
    stream = next(s for s in data["sink-inputs"] if s["index"] == int(args[1]))
    for value in stream["volume"].values():
        value["value"] = int(args[2])
else:
    sys.exit(2)
path.write_text(json.dumps(data))
'''
FAKE_HYPRCTL = '''#!/bin/sh
if [ "$1" = activewindow ]; then printf '%s\\n' "$WINDOW"; else printf '%s\\n' "$*" >> "$TEST_ROOT/hyprctl.log"; fi
'''
FAKE_NOTIFY = '''#!/bin/sh
[ -z "$NO_DAEMON" ] || exit 1
printf '%s\\n' "$*" > "$TEST_ROOT/popup"; echo 7
'''


def stereo(left, right=None):
    return {"front-left": {"value": left}, "front-right": {"value": left if right is None else right}}


def stream(index, pid, app, level=FULL):
    return {"index": index, "sink": 1, "volume": stereo(level),
            "properties": {"application.process.id": str(pid), "application.name": app}}


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    for name, body in [("pactl", FAKE_PACTL), ("hyprctl", FAKE_HYPRCTL), ("notify-send", FAKE_NOTIFY),
                       ("amixer", '#!/bin/sh\nprintf "%s\\n" "$*" > "$TEST_ROOT/amixer"\n')]:
        (root / name).write_text(body)
        (root / name).chmod(0o755)
    env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}", TEST_ROOT=directory,
               XDG_STATE_HOME=str(root / "state"), WINDOW=json.dumps({"pid": 100, "class": "floorp"}))

    def reset(usb=True, default=PCI):
        ports = [{"name": p, "availability": "available"} for p in ("analog-output-lineout", "analog-output-headphones")]
        sinks = [{"index": 1, "name": PCI, "mute": False, "volume": stereo(FULL),
                  "active_port": "analog-output-headphones", "ports": ports}]
        if usb:
            sinks.append({"index": 2, "name": USB, "mute": False, "volume": stereo(FULL * 2 // 5),
                          "active_port": "analog-output-headphones", "ports": []})
        streams = [stream(10, 100, "Floorp"), stream(11, 100, "Floorp"), stream(12, 555, "Floorp"),
                   stream(13, 999, "mpv")]
        (root / "audio.json").write_text(json.dumps({"default": default, "sinks": sinks, "sink-inputs": streams}))
        for name in ["state", "popup", "hyprctl.log"]:
            subprocess.run(["rm", "-rf", str(root / name)])

    def audio(action, **extra):
        result = subprocess.run([str(SCRIPT), action], env=dict(env, **extra), capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
        data = json.loads((root / "audio.json").read_text())
        return data, {s["name"]: s for s in data["sinks"]}

    def close(actual, expected):
        return all(abs(a - b) < 0.02 for a, b in zip(actual, expected, strict=True))

    def levels(sink):
        return [round(sink["volume"][c]["value"] * 100 / FULL, 2) for c in ("front-left", "front-right")]

    # Cycle order front -> rear -> usb -> front, moving streams; rear seeds the old calibration.
    reset()
    data, sinks = audio("cycle")
    assert sinks[PCI]["active_port"] == "analog-output-lineout" and data["default"] == PCI
    assert close(levels(sinks[PCI]), [100, 72.72])
    assert (root / "amixer").read_text().strip() == "-q -c Generic sset Auto-Mute Mode Disabled"
    data, sinks = audio("cycle")
    assert data["default"] == USB and {s["sink"] for s in data["sink-inputs"]} == {2}
    assert levels(sinks[USB]) == [40, 40]
    data, sinks = audio("cycle")
    assert data["default"] == PCI and sinks[PCI]["active_port"] == "analog-output-headphones"
    assert close(levels(sinks[PCI]), [100, 100]) and {s["sink"] for s in data["sink-inputs"]} == {1}

    # Missing EarPods are skipped.
    reset(usb=False)
    audio("cycle")
    data, sinks = audio("cycle")
    assert sinks[PCI]["active_port"] == "analog-output-headphones"

    # Overall volume keeps the ratio, even through 0%; channel steps change only one side.
    reset()
    audio("cycle")  # rear: 100 / 72.72
    _, sinks = audio("down")
    assert close(levels(sinks[PCI]), [95, round(95 * RATIO, 2)])
    for _ in range(25):
        audio("down")
    for _ in range(2):
        _, sinks = audio("up")
    assert close(levels(sinks[PCI]), [10, round(10 * RATIO, 2)])
    _, sinks = audio("right-up")
    assert close(levels(sinks[PCI]), [10, round(10 * RATIO + 2, 2)])
    _, sinks = audio("left-down")  # 10 -> 8 would cross R 9.27, so it stops on it
    left, right = sinks[PCI]["volume"]["front-left"]["value"], sinks[PCI]["volume"]["front-right"]["value"]
    assert left == right and close([left * 100 / FULL], [10 * RATIO + 2])
    assert "System  9.3%" in (root / "popup").read_text()

    # Detent: rear right steps from 72.72 land exactly on L 100, combine, then continue past.
    reset()
    audio("cycle")
    for _ in range(13):
        _, sinks = audio("right-up")
    assert close(levels(sinks[PCI]), [100, 98.72])
    assert "L 100.0%  R 98.7%" in (root / "popup").read_text()
    _, sinks = audio("right-up")
    assert sinks[PCI]["volume"]["front-left"] == sinks[PCI]["volume"]["front-right"]
    assert "System  100%" in (root / "popup").read_text()
    assert json.loads((root / "state/audio/state.json").read_text())["rear"]["ratio"] == [1.0, 1.0]
    for action in ["down"] * 7 + ["up"] * 3:  # Centered stays exactly equal at every level.
        _, sinks = audio(action)
        assert sinks[PCI]["volume"]["front-left"] == sinks[PCI]["volume"]["front-right"]
    assert "System  80%" in (root / "popup").read_text()
    _, sinks = audio("right-up")
    assert close(levels(sinks[PCI]), [80, 82]) and "L 80.0%  R 82.0%" in (root / "popup").read_text()

    # Close but not exact never combines: 80.5 vs 80 shows both with one decimal.
    reset()
    data = json.loads((root / "audio.json").read_text())
    data["sinks"][0]["volume"] = stereo(round(0.8 * FULL), round(0.805 * FULL))
    (root / "audio.json").write_text(json.dumps(data))
    audio("show")
    assert "System   L 80.0%  R 80.5%" in (root / "popup").read_text()
    data["sinks"][0]["volume"] = stereo(round(0.8 * FULL), round(0.8 * FULL) + 1)  # one raw unit apart
    (root / "audio.json").write_text(json.dumps(data))
    audio("show")
    assert "System   L 80.0%  R 80.0%" in (root / "popup").read_text()

    # A mixer that rounds the level must not be mistaken for an outside change (no drift).
    reset()
    for action in ["down"] * 3 + ["left-down"] * 2 + ["up"]:
        audio(action, QUANTIZE="479")
    saved = json.loads((root / "state/audio/state.json").read_text())["front"]
    assert saved["master"] == 90 and close([saved["master"] * saved["ratio"][0]], [81 * 90 / 85])

    # Corrupt or invalid saved state is ignored instead of crashing.
    for bad in ["{not json", '{"front": {"master": "x"}}', '{"front": {"master": 50, "ratio": [0, 0], "mute": false}}', "[]"]:
        reset()
        (root / "state/audio").mkdir(parents=True)
        (root / "state/audio/state.json").write_text(bad)
        _, sinks = audio("down")
        assert close(levels(sinks[PCI]), [95, 95])

    # Cap at 150%; the louder side stops and the quieter keeps its ratio.
    reset()
    for _ in range(12):
        _, sinks = audio("up")
    assert close(levels(sinks[PCI]), [150, 150])
    _, sinks = audio("left-up")
    assert close(levels(sinks[PCI]), [150, 150])
    # Above 100% the bar is full with an orange overlay for the excess; mako gets audio.boost.
    popup = (root / "popup").read_text()
    assert '<span foreground="#D65D0E">' + "█" * 10 + "</span>" + "█" * 10 + " 150%" in popup, popup
    assert "-c audio.boost" in popup and "int:value:50" in popup

    # Reset: system 50% centered and unmuted, focused app 100%, other apps untouched.
    reset()
    audio("cycle")  # rear, with its calibration
    audio("mute")
    audio("window-down")
    data, sinks = audio("reset")
    assert close(levels(sinks[PCI]), [50, 50]) and sinks[PCI]["mute"] is False
    assert {s["index"]: levels(s) for s in data["sink-inputs"]} == {
        10: [100, 100], 11: [100, 100], 12: [100, 100], 13: [100, 100]}
    assert "█" * 10 + "░" * 10 + " 50%" in (root / "popup").read_text()
    audio("show")
    assert "Balance  centered" in (root / "popup").read_text()

    # Every output remembers its own level, balance and mute.
    reset()
    audio("down")
    audio("left-down")
    audio("mute")  # front: L 93 R 95, muted
    data, sinks = audio("cycle")
    # Rear is seen for the first time here: it starts at front's level with its calibration.
    assert sinks[PCI]["mute"] is False and close(levels(sinks[PCI]), [95, 95 * RATIO])
    audio("cycle")
    data, sinks = audio("cycle")
    assert sinks[PCI]["mute"] is True and close(levels(sinks[PCI]), [93, 95])
    assert "muted (L 93.0%  R 95.0%)" in (root / "popup").read_text()
    assert "-c audio.muted" in (root / "popup").read_text() and "-r 7" in (root / "popup").read_text()

    # Changes made outside the script are adopted.
    reset()
    data = json.loads((root / "audio.json").read_text())
    data["sinks"][0]["volume"] = stereo(FULL // 2, FULL // 4)
    (root / "audio.json").write_text(json.dumps(data))
    _, sinks = audio("up")
    assert close(levels(sinks[PCI]), [55, 27.5])

    # Window volume moves the whole app (all Floorp streams, other process too), equal on L/R.
    reset()
    data, _ = audio("window-down")
    volumes = {s["index"]: levels(s) for s in data["sink-inputs"]}
    assert volumes == {10: [95, 95], 11: [95, 95], 12: [95, 95], 13: [100, 100]}, volumes
    assert "Floorp  95%  (3 streams)" in (root / "popup").read_text()
    assert "█" * 19 + "░" + " 95%" in (root / "popup").read_text()
    audio("window-up", WINDOW=json.dumps({"pid": 4242, "class": "kitty"}))
    assert "kitty  no audio" in (root / "popup").read_text()

    # Detail popup.
    reset()
    audio("cycle")
    audio("show")
    popup = (root / "popup").read_text()
    for text in ["Output   Headphones (rear)", "System   L 100.0%  R 72.7%", "Balance  R -8.3 dB", "Mute     off"]:
        assert text in popup, popup

    # No notification daemon falls back to hyprctl notify; unknown output fails loudly.
    reset()
    audio("up", NO_DAEMON="1")
    assert "notify -1 1500" in (root / "hyprctl.log").read_text()
    reset(default="hdmi")
    result = subprocess.run([str(SCRIPT), "up"], env=env, capture_output=True, text=True)
    assert result.returncode == 1 and "up failed" in (root / "hyprctl.log").read_text()
    result = subprocess.run([str(SCRIPT), "bogus"], env=env, capture_output=True, text=True)
    assert result.returncode == 1 and "Usage" in result.stderr

print("PASS: cycling, skip missing, ratio-preserving volume, channel steps, cap, per-output memory, "
      "external sync, whole-app window volume, popups, fallback and failures")
