"""Adapter Pocket, dengan subprocess persisten dan cache offline."""
from .child_voice_engine import PersistentChildVoiceEngine
from .pocket_assets import CACHE


class PocketVoiceEngine(PersistentChildVoiceEngine):
    engine_name = 'pocket'
    label = 'Pocket'
    process_module = 'app.utils.pocket_process'

    def child_env(self):
        env = super().child_env()
        env.update(HF_HOME=str(CACHE), HF_HUB_CACHE=str(CACHE/'hub'),
                   HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
        return env
