"""Fixed device enumeration helper. No configs, recorder, models or credentials."""

import json
import sys
from dataclasses import asdict
from pathlib import Path


def main():
    if sys.argv[1:] == ["--outputs"]:
        import sounddevice as sd

        devices = []
        for index, device in enumerate(sd.query_devices()):
            if device["max_output_channels"] <= 0:
                continue
            entry = {
                "index": index,
                "name": device["name"],
                "hostapi": sd.query_hostapis(device["hostapi"])["name"],
                "max_output_channels": int(device["max_output_channels"]),
            }
            for mode, rate in (("piper", 22050), ("silero", 48000)):
                try:
                    sd.check_output_settings(
                        device=index, channels=1, dtype="int16", samplerate=rate
                    )
                    entry[mode] = True
                except Exception:
                    entry[mode] = False
            devices.append(entry)
        print(json.dumps(devices, ensure_ascii=True))
        return
    if sys.argv[1:]:
        raise ValueError("unknown_probe_option")
    from martin_ai.character_launcher import selected_voice_project, verify_combat

    project = Path(__file__).resolve().parents[1]
    combat = selected_voice_project(project)
    verify_combat(project, combat)
    sys.path.insert(0, str(combat / "MartinVoice"))
    from martin_voice.audio_input import list_input_devices

    print(
        json.dumps([asdict(d) for d in list_input_devices(16000, 1)], ensure_ascii=True)
    )


if __name__ == "__main__":
    main()
