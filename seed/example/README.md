# Example seed pack

Fictional material only, copied from the built-in demo. Use it to rehearse a study session or as a template.

- `seed.json`: pack version, then one entry per workspace with its kind (`resume` or `evidence`), name, starting criteria (name, instruction, and `low`/`medium`/`high` weight), and sources path. Add `"ai_formatting": true` to a resume workspace only if every participant should get model-formatted layouts; it is off by default. Pilots present sources in pack order; add `"order": "routed"` to a workspace to use a random first source and let participants choose the next one instead.
- `resumes/`: one `.txt`, `.md`, `.pdf`, or `.docx` file per resume, copied in file-name order. The file name becomes the display name, without its extension or a leading ordering prefix such as `01-`, and with underscores as spaces.
- `studies.csv`: an Elicit export (Title and Abstract required; Authors, Year, Venue, and DOI shown when present), copied in row order.

Keep packs with real resumes out of Git, for example under `.local/seeds/`. Change `version` whenever the content changes; the version and a content fingerprint are saved with every participant workspace and pilot.
