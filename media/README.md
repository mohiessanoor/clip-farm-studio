# media

Local sample inputs for a cook you run by hand. The operator library is not this folder. Sources and scored clips live under `clip farm videos/` (`CLIP_FARM_VIDEOS_DIR`), outside the repo.

`compose.yaml` mounts this directory at `/media` in the laptop till and worker. A path job must resolve under the media root.

Cook output does not land here. Trays go to `out/render_{stream}_{jobId}/`.
