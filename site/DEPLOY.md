# Deploying oab.itsjustmatrix.com

`site/` is a static site: HTML, CSS, ES-module JS and `data/results.json`.
There is no build step and no server code.

## 1. Refresh the data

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

`og.png` is a 2× (2400×1350) export of the default chart view (All 8 Suites,
cost per task, Pareto frontier on, light theme), made with the page's own
**Export PNG** button. After a data refresh, re-export that view and save it over
`site/og.png`. The export honours the active spotlight, so clear it first.
`apple-touch-icon.png` (180×180) is rendered from `favicon.svg`.
