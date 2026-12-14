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

`sandbox-lab-gaia_sicevidence_20261210__*` (SIC evidence, cut by `extract_sic_evidence.py` from the lab management's
full files on 2026-12-14, lab clock 2026-12-10): `objects` keeps `LastModified` and `cp_products_installed` and adds
the interoperable device `lab-interop`, SmartLSM profile `lab-lsm-profile`, DAIP gateway `lab-daip` (trust pulled by
the gateway, object left at initialized/-87) and the secondary `lab-secondary-mgmt` after its SIC setup (code
1633641060 while communicating); `installpolicy` keeps the dated install blocks and their result lines (lab-gw's
revoked-certificate failure on 7 Dec, TCP failures, successes); `cpm` the gateway replies of 4-7 Dec (from the
7 Dec capture) and the two "connectionState was changed" lines.
