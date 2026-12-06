# image-archive
Blog image archive

## Slide image migration (2026-12)

The reviewed manifest and publisher are on `automation/archive-slide-images-20261206`. The dedicated workflow verifies source byte counts and SHA256 hashes before adding missing files to the existing `2026-12` release. It does not replace or delete assets. Existing matching images in earlier releases are reused. Source downloads never receive the GitHub token.

```sh
python3 scripts/archive_slides.py manifests/slides-2026-12.json
# --publish explicitly enables writes and requires GH_TOKEN with release access.
```
