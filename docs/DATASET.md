# Data

| Data | Where | Notes |
|---|---|---|
| Testbed measurements (181 runs: E6, E7, E2-RC) | [Congestion_Prediction_Dataset](https://github.com/Abhi0p2005/Congestion_Prediction_Dataset) | per-250-ms traffic counters, gNB KPM logs, live predictor outputs, controller actions; CC BY 4.0; datasheet in its README |
| TRACTOR real O-RAN telemetry | [genesys-neu/TRACTOR](https://github.com/genesys-neu/TRACTOR) | third-party; not re-hosted here; download from its authors under its own license |
| Simulation (OMNeT++/Simu5G) and processed TRACTOR tables | dataset team | inputs to `ml/` (see `ml/README.md` for the expected format) |
| Result tables | `results/tables/` in this repository | CSV/JSON behind the reports |

The testbed tables use the same KPM names and units as the simulation and TRACTOR tables of the ML side
(`cell_util`, `dl_cqi`, `ul_sinr`, `dl_mbps`, `ul_mbps`, `ul_error_pct`). The `ml/` scripts expect the dataset
team's processed format (`f_*` inputs, see `ml/README.md`); converting the E7 `canonical/` tables to it has not been
done in this repository.
