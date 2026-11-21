"""Satu terminal: python -m app.launcher [--client]."""
from __future__ import annotations

import argparse

from dotenv import load_dotenv

from .config import PROJECT_ROOT
from .services.voice_service import VoiceValidationError, load_voice_settings
from .services.voice_launcher_service import ManagedVoice, set_state


def run(argv=None):
    parser = argparse.ArgumentParser(description='Launcher SIRASA')
    parser.add_argument('--client', action='store_true', help='Terminal tanpa worker suara lokal')
    args = parser.parse_args(argv)
    load_dotenv(PROJECT_ROOT / '.env', override=False)
    from .main import main
    if args.client:
        set_state('CLIENT')
        try:
            main()
        finally:
            set_state(None)
        return
    try:
        timeout = load_voice_settings().piper.timeout_seconds
        timeout = timeout if 1 <= timeout <= 300 else 45
    except VoiceValidationError:
        timeout = 45  # Worker akan melaporkan konfigurasi salah tanpa menutup UI.
    # Pocket init + sintesis + fallback Piper persistent/one-shot, playback dan cleanup.
    with ManagedVoice(shutdown_timeout=4 * timeout + 60):
        main()


if __name__ == '__main__':
    run()
