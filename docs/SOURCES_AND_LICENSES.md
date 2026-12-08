# Data Sources, Licenses and Attribution

Checked against publicly available pages on **2026-12-08**. This note distinguishes a provider-published licence from a third-party catalogue entry. The data are publicly accessible, but accessibility does **not** mean unlimited redistribution.

| City | Operator and discovery URL used by this project | License information and evidence | Practical use / attribution | Verification status |
|---|---|---|---|---|
| New York | Citi Bike (Lyft): https://gbfs.citibikenyc.com/gbfs/2.3/gbfs.json | Official **Citi Bike Data Sharing Policy**, a limited, non-exclusive, royalty-free data licence: https://citibikenyc.com/data-sharing-policy | Cite the operator and link to the policy/feed in non-commercial analyses. The policy prohibits hosting or distributing the data as a stand-alone dataset and making false endorsement claims; do not publicly publish the raw-data archive without a fresh terms review. | **Verified** against operator policy. |
| Paris | Vélib' Métropole: https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/gbfs.json | Operator's GBFS page identifies **Licence Ouverte / Open License**: https://www.velib-metropole.fr/donnees-open-data-gbfs-du-service-velib-metropole | Cite Vélib' Métropole, the source link and the licence; when redistributing, follow the complete legal licence text, not just the operator's summary. | **Verified** licence label on provider page. |
| Barcelona | Bicing: https://barcelona.publicbikesystem.net/customer/gbfs/v3.0/gbfs.json | MobilityDatabase (third-party feed catalogue) **lists CC BY 4.0**: https://mobilitydatabase.org/feeds/gbfs/gbfs-bike_barcelona . Bicing operator page: https://www.bicing.barcelona/ | Give source attribution and a link to the feed. **Do not claim that the operator has itself confirmed CC BY 4.0 for this exact GBFS feed** without checking its official licence statement. | **Pending operator confirmation for the exact GBFS feed**. |

## Suggested attribution paragraph for the university report

Station data are from **Citi Bike (Lyft), Vélib' Métropole, and Bicing**, collected via their respective GBFS feeds. Source discovery URLs are documented above. Citi Bike data are used in line with its official Data Sharing Policy. Vélib' Métropole identifies the Licence Ouverte / Open License for its GBFS data. The MobilityDatabase catalogue labels Bicing's GBFS feed CC BY 4.0; the operator-specific terms for that exact feed require independent confirmation before public redistribution.

## Important boundaries

- The project ZIP contains a snapshot/archive for reproducible academic analysis. Do not publish the raw Citi Bike files as a stand-alone public dataset; verify applicable permissions for any distribution beyond assessed course submission.
- This is a record of sources and a concise summary, **not legal clearance**. The authoritative operator terms control.
- Paris GBFS feed does not report its version in `gbfs.json`. Historical CSV value `1.0` is retained as `manual_unverified`; the newer collector records null instead of guessing.
- The collector reads `gbfs.json` and the feed URLs; it does not scrape human-facing web pages. It supports rate limiting and `Retry-After` where supplied.
- Rotating vehicle identifiers are not exported as persistent identifiers; the output includes aggregate counts by vehicle type.
