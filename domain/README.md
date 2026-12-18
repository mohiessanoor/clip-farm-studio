# domain

Frozen types. No SQL, no HTTP, no ffmpeg, no vendor SDK. The ledger stores them. The workshop builds them. The till shows them.

Map: [`../TOPOLOGY.md`](../TOPOLOGY.md). Proofs: [`../tests/domain/`](../tests/domain/README.md).

| File | Owns |
| --- | --- |
| `job.py` | Identity, `PENDING \| PROCESSING \| COMPLETED \| FAILED`, and `current_step` as a second closed set. |
| `source.py` | A path under the media root, or an http(s) URL. |
| `probe.py` | Width, height, aspect, frame rate, duration, audio. A missing required fact is not a probe. |
| `transcript.py` | Words with aligner clocks. A word that ends after the probe duration is illegal. |
| `span.py` | One packed legal window (about a minute, word boundaries). The selector scores these. |
| `signal.py` | Chat, semantic, or vision evidence. A signal is not a cut time. |
| `decision.py` | Why a span was kept: cells, score, chooser, semantic reason. |
| `clip.py` | One playable artefact: word span, clocks, passage, mp4 path. |
| `upload.py` | One attempt to post one clip to one platform. The job's `COMPLETED` does not read this. |
| `candidate.py` | A discovered stream or VOD. Not a job. |
| `shelf.py` | Which scored clips go up today, which wait one night, which are reviewed. One clip per stream. |
| `library.py` | Laptop paths under `clip farm videos/`: sources, successful, unsuccessful. Also the one `clips/unsuccessful` / `clips/successful` path guard and the `REVIEW_DAYS` sweep. |
| `cost.py` | One billed call or ear. Unknown units stay unknown. They are not stored as zero. |

`__init__.py` is empty. Import the module you mean.
