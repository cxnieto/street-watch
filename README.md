# street-watch

Neighbors report damaged streets with a photo. street-watch checks the photo, finds out whether the problem is already reported, and keeps one list of what to fix first, with the reasons for each place on it. Built for Panama: Spanish interface and street names as people really write them.

![Report form and repair queue](docs/page.png)

It grew out of VíaAlerta, a street-report forum I built for a university course. VíaAlerta needed an admin to delete repeats and blurry photos by hand and had no order of work. This project is the part that does that job automatically. The code is new.

```
pip install -e .
street-watch            # http://127.0.0.1:8000
```

## What happens to a report

1. **Photo check.** Too blurry (variance of the Laplacian), too dark, burnt by the sun or too small: it is sent back with a message that says how to retake it, before anything is saved.
2. **Location and privacy.** GPS and time are read from the photo's EXIF. The published copy is re-encoded without EXIF, so the reporter's exact position and phone are never public.
3. **Fields.** Street, reference and category come from the free text. Rules first. With `STREET_WATCH_LLM=qwen2.5:7b` a local model through Ollama fills what the rules missed, but only with words it copied from the complaint: a street name that is not in the text is thrown away.
4. **Repeat?** Compared with every open report by photo fingerprint (64-bit difference hash), distance (under 80 m when both have GPS) and street name. "Ave. España, frente al Rey", "via espana" and "Vía España" are the same street; "Calle 50" and "Calle 53" are not. If it looks repeated, the person is asked to join the existing report or say it is a different problem.
5. **Queue.** Score = category weight + how many neighbors reported it + days open + danger words ("moto", "escuela", "profundo", "se cayó"...) + a bonus if it was marked fixed and came back. Every place in the queue shows those parts.

Closing a report needs the maintenance token (`STREET_WATCH_ADMIN_TOKEN`).

## Results

`evals/run_evals.py` runs in CI on generated data: made-up street photos, 300 reports over 26 real Panama City streets written with abbreviations, missing accents, typos and references, and 120 complaints.

| Check | Result |
|---|---:|
| Same photo sent again (resized, recompressed, light changed) recognized | 80 of 80 |
| Same photo, also cropped 3–5% | 55 of 80 |
| Second photo of the same spot from a step to the side | 0 of 80 |
| Different photos wrongly taken as the same | 3 of 3,160 pairs |
| Usable photos accepted / blurry, dark, burnt and tiny ones rejected | 40 of 40 / 160 of 160 |
| Repeated reports found by street and category (precision / recall) | 1.00 / 0.98 |
| Street found in the complaint by rules | 82 of 120 |
| … when the street was written in lowercase | 5 of 43 |
| Category right | 120 of 120 |

What these say:

- The photo fingerprint only catches the **same** photo. A new photo of the same pothole looks different to it, so repeats from different people are found by place and category, not by the picture.
- My generated photos look more alike than real ones, so the false matches here are probably an upper bound. Real photos were not used: the ones I have are not mine to publish.
- The rules read street names by their capital letters. "via españa" in lowercase is mostly missed, which is why the model step exists.
- An earlier version of the benchmark changed the shape of the image when "re-sending" it, something chat apps do not do. That cost 7 matches. I fixed the benchmark, not the threshold.

**With a real model** (`evals/llm_extract.py`, GitHub Actions on Ollama, same 120 complaints):

| | Rules | qwen2.5 1.5B | qwen2.5 7B |
|---|---:|---:|---:|
| Street found | 82 | 96 | 111 |
| … written in lowercase (43) | 5 | 27 | 37 |
| Category right | 120 | 114 | 120 |

The two model columns were measured when the rules found 75 of 120; the seven names with initials or articles they missed then (`Vía Ricardo J. Alfaro`, `Avenida de los Mártires`) are found now.

Any street the model returns that is not in the complaint is discarded, so a wrong answer falls back to the rules instead of inventing a place. Category stays with the rules: on fixed words like "hueco" or "se inunda" they are already right.

## Limits

- Danger words and weights are my choice, not a city standard. They are in `triage.py` so a city team can change them.
- No map or address lookup: that needs an online geocoder.
- One server, one SQLite file. Fine for a neighborhood or a municipality pilot.

## Development

```
pip install -e ".[dev]"
ruff check . && ruff format --check . && pytest -q
python evals/run_evals.py
```

## License

MIT
