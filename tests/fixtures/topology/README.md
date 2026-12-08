# Topology fixtures

Cut from the lab cpinfos in `~/cpinfo-samples/lab-2026-12-07/` (lab machines only, no customer data) by
`extract.py`, through a running cpinfo-viewer that imported them:

    python tests/fixtures/topology/extract.py http://localhost:4441 tests/fixtures/topology

Files are `<cpinfo stem>__<part>.txt`: `objects` (objects trimmed to the ones with SIC or a Check Point role, and to
the attributes the map reads; first line names the source file), `registry` (only the SIC block), `masters`,
`cphaprob`, `icarecords` (only the `rec_` lines of the FWDIR listing), `cmas`, `mdssic`.

The lab: management sandbox-lab-gaia with ClusterXL lab-cluster (lab-gw + lab-gw2), lab-logserver, test objects
(secondary management, SmartEvent, second log server, Tufin OPSEC application, a plain host); `*_sicbroken` = lab-gw2's
registry MySICname changed to CN=lab-gw2-old and the management's lab-gw sic_name changed to CN=lab-gw-stale; MDS
lab-mds with Domain_A/B, MLM lab-mlm (off during capture), global SmartEvent lab-sme, gateway domA-gw in Domain_A.
