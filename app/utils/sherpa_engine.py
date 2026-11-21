"""Adapter Supertonic 3; satu subprocess persisten, playback tetap milik worker."""
from .child_voice_engine import PersistentChildVoiceEngine
from .sherpa_assets import SAMPLE_RATE


class SherpaVoiceEngine(PersistentChildVoiceEngine):
    engine_name = 'sherpa'
    label = 'Sherpa-ONNX'
    process_module = 'app.utils.sherpa_process'
    sample_rate = SAMPLE_RATE
