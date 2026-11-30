# Detection benchmark

How much personal data is still readable in free text once it has been sanitized, in
the worst case: nobody mentioned is registered in Odoo.

```bash
python benchmark/build.py
docker compose -f docker-compose.ner.yml up -d --build
docker compose -f docker-compose.dev.yml up -d
docker network connect ai-privacy-ner ai-privacy-odoo-1
# Install ai_privacy_guard_ner and set its address, http://ner:8000, in the settings.
docker exec -i ai-privacy-odoo-1 /entrypoint.sh odoo shell -d aipg_demo --no-http \
  --addons-path=/mnt/extra-addons,/usr/lib/python3/dist-packages/odoo/addons \
  --log-level=error < benchmark/run.py > output.txt
python benchmark/score.py output.txt
```

A value counts as leaked if *any* significant word of it is readable.

## Results

| Corpus | Previous release (1.4.1, score 0.5) | 1.5.0 (score 0.2) |
|---|---|---|
| Unseen: 85 texts written by another AI (gpt-oss), 375 entities | 92.0 % | **98.4 %** |
| Ordinary words altered in it | 2.5 % | 2.8 % |

The unseen corpus was generated after the code was frozen, and scored once. Two of its
six misses are labelling mistakes, which are counted as misses anyway. It is not
published because it has realistic data at real domains.

The 107 texts in `texts.txt` are the ones the rules were tuned with: use them to detect
regressions, not as evidence of quality.

## Limits

* Everything is synthetic, and mostly in Spanish. Measure with your own texts.
* Some kinds have few samples (e.g. a single passport in the unseen corpus).
* No detector is perfect: block the fields where a leak is not acceptable.
