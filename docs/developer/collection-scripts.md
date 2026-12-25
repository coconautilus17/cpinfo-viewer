# Collection scripts: what cpinfo-viewer reads from each

Every Check Point collection script whose output the viewer meets, what it does with it, and what is still missing.
"Checked" means run on a lab machine and read back by the viewer; "made up" means only test fixtures in the script's
format exist, because no lab machine of that kind was available. Any of these can be uploaded on its own, added to
an entry with Add logs, or arrive inside another archive (a bundle, a cpdata_collector, a cpm_doctor tar): the same
file is read the same way wherever it sits.

## Summary

| Script | Recognised as | Read into | Checked on |
|---|---|---|---|
| `cpinfo` | the entry itself | sections, facts, topology, policy, CPView history, Performance, Logs history | gateway, cluster, management, MDS, log server, SmartEvent, VSX, R82 and R82.10 |
| `cpdata_collector` (`CK_*.tgz`) | `cpsdc`, `cpsdc_sp` (Maestro) | sections; host from `cpsdc_metadata.json`; sar, spikes, HCP charts, cores into Logs history | gateway (blade profile and full run), R82.10 standalone |
| `hcp -r all` (`hcp_report_*.tar.gz`) | `hcp_report` | text sections (Summary, Tests, Hardening, Software version, Timeline, Interfaces, CPView metrics); health check results in Performance; charts in Logs history | gateway, management, R82.10 standalone; also the copy inside a collector |
| `SmartEventCollectLogs` (`sme_*.tgz`) | `smecollect` | sections; Solr, query journal, SmartView SQL, RFL errors, cpsead/cpsemd stalls, indexer and exporter rates into Logs history | management with SmartEvent (with a Log Exporter target), R82.10 standalone |
| `cpm_doctor` | `cpm_doctor` (report tar), the JSON on its own | results in Performance (JSON), the HTML report rendered, sar of every day, failed tasks and core files as events, the slowest tests as bars (`cpm_doctor.elg`), transaction-lock warnings | management R82 |
| `mgmt_debug` (Go, R82.10 and later) | `mgmt_debug` | each tailed log at its own path, marked `(debug <date>)`; the debug window as facts; the tails feed Logs history like the logs they tail | R82.10 standalone, `login` feature |
| `mgmt_debug.sh` (older) | `mgmt_debug_sh` | sections, date from the file name | management R82 |
| `cgcontroller_info.sh` | `vsec_controller` | the CloudGuard tab (cpstat vsec and cloud_proxy.elg) | management R82 with vCenter and Generic Data Center objects |
| `cpinfo_collect.sh` (this project) | VSX and MDS collection tars | one entry with every VS or domain | VSX, MDS |
| Management API data, CPUSE Deployment Agent logs, Shared Objects debug | `api_data`, `da_logs`, `sho_debug` | sections; `api.csv` into Logs history | as before 0.5.1 |

## Gaps: what could not be checked here, and why

| What | Why it is missing | What it would take |
|---|---|---|
| Maestro `g_perf_v_k` "System Peaks Table" | Maestro collector only; no Maestro in the lab and no sample | One Maestro `cpdata_collector_sp` archive; then a Logs history marker per peak |
| `rad_flows.csv` (Resource Advisor cloud lookups) | Written on Maestro SGMs and gateways with busy URL Filtering / Application Control; the lab gateways make no lookups | A collector from such a gateway; the converter exists and is tested on made-up rows |
| Solr request lines (`QTime`) in `solr.log` | The lab SmartEvent server gets no queries, so Solr logs only starts and errors | A SmartEventCollectLogs from a log server people query; the per-minute converter is tested on made-up lines |
| `mgmt_debug` features other than `login` | Only `login` was run; `ha`, `permissions`, `sic` and the rest write the same layout | Nothing new expected; run one more feature to confirm |
| SmartEventCollectLogs host on R82 | R82 archives have no `default_info`, so the host comes from log votes only | Nothing to fix: hosts are found from the logs |
| ElasticXL members | No ElasticXL in the lab | One ElasticXL member cpinfo |
| Quantum Spark | No Spark appliance in the lab; its dmesg converter is tested on made-up lines | One Spark cpinfo |
| CoreXL per-instance bars, `/proc/interrupts` bars | Left out: the lab gateways have two cores, nothing to compare | A gateway with many CoreXL instances |

## Not read on purpose

`tracker.log` (binary), `routed.log` (start and stop lines only), registry dumps, `proc/slabinfo`, the add-on enter and
exit lines in `cpd.elg`, and the HCP report's static files (fonts, CSS, JavaScript).
