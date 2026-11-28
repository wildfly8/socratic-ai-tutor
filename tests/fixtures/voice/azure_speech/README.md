# Azure AI Speech fixtures

Response bodies of the REST API for short audio (`format=detailed`), used by the contract tests of
`src/arkacademy/voice/adapters/azure_speech.py` (`006-voice` VOX-D13).

| File | Origin |
|---|---|
| `short_audio_detailed_success.json` | Documented response shape (Microsoft Learn, "Speech to text REST API for short audio"), synthetic words |
| `short_audio_no_match.json` | Documented response shape, `RecognitionStatus` `NoMatch` |

Every fixture holds synthetic words only. Never add a response produced from a child's voice, or any real child's words
(AGENTS.md). Fixtures recorded from the live smoke test are produced from the synthesized word "brave" and are labelled
"recorded" here when added.
