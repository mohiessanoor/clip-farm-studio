# Clip Farm Studio

I realise this is not a unique idea but I'm not trying to reinvent the wheel. This was an ai integration exercise. Also, it's better when you're in full control. I saw something about clipping and so I built a system that I don't have to pay for and don't have to babysit and one that lasts. It's called Clip Farm Studio. All the hard coded variables in the program are there because my laptop has limitations. Just like the upload sites also have limitations. Like I said, I don't want to babysit little kids that keep falling down.


Clip Farm Studio is a media operations system that turns long-form streams and videos into short-form clips.

The system discovers or accepts sources, builds transcripts, extracts semantic and chat signals, selects highlight candidates, cuts clips, prepares upload metadata, and manages later publishing.

The studio is designed around one principle:

**Evidence produces decisions. Decisions produce artefacts. Artefacts enable actions.**

The selector is the only component that decides which moments become clips. AI providers produce evidence, never clip decisions.

## What the Studio Does

A source enters the studio as either:

- An HTTP/HTTPS URL
- A local file under the configured media root

The studio is autonomous and sequential. After admission, discovery and the cook worker run without the operator watching, and the worker cooks one job at a time. A link pasted into the search bar waits on Confirm. A confirmed paste overrides that order and puts the new job at the front of the waiting queue.

The workshop then:

- Acquires media
- Probes the source
- Generates a transcript
- Creates semantic and chat signals
- Scores legal highlight windows
- Selects up to five clips
- Labels selected moments with vision metadata
- Cuts the clips
- Applies framing review

A completed job produces playable clip files. Listing, sync, and upload cadence are later doors on those files — not part of the cook.

The studio is not attempting to outperform expert human clippers.

The goal is:

**Good-enough clipping at AI scale.**

## Architecture Philosophy

Clip Farm Studio deliberately separates:

| Stage     | Responsibility                       |
| --------- | ------------------------------------ |
| Discovery | Finds candidates                     |
| Admission | Decides which candidates become jobs |
| Providers | Produce evidence                     |
| Selector  | Produces decisions                   |
| Workshop  | Produces artefacts                   |
| Upload    | Performs platform delivery           |

A provider may not perform the responsibility of a later stage.

Examples:

- Discovery → Candidate
- Semantic Provider → Signal
- Selector → Decision
- Clip → Artefact
- Upload Provider → Upload

This keeps workflows auditable, deterministic, and testable.

## Repository Navigation

Read documents in this order:

```text
README.md
    ↓
TOPOLOGY.md
    ↓
SPEC.md
    ↓
Package README.md files
```

For staged build history and rationale, see [`JOURNEY.md`](JOURNEY.md). For a short agent entry, see [`AGENTS.md`](AGENTS.md).

### Important Documents

| File                                               | Purpose                                                |
| -------------------------------------------------- | ------------------------------------------------------ |
| [`README.md`](README.md)                           | Project overview                                       |
| [`docs/ui/`](docs/ui/)                             | Operator-window screenshots                            |
| [`compose.review.yaml`](compose.review.yaml)       | Reviewer demo: till, book, seeded jobs                 |
| [`TOPOLOGY.md`](TOPOLOGY.md)                       | Package map and ownership guide                        |
| [`SPEC.md`](SPEC.md)                               | Authoritative product specification                    |
| [`JOURNEY.md`](JOURNEY.md)                         | Historical build order and stage rationale             |
| [`AGENTS.md`](AGENTS.md)                           | Short entry for a later agent                          |
| [`tests/traceability.yml`](tests/traceability.yml) | Functional requirements, invariants, impossible states |

### When Documents Disagree

- `SPEC.md` defines the finished product.
- `JOURNEY.md` defines the build order and stage rationale.
- The specification wins for product behaviour.
- The journey wins for build order.

## System Overview

```text
Acquire
  ↓
Probe
  ↓
Transcript
  ↓
Signals
  ├─ Semantic
  └─ Chat
  ↓
Selector
  ↓
Decision
  ↓
Clip
  ↓
Vision labels (post-select)
  ↓
Framing
  ↓
Listing
  ↓
Sync
  ↓
Upload
```

Evidence always flows forward.

Semantic and chat feed the selector. Vision labels kept windows after select; it does not choose or re-rank clips. Later stages never rewrite earlier evidence.

## Operator Experience

The studio uses a single search bar as the primary operator interface. That page lives on the till (HTMX). The native desktop frame (`python -m ui` / pywebview) is a **soft require**: install it with `pip install -r requirements-desktop.txt`, or open `http://127.0.0.1:<port>` in a browser. Cook, sync, cadence, and operator MCP do not need the frame.

OpenClaw resolves requests into one of four intent types:

