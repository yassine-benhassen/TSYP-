# firmware/sdm/data

LittleFS image for the SDM flash. `prompts/<lang>/<id>.u8` are the spoken prompts
(8 kHz, unsigned 8-bit), generated and not committed:

```bash
python tools/make_prompts.py --lang en              # English (espeak-ng)
python tools/make_prompts.py --lang fr              # French (espeak-ng)
python tools/make_prompts.py --lang ar-tn --wav-dir my_recordings/   # Tunisian Arabic, recorded
cd firmware/sdm && pio run -t uploadfs
```

| id | prompt |
|----|--------|
| 1 | You seem impaired. Please stop safely. |
| 2 | ... + Check your glucose. (hypoglycemia / gradual) |
| 3 | Squeeze the wheel twice and repeat your sentence. (prompt 4 = same file, louder) |
| 5 | Safety system fault. Please stop safely. (SECURITY-DEGRADED) |

Select the language with `PROMPT_LANG` in `firmware/sdm/include/config.h`.
