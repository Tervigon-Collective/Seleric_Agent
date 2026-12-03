# Rebuild the threshold workbook

Baselines come from ClickHouse (brand 20) through the SSH tunnel on 127.0.0.1:29000; the credentials are in `/opt/seleric/mage-ai/.env`.

```bash
cd /opt/seleric/mage-ai && set -a && . ./.env && set +a
python3 /opt/seleric/Seleric_Agent/plans/ontology/tools/baselines.py         # writes baselines.json
python3 /opt/seleric/Seleric_Agent/plans/ontology/tools/baselines_extra.py   # adds CAC, cost per order, product margin
uv run --no-project --with openpyxl python /opt/seleric/Seleric_Agent/plans/ontology/tools/build_workbook.py \
  /opt/seleric/Seleric_Agent/plans/ontology/Seleric_Threshold_Workbook.xlsx
```

Rebuilding overwrites the workbook, including any thresholds typed into it. Copy edited thresholds back into `build_workbook.py` first, or load them from the edited file. Shortcut: the window (2026-10-01..11-30) and a few single values (Nov contribution per order, profitable-spend share, active creatives) are hardcoded in the scripts; make them parameters when the workbook is refreshed on a schedule.
