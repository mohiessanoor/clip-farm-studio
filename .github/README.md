# CI

One workflow, `clip-farm.yml`. On push and pull request it starts empty Postgres 16 and empty Redis 7, installs the till's libraries, and runs `python -m pytest tests -q`.

The cook is not this job. ffmpeg, a sample show, and provider keys stay on the laptop. The map of what that suite covers is [`../../tests/README.md`](../../tests/README.md).
