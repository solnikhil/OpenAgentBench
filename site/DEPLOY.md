# Deploying oab.itsjustmatrix.com

The homepage compares models on the shared eight-suite snapshot. Run `python site/scripts/export_home.py` after refreshing `data/results.json` to rebuild the offline comparison. Only complete, pinned results at shared explicit effort settings qualify. The separate nine-suite reasoning study lives at `ember.html`. Both pages work from disk. The detailed archive uses ES modules and requires HTTP hosting.

## 1. Refresh the Ember study

With the complete private runs/ember99 directory present, run these commands from the repository root.

```sh
python site/scripts/export_ember.py
python site/scripts/ember_diagram.py
python -m unittest tests.test_ember_site -v
```

The first script verifies the planned attempt inventory and reads the matching recordings, safety traces and replay reports. It writes site/data/ember.js and site/data/ember.csv. The second writes site/data/ember-overview.svg from that public snapshot. The trace notes in site/data/ember-audit.md and the narrative in ember.html describe this frozen experiment. Review them before changing any input. Keep private recordings outside the deployment.

### Historical comparison

```sh
python site/scripts/export_data.py
```

The exporter uses the standard library only and never writes under `runs/`.
It reads scored `summary.json` files from the run roots listed in `ENTRIES`
inside the script and writes `site/data/results.json`, then prints a per-cohort
table to check against. List prices for the cost estimates are in
`site/scripts/pricing.json`. A `null` cached-input price keeps that model off
the "Cached Cost / Task" axis until a real price is filled in. Commit the
refreshed JSON (and `og.png` if you replaced it).

To preview locally:

```sh
cd site && python -m http.server 8000   # open http://localhost:8000
```

## 2. Create the Vercel project

1. Vercel → **Add New… → Project** → import this Git repository.
2. **Root Directory:** `site`. **Framework Preset:** Other.
   Leave the Build Command empty and the Output Directory at its default.
3. **Settings → Git → Ignored Build Step:** choose "Only build if there are
   changes in a folder" or enter

   ```sh
   git diff --quiet HEAD^ HEAD -- .
   ```

   (run from the Root Directory `site`), so commits that touch only the
   harness, tasks or runs do not redeploy the site.
4. Deploy. `vercel.json` sets the security headers (CSP, HSTS, nosniff,
   frame-deny) and caching. The page, `assets/` and `data/` are unversioned,
   so browsers revalidate them on every load (`max-age=0, must-revalidate`;
   `data/` may also be served stale from the edge for up to 5 minutes). Old
   JavaScript therefore never runs against a new `results.json`.
   `.vercelignore` keeps `scripts/` and this file out of the deployment.

CLI alternative: `cd site && vercel --prod`.

## 3. Add the custom domain

1. Project → **Settings → Domains** → add `oab.itsjustmatrix.com`.
2. At the DNS host for `itsjustmatrix.com`, add the record below.
   Vercel issues the TLS certificate automatically once the record resolves.

   | Type  | Name | Value                  |
   |-------|------|------------------------|
   | CNAME | oab  | cname.vercel-dns.com.  |

   A CNAME is right for a subdomain such as `oab`; only an apex domain needs
   Vercel's A record instead. If the DNS host proxies traffic (for example
   Cloudflare's orange cloud), set the record to DNS-only so Vercel can issue
   and renew the certificate. Remove any older A/AAAA record for `oab` first;
   a name cannot hold a CNAME and other records at once.

## Social card

The social card depicts the current reasoning study. Update it and the touch icon when changing the study or brand. The legacy results export does not update these assets.

## Refresh the nine-suite comparison

Run these commands from the repository root with the private Ember, DeepSeek,
supplementary and Vibe run directories available.

```sh
python site/scripts/compare_models.py
python site/scripts/export_sweep.py
python -m unittest tests.test_sweep_site tests.test_ember_site
```

Only the aggregate snapshot in `site/data/sweep.js` belongs in the site. The
Mistral selector defaults to High. Each level uses its own scored attempts.
The matched comparison uses the same suite, task and repeat at all three
levels. Token averages exclude attempts with missing CLI usage records.
