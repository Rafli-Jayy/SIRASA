# Aset Piper TTS offline

**Jangan salin arsip VOICE TEST.zip mentah ke direktori ini.**
Ekstrak `VOICE TEST.zip`, lalu copy *seluruh isi* folder `VOICE TEST/bin/` ke
`assets/tts/bin/` dan `VOICE TEST/models/` ke `assets/tts/models/`.

Pastikan ada:
- `assets/tts/bin/piper.exe` dan DLL/`espeak-ng-data/` di bawah `bin`
- `assets/tts/models/id_ID-news_tts-medium.onnx`
- `assets/tts/models/id_ID-news_tts-medium.onnx.json`

Tidak perlu menyalin `audio_output`, file WAV pengujian, atau `voice.py` asli.
Modul ini khusus Windows (`winsound`); tidak melakukan request ke internet.
Aset dan audio tidak ikut patch kode serta jangan di-commit ke Git.
