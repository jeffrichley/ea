# Research: lightweight voice for agents

Ticket: [#8](https://github.com/jeffrichley/ea/issues/8), map [#1](https://github.com/jeffrichley/ea/issues/1). Researched 2026-12-02. Prices and claims are as the cited pages stated them on that date.

## Question

Which speech-out (TTS) and speech-in (STT) options give an assistant a good voice without loading the box the way agent_core's Qwen3-TTS does? Compare on quality, latency, CPU/GPU/RAM, cost, macOS and Linux/WSL support, and streaming.

## Answer in brief

- **TTS, local default: Kokoro-82M** (Apache-2.0, 82M params, ~80 MB quantized ONNX). It runs on CPU on Linux, WSL and macOS, and it is the best-documented small model. **It can't clone voices**: it ships 54 preset voices.
- **TTS, local with cloning: Kyutai Pocket TTS** (MIT, ~100M params). It claims ~200 ms to first audio and ~6x real-time on 2 CPU cores of an M4 MacBook Air, with streaming and zero-shot cloning from a WAV file. Standalone binaries cover Linux, macOS and Windows. This is the closest light swap for agent_core's per-agent cloned voices.
- **TTS, hosted: ElevenLabs Flash** ($0.04 per 1K chars, ~75 ms) for quality and cloning. **Deepgram Aura-2** ($0.030 per 1K chars) is the cheapest. Cartesia Sonic is in the same band on credits. OpenAI `gpt-4o-mini-tts` is billed by tokens.
- **STT, local: faster-whisper** on Linux/WSL, which Jeff's own `vox` already uses. **whisper.cpp** on macOS, because it runs on Metal or the Neural Engine. The `small` model takes ~0.85 to 1.5 GB of RAM on CPU with int8. Parakeet TDT 0.6B v3 and Moonshine are stronger or faster alternatives worth a benchmark.
- **STT, hosted:** OpenAI `gpt-4o-mini-transcribe` ($0.003/min) and Deepgram Nova-3 ($0.0043/min batch, $0.0048/min streaming) are cheap. For a single principal, usage costs pennies a month.
- **Recommended shape:** voice is a pluggable backend behind one interface. Ship a local CPU-only default (Kokoro or Pocket TTS, plus faster-whisper or whisper.cpp) with no torch-CUDA dependency, and offer an optional hosted backend for anyone who wants better quality.

## Baseline: what agent_core does today

Source: the old system's private repo (its voice package and design spec).

- The bus daemon holds **one warm Qwen3-TTS model in VRAM** and clones a voice per agent through in-context learning (ICL). Each agent's MCP tool `synthesize_speech(text, seed)` returns a WAV path.
- The design rules out streaming and live playback: output is a whole utterance as a WAV file.
- The dependency is torch 2.11 with `cpu` or `cu130` extras, plus a vendored copy of `QwenLM/Qwen3-TTS`. Qwen3-TTS comes in 0.6B and 1.7B sizes (released 2026-01-22, per its README).
- **STT:** agent_core has no STT package. Jeff's separate repo `jeffrichley/vox` (published on PyPI as `vox-core`) does push-to-talk and continuous dictation locally with **faster-whisper**, and ships binaries for Windows, macOS and Linux.

Cloning matters here. agent_core gives every agent its own cloned voice. If ea keeps that, the TTS choice narrows to Pocket TTS locally, or ElevenLabs or Cartesia hosted. If preset voices are acceptable, Kokoro is the simplest choice.

## TTS options

### Local

| Option | Size | License | Hardware and speed (as claimed) | Cloning | Streaming | Platforms |
|---|---|---|---|---|---|---|
| **Kokoro-82M** v1.0 (2025-01-27) | 82M params; ONNX ~300 MB, ~80 MB quantized | Apache-2.0 weights; kokoro-onnx code MIT | CPU or GPU. "Near real-time on macOS M1" (kokoro-onnx). Hosted serving cost "under $1 per million characters" | No: 54 preset voices across 8 languages | The Python package yields audio per segment, so playback can start early. No token-level streaming documented | Python `kokoro` (needs espeak-ng) or `kokoro-onnx` (Python 3.10 to 3.13, ONNX Runtime, CPU/GPU) |
| **Pocket TTS** (Kyutai, tech report 2026-01) | ~100M params; English-only variants down to 1.9M | MIT | ~200 ms to first chunk, ~6x real-time on an M4 Air CPU using 2 cores. No GPU speedup on Apple Silicon | Yes: zero-shot from a WAV file (`--voice`) | Yes: streams audio and handles long input | Python 3.10 to 3.14 with torch 2.5+ (use the CPU wheel on Linux, because the CUDA build adds GB), or standalone binaries for Linux and macOS (x86/ARM) and Windows x86. Also `uvx pocket-tts` |
| **Piper** (`piper-tts`, OHF-Voice) | Small per-voice ONNX models | **GPL-3.0** | Described as "fast" with no published benchmark. Long the Raspberry Pi default | No | Not documented | `pip install piper-tts`. **The project is asking for maintainers** |
| Kitten TTS | ~15M params, <25 MB | — | Very small, CPU | No | — | English only. Secondary sources only, so not verified |
| Qwen3-TTS (baseline) | 0.6B / 1.7B | Apache-2.0 | Torch, sized for a GPU. Its README claims streaming latency "as low as 97ms" | Yes: 3-second clone | Yes, though agent_core doesn't use it | Heavy: torch plus a CUDA wheel |

Sources: [Kokoro model card](https://huggingface.co/hexgrad/Kokoro-82M); [kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx); [Pocket TTS](https://github.com/kyutai-labs/pocket-tts); [Piper](https://github.com/OHF-Voice/piper1-gpl); Qwen3-TTS README; Kitten TTS from [an NYU write-up](https://rits.shanghai.nyu.edu/ai/kittentts-state-of-the-art-voice-synthesis-in-under-25-mb/), which is a secondary source.

Notes:
- Kokoro's speed on a WSL box and on an Intel or Apple Mac is **not benchmarked by a primary source**. Community reports call it real-time-plus on CPU. Run a 30-minute benchmark before committing.
- Piper's GPL-3.0 license matters if ea is ever distributed with Piper bundled. The maintainer call is a risk.
- The macOS built-in `say` command (AVSpeechSynthesizer) needs no install at all. It is a viable zero-dependency fallback on a Mac, at lower quality. It wasn't researched further.

### Hosted

| Service | Model | Price | Latency (vendor claim) | Cloning | Streaming |
|---|---|---|---|---|---|
| **ElevenLabs** | Flash / Turbo | $0.04 per 1K chars (~$0.04/min) | ~75 ms | Yes | Yes (HTTP stream and WebSocket) |
| | v3, Multilingual v2 | $0.08 per 1K chars | v3 Conversational ~280 ms | Yes | Yes |
| | Plans | Free 10K chars/mo; Starter $6/mo 75K; Creator $22/mo 275K | | | |
| **Deepgram** | Aura-2 | $0.030 per 1K chars; $200 free credit with no card | — | No | Yes |
| **Cartesia** | Sonic 3.6 (`sonic-3.6`, snapshot 2026-08-27), 44 languages | 1 credit/char (~750 to 800 credits per audio minute). Free 20K credits/mo; Pro $5/mo 100K (~133 min) | The pricing page states no figure | Yes | Yes (WebSocket, per Cartesia docs) |
| **OpenAI** | `gpt-4o-mini-tts` | $0.60 per 1M text tokens in, $12.00 per 1M audio tokens out | — | No (preset voices, steerable by instructions) | Yes |
| | `tts-1` / `tts-1-hd` | $15 / $30 per 1M chars | — | No | Yes |

Sources: [ElevenLabs API pricing](https://elevenlabs.io/pricing/api); [Deepgram pricing](https://deepgram.com/pricing); [Cartesia pricing](https://cartesia.ai/pricing); [Cartesia latest models](https://docs.cartesia.ai/build-with-cartesia/tts-models/latest); [OpenAI pricing](https://developers.openai.com/api/docs/pricing).

Cost at one principal's scale: an assistant that speaks 20 minutes a day is ~20K chars/day, or ~600K chars/month. That comes to roughly **$18/mo on Deepgram Aura-2, $24/mo on ElevenLabs Flash, and $48/mo on ElevenLabs v3**. On Cartesia, Pro's 100K credits run out in a few days, and overage costs $65 per 1M credits. Local TTS costs $0. The hosted choice is a quality decision, not a necessity.

## STT options

### Local

| Option | License | Footprint and speed (as claimed) | Streaming | Platforms |
|---|---|---|---|---|
| **faster-whisper** (CTranslate2) | MIT | CPU, `small`, int8: 13 min of audio in 1m42s, **1477 MB RAM** (i7-12700K, 8 threads). GPU, `large-v2`, int8: 59 s, 2926 MB VRAM | No built-in streaming API. `transcribe()` is a generator. WhisperLive and whisper-streaming wrap it | Linux and Windows. CUDA needs cuBLAS and cuDNN 9. **No Metal support**, so it runs CPU-only on macOS |
| **whisper.cpp** | MIT | RAM by model: tiny ~273 MB, base ~388 MB, **small ~852 MB**, medium ~2.1 GB, large ~3.9 GB | `whisper-stream` mic example (0.5 s steps). Silero VAD built in | **Metal on Apple Silicon**, Core ML encoder on the Neural Engine (">3x faster than CPU"), CUDA, Vulkan. A good macOS fit |
| **Parakeet TDT 0.6B v3** (NVIDIA, 2025-08-14) | CC-BY-4.0 | 0.6B params, ≥2 GB RAM. Open ASR average WER 6.34%. Built for NVIDIA GPUs; community ONNX (CPU), MLX and Core ML builds exist | Chunked streaming through NeMo | Linux first. macOS through community MLX/Core ML ports. 25 European languages |
| **Moonshine** (moonshine-ai) | MIT, except legacy non-English non-streaming models (non-commercial) | Models down to ~1 MB. Claims higher accuracy than Whisper Large V3. No latency figure published | **Yes, built for live streaming**: transcribes while the user is still talking | `pip install moonshine-voice`. macOS, Linux, Windows, Raspberry Pi |

Sources: [faster-whisper](https://github.com/SYSTRAN/faster-whisper); [whisper.cpp](https://github.com/ggml-org/whisper.cpp); [Parakeet TDT 0.6B v3 model card](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3); [Moonshine](https://github.com/moonshine-ai/moonshine). Community ports: [Parakeet ONNX](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx), [Parakeet Core ML](https://huggingface.co/FluidInference/parakeet-tdt-0.6b-v3-coreml).

Apple's on-device Speech framework (`SpeechAnalyzer`, introduced at WWDC 2025) offers zero-install live STT on recent macOS. The docs page didn't render for this research, so its macOS version requirement is unverified.

### Hosted

| Service | Model | Price | Streaming |
|---|---|---|---|
| OpenAI | `gpt-4o-mini-transcribe` | ~$0.003/min | Batch. Live models cost $0.017/min (`gpt-live-transcribe`, `gpt-realtime-whisper`) |
| | `gpt-transcribe` / `gpt-4o-transcribe` / Whisper | ~$0.0045 / $0.006 / $0.006 per min | Batch |
| Deepgram | Nova-3 monolingual | $0.0043/min batch, $0.0048/min streaming (streaming price marked promo) | Yes |
| | Flux (English) | $0.0065/min streaming | Yes (built for turn-taking) |
| ElevenLabs | Scribe v2/v3 | $0.20/hr batch, $0.22/hr realtime (~150 ms) | Yes |
| Cartesia | Ink | 3 credits per audio second (~$0.40/hr on Scale) | Yes |

Sources: [OpenAI pricing](https://developers.openai.com/api/docs/pricing); [Deepgram pricing](https://deepgram.com/pricing); [ElevenLabs API pricing](https://elevenlabs.io/pricing/api); [Cartesia pricing](https://cartesia.ai/pricing).

ElevenLabs Scribe lists $0.20/hr on its API pricing page, which is far below everyone else's per-minute rates. Treat it as the page's claim and confirm it at signup.

At one principal's scale, an hour of dictation a day costs under $10/mo on any hosted STT. Local STT is already solved for Jeff through `vox`.

## Comparison against the map's constraints

| Constraint (map #1) | Local small models | Hosted APIs |
|---|---|---|
| "Voice must be far lighter on the box" | Kokoro and Pocket TTS run on CPU in ≤~1 GB with no CUDA wheel. whisper.cpp `small` takes ~0.85 GB | Near zero load on the box |
| macOS as important as Linux/WSL | Pocket TTS ships binaries for both. whisper.cpp uses Metal/Core ML. faster-whisper is CPU-only on Mac | Platform-neutral |
| Session stays responsive | Run synthesis out of process (a sidecar or subprocess) so it never blocks the session | Network calls; also async |
| Install by others | No API key needed. Models download on first run | Each principal needs a vendor account and key, plus a monthly bill |
| Cost | $0 | ~$18 to $50/mo TTS at heavy use; STT pennies |

## Recommendation for the spec

1. **Define a `VoiceBackend` seam** with two operations: `speak(text) -> audio stream or file` and `transcribe(audio) -> text`. Agents never see the backend. This keeps agent_core's isolation idea, where each agent is bound to one voice, without binding ea to one model.
2. **Default local backend: CPU-only, with no torch-CUDA dependency.**
   - TTS: **Pocket TTS** if per-agent cloned voices stay a requirement, otherwise **Kokoro (ONNX)**. Both are permissively licensed.
   - STT: reuse **vox / faster-whisper** on Linux/WSL. Use **whisper.cpp** on macOS, or evaluate Moonshine as a cross-platform streaming option.
3. **Optional hosted backend:** ElevenLabs Flash or Cartesia Sonic for cloning and quality; Deepgram for the cheapest TTS and STT. It is opt-in per install, using the principal's own key.
4. **Stream playback** wherever the backend supports it (Pocket TTS, every hosted API), so the assistant starts speaking within ~0.2 to 0.3 s instead of after a full WAV render.
5. **Before locking the default:** spend 30 minutes benchmarking Kokoro-ONNX and Pocket TTS on a WSL box and on a Mac. Measure time to first audio, real-time factor, peak RAM, and listening quality with the assistant's reference voice. The speed figures above are vendor claims.

## Open questions for Jeff

- Must each agent keep a distinct cloned voice, as in agent_core, or are preset voices acceptable? This is the biggest fork in the decision.
- Is a monthly hosted-voice bill acceptable for the default, or only as an opt-in?
- Where does audio play: in the terminal session, a desktop app, a phone? This decides whether streaming matters and which transport to use.
