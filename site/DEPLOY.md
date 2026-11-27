# Deploying shrk.online (Vercel)

The site is plain static files in `site/`. There is no build step. This file is not served; `.vercelignore` excludes it.

## One-time setup

1. In Vercel, choose **Add New → Project** and import `w7llywonka/shrk` from GitHub.
2. Set these project settings:
   - **Root Directory:** `site`
   - **Framework Preset:** Other
   - **Build Command:** leave empty, or turn the override on with an empty value
   - **Output Directory:** leave the default (`.`)
3. Deploy, then go to **Settings → Domains** and add `shrk.online` (and `www.shrk.online` if you want it). The domain is already on Vercel, so no other DNS change is needed.

After that, every push to `main` redeploys the site automatically.

## What `vercel.json` does

- Serves `install.sh` and `install.ps1` as `text/plain`, so `curl … | bash` and `irm … | iex` get plain script text.
- Uses clean URLs, so `/404` works.
- Caches `/assets/*` for a day.
- Adds `nosniff` and referrer-policy headers.

`404.html` at the root is used automatically for missing pages.

## Before announcing

- The download buttons point to `github.com/w7llywonka/shrk/releases/latest/download/…`. They only work once a release built by `.github/workflows/release.yml` is published (tag `vX.Y.Z`).
- `install.sh` and `install.ps1` here are copies of `packaging/install.sh` and `packaging/install.ps1`. Copy them again after changing either one.
- `CNAME` and `.nojekyll` are leftovers for GitHub Pages and are ignored on Vercel.
