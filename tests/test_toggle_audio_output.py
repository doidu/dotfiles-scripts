#!/usr/bin/env python3
"""Run with python3; fake audio commands leave real output unchanged."""
import json
import os
from pathlib import Path
import subprocess
import tempfile

SCRIPT = Path(__file__).resolve().parents[1] / "toggle-audio-output"
SINK = "alsa_output.pci-0000_0b_00.4.analog-stereo"
VOLUME_SCRIPT = SCRIPT.with_name("adjust-audio-volume")


def sink_state(port, left=65536, right=65536):
    return [{"name": SINK, "active_port": port, "mute": True, "volume": {
        "front-left": {"value": left}, "front-right": {"value": right},
    }}]


with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    fake = root / "pactl"
    fake.write_text('''#!/usr/bin/env python3
import json, os, pathlib, sys
root = pathlib.Path(os.environ["TEST_ROOT"])
state = root / "state"
if sys.argv[1:] == ["-f", "json", "list", "sinks"]:
    print(state.read_text())
elif sys.argv[1:] == ["get-default-sink"]:
    print(os.environ.get("DEFAULT_SINK", json.loads(state.read_text())[0]["name"]))
elif sys.argv[1] == "set-sink-volume":
    if os.environ.get("FAIL_VOLUME"):
        sys.exit(1)
    data = json.loads(state.read_text())
    assert sys.argv[2] == data[0]["name"]
    for channel, value in zip(["front-left", "front-right"], sys.argv[3:], strict=True):
        data[0]["volume"][channel]["value"] = int(value)
    state.write_text(json.dumps(data))
elif sys.argv[1] == "set-sink-mute":
    data = json.loads(state.read_text())
    data[0]["mute"] = sys.argv[3] == "1"
    state.write_text(json.dumps(data))
elif sys.argv[1] == "set-sink-port":
    assert (root / "automute").read_text().strip() == "-q -c Generic sset Auto-Mute Mode Disabled"
    if os.environ.get("FAIL_SWITCH"):
        sys.exit(1)
    data = json.loads(state.read_text())
    assert sys.argv[2] == data[0]["name"]
    data[0]["active_port"] = sys.argv[3]
    data[0]["mute"] = False  # The real device restores an unmuted port state.
    state.write_text(json.dumps(data))
else:
    sys.exit(2)
''')
    fake.chmod(0o755)
    mixer = root / "amixer"
    mixer.write_text('#!/bin/sh\n[ -z "$FAIL_MIXER" ] || exit 1\nprintf "%s\\n" "$*" > "$TEST_ROOT/automute"\n')
    mixer.chmod(0o755)
    notify = root / "hyprctl"
    notify.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$TEST_ROOT/notifications"\n')
    notify.chmod(0o755)
    wpctl = root / "wpctl"
    wpctl.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$TEST_ROOT/wpctl-call"\n')
    wpctl.chmod(0o755)
    env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}", TEST_ROOT=directory)

    for start, target, label in [
        ("analog-output-headphones", "analog-output-lineout", "Earphones (rear)"),
        ("analog-output-lineout", "analog-output-headphones", "Speaker (front)"),
        ("unexpected", None, "output switch failed"),
        (None, None, "output switch failed"),
    ]:
        state = sink_state(start) if start else []
        (root / "state").write_text(json.dumps(state))
        (root / "automute").write_text("Enabled")
        (root / "notifications").write_text("")
        result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True)
        assert (result.returncode == 0) == bool(target), result.stderr
        assert label in (root / "notifications").read_text()
        if target:
            actual = json.loads((root / "state").read_text())[0]
            assert actual["active_port"] == target
            assert actual["volume"]["front-left"]["value"] == 65536
            assert actual["volume"]["front-right"]["value"] == (47659 if target == "analog-output-lineout" else 65536)
            assert actual["mute"] is True

    (root / "state").write_text(json.dumps(sink_state("analog-output-headphones")))
    (root / "notifications").write_text("")
    result = subprocess.run(["bash", str(SCRIPT)], env=dict(env, FAIL_SWITCH="1"), capture_output=True)
    assert result.returncode != 0
    assert "output switch failed" in (root / "notifications").read_text()
    assert "Earphones (rear)" not in (root / "notifications").read_text()

    (root / "notifications").write_text("")
    result = subprocess.run(["bash", str(SCRIPT)], env=dict(env, FAIL_MIXER="1"), capture_output=True)
    assert result.returncode != 0
    assert "output switch failed" in (root / "notifications").read_text()
    assert "Earphones (rear)" not in (root / "notifications").read_text()

    # Correct balance after stepping, switching, clipping, and recovering from zero.
    for port in ["analog-output-lineout", "analog-output-headphones"]:
        for action, start, expected in [
            ("apply", 65536, 65536), ("down", 65536, 62259),
            ("up", 32768, 36045), ("up", 65536, 65536),
            ("down", 100, 0), ("up", 0, 3277), ("apply", 32768, 32768),
        ]:
            (root / "state").write_text(json.dumps(sink_state(port, start, start)))
            result = subprocess.run(["bash", str(VOLUME_SCRIPT), action], env=env, capture_output=True)
            assert result.returncode == 0, result.stderr
            actual = json.loads((root / "state").read_text())[0]
            assert actual["volume"]["front-left"]["value"] == expected
            right = actual["volume"]["front-right"]["value"]
            assert right == (round(expected * 47659 / 65536) if port == "analog-output-lineout" else expected)
            assert actual["mute"] is True

    # Other default devices retain the existing wpctl behavior.
    result = subprocess.run(["bash", str(VOLUME_SCRIPT), "up"], env=dict(env, DEFAULT_SINK="usb-output"), capture_output=True)
    assert result.returncode == 0, result.stderr
    assert (root / "wpctl-call").read_text().strip() == "set-volume -l 1 @DEFAULT_AUDIO_SINK@ 5%+"
    for action in ["invalid", "apply"]:
        result = subprocess.run(["bash", str(VOLUME_SCRIPT), action], env=dict(env, FAIL_VOLUME="1"), capture_output=True)
        assert result.returncode != 0

print("PASS: output switching, calibrated balance, volume bounds, zero recovery, mute preservation, and failures")
