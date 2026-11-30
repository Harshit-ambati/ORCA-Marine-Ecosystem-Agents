# ORCA evaluation data

| File | Source and coverage |
| --- | --- |
| `sample.csv` | Synthetic demonstration records |
| `florida_keys_2023_excerpt.txt` | [NOAA Florida Keys regional station](https://coralreefwatch.noaa.gov/product/vs/data/florida_keys.txt), August 10–21, 2023 |
| `florida_keys_2023_eval_windows.txt` | Same station, June 1–5, July 5–18, and September 1–5, 2023 |
| `cheeca_rocks_windows.txt` | [NOAA Cheeca Rocks single-pixel station](https://www.coralreefwatch.noaa.gov/product/vs_single_pixel_exp/data/AtlanticOcean_Florida_FloridaKeys_CheecaRocks.txt), July 24–August 3, 2023 and July 29–August 3, 2024 |
| `cheeca_rocks_field.csv` | Two positive bleaching observations transcribed from the dated [NOAA AOML photo captions](https://www.aoml.noaa.gov/media-resources/), July 31 and August 1, 2023. The [reef survey account](https://www.aoml.noaa.gov/cheeca-rocks-reef-completely-bleached/) identifies the same reef and visit dates. |
| `southeast_florida_windows.txt` | [NOAA Southeast Florida regional station](https://coralreefwatch.noaa.gov/product/vs/data/southeast_florida.txt), July 1–5 and July 27–August 3, 2023 |

The Cheeca Rocks records match by named location and calendar date. One source measures satellite heat stress in the area around the reef, and the other documents bleaching from field visits. The CSV is a small curated fixture, not a comprehensive survey or a mortality dataset. Dates without an included field record do not establish absence of bleaching. The comparison with Southeast Florida checks that ORCA does not assign one site's observations to a different site.