- LINK
- FILE
- WATCH
- QUERY

### LINK

Admit a source URL.

```text
URL → Preview → Confirm → Admit
```

A pasted YouTube URL waits on Confirm. Admission then returns the new job id. That confirmed link goes to the front of the waiting queue, ahead of jobs discovery already filed. The cook still finishes the job it is already running, then takes the pasted source next.

![LINK confirm for a pasted YouTube URL](docs/ui/link-confirm.png)

![LINK admission returns the job id](docs/ui/link-admitted.png)

### FILE

Sync a file.

```text
Path → Capability Grant → Confirm → Sync
```

### WATCH

Attach live job monitoring through SSE.

```text
Watch → Job View → Live Updates
```

![WATCH view for a pending job](docs/ui/watch-pending.png)

### QUERY

Read-only inspection.

```text
Question → Operator MCP → Ledger Reads → Answer
```

QUERY never modifies studio state. These shots show inspect answers for completed jobs and failed jobs.

![QUERY list of completed jobs](docs/ui/query-completed-jobs.png)

![QUERY list of failed jobs](docs/ui/query-failed-jobs.png)

## Reviewer demo

A clone can open the till without vendor keys, YOLO weights, or a sample show:

```bash
docker compose -f compose.review.yaml up --build
```

Then open `http://127.0.0.1:8003`.

The book is seeded with `review-pending`, `review-completed`, and `review-failed`. Try `watch review-pending`, `show completed jobs`, and `show failed jobs`. There is no cook worker in this stack. A confirmed link stays `PENDING`. Local Qwen is not required; QUERY falls back to inspect HTML.

This is not the laptop cook (`compose.yaml`) and not the RackNerd layout.

## Operator MCP

Operator MCP provides read-only access to information already present in the ledger.

Examples:

- Why was this clip selected?
- Why was this candidate rejected?
- Show failed uploads.
- Show current shelf contents.
- Show upload history.
- Show cost ledger summaries.

MCP is intentionally limited to observation.

It cannot:

- Publish
- Upload
- Admit
- Confirm
- Sync
- Delete
- Execute actions

The studio remains operator-driven.

## Deployment Model

The studio runs across two machines. One operator runs an instance with one `STUDIO_CHANNEL`. You must deploy instances of the same program; they share host Postgres and Redis on RackNerd, each with its own database and Redis DB index. It's not meant for multi tenant, multi channel approaches.

### GPU Machine

Heavy media work.

- Cook Worker
- FFmpeg
- Whisper
- YOLO
- Qwen
- Framing
- Discovery, listing, and sync
- Desktop frame (optional: pywebview via `requirements-desktop.txt`)

### RackNerd VPS

Operations and publishing.

- FastAPI
- Upload Worker
- Postgres
- Redis
- Upload Cadence

Heavy clipping never runs on the VPS.

## Testing

The project is specification-driven.

Key governance elements include:

- Functional Requirements (FR)
- Invariants (INV)
- Impossible States (IMP)
- Traceability checks
- Replay corpus
- Behaviour tests
- Eval harness
- Cost ledger

Run the automated test suite:

```bash
python -m pytest tests -q
```

## Non-Goals

Clip Farm Studio intentionally does not attempt to be:

- A general-purpose agent
- A browser automation platform
- A social media growth service
- An account-rotation system
- A stealth uploader
- A cloud-native microservice farm
- A multi-tenant SaaS

The system is designed for:

- One operator
- One channel per instance
- One deployment layout (laptop cook + RackNerd publish)

## Development Notes

A secondary goal of Clip Farm Studio was to explore the practical limits of AI-assisted development on a non-trivial software system.

A recurring observation throughout the project was that code quality depended less on the model being used and more on the environment surrounding it. A detailed specification, staged build order, explicit architectural boundaries, and a test-driven workflow consistently produced more predictable results than relying on model capability alone.

Development was performed using specialised agents with narrowly defined responsibilities rather than a single general-purpose assistant. During the later stages of the project, these lessons were formalised into a separate specification-first development workflow. Several of its ideas were incorporated into Clip Farm Studio, including functional requirement (FR) traceability, invariant (INV) tracking, impossible-state (IMP) modelling, replay validation, and executable architectural boundaries.

The most useful lesson from the project was that architectural constraints, behavioural tests, and clear ownership boundaries were more effective at controlling implementation drift than continually changing or upgrading models.

## Status

The authoritative product definition lives in [`SPEC.md`](SPEC.md).

This repository contains both the finished design and the implementation journey used to reach it ([`JOURNEY.md`](JOURNEY.md)).
When evaluating the project, treat the specification as the source of truth and the codebase as an implementation of that specification.
