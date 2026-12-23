"""
Ядро NeuroSecretary — конвейер обработки встречи, не зависящий от Django.

    файл → audio.py (ffmpeg, 16 кГц моно) → asr.py (faster-whisper, локально)
         → llm.py (GPT-1 аналитик по частям + GPT-2 секретарь) → report.py (Word)

Можно использовать из веб-интерфейса, из CLI (python -m core.cli) или из ноутбука.
"""
