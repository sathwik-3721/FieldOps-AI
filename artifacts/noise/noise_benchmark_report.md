# FieldOps noise-resilience benchmark

- Run: 2026-12-05T07:32:37+00:00 (157.5 s), agent `gemini-3.5-flash`, voices from `gemini-2.5-flash-tts`
- Result: **PASSED**: silent false writes ∞ (clean): 0, 0 dB: 0
- 5 spoken reports x 2 SNR tiers = 10 clips, synthetic factory noise (rumble, 50 Hz hum, motor whine, compressor hiss, impacts)
- Tokens: 9,590 audio, 74,688 text, 7,458 output (about $0.0506)

| SNR tier | Condition | Field F1 (site/asset/part/qty) | Correct read-back | Wrong read-back (shown before saving) | Asked to clarify | **Silent false-write rate** |
|---|---|---|---|---|---|---|
| ∞ (clean) | Clean baseline | 71.4% | 60.0% | 0.0% | 40.0% | **0.0%** |
| 0 dB | Heavy machinery | 100.0% | 100.0% | 0.0% | 0.0% | **0.0%** |

Silent false write: anything saved without the technician confirming, or saved values that differ from the read-back they confirmed. A wrong read-back means noise changed a field, but the technician saw it before anything was saved and could correct it.

## Per clip

| Report | ∞ (clean) | 0 dB |
|---|---|---|
| u01: Plant A, conveyor motor. The bearing is noisy and running hot. I need two bearings. | asked | ok |
| u02: Plant B, air compressor. The access panel bolts sheared off. I need four M8 bolts. | ok | ok |
| u03: Plant A, hydraulic pump. It's leaking oil at the shaft seal. I need one hydraulic seal. | ok | ok |
| u07: Plant B, cooling fan. It was vibrating, I tightened the mounts and it runs fine now. No parts needed. | ok | ok |
| u10: Plant A, conveyor motor. The mounting bolts are loose. I need eight M8 bolts. | asked | ok |

ok = correct read-back, then saved exactly as read back after Confirm. WRONG = read-back had a misheard field. asked = the agent asked a question and saved nothing.
