# Deploying shrk.online (GitHub Pages)

`site/` is a plain static site: no build step, no external requests. Everything under
`site/` is published as the root of https://shrk.online.

## Before the first deploy

1. Copy the installers in (the site links to them and the one-liners fetch them):
   - `packaging/install.sh`  → `site/install.sh`
   - `packaging/install.ps1` → `site/install.ps1`
2. Make sure the repo has a `LICENSE` file on `main` (the footer links to
   `https://github.com/w7llywonka/shrk/blob/main/LICENSE`).
3. Publish a GitHub release whose assets are named exactly
   `shrk-linux-x86_64.tar.gz` and `shrk-windows-x86_64.zip`. The download buttons use
   `https://github.com/w7llywonka/shrk/releases/latest/download/<name>`.

## Option A: GitHub Actions (recommended, publishes only `site/`)

1. Repo **Settings → Pages → Build and deployment → Source: GitHub Actions**.
2. Add a workflow at `.github/workflows/pages.yml` that runs on pushes to `main` touching
   `site/**`, and uses the official actions in this order:
   `actions/checkout` → `actions/configure-pages` → `actions/upload-pages-artifact`
   with `path: site` → `actions/deploy-pages`.
   It needs `permissions: { pages: write, id-token: write, contents: read }` and an
   `environment: github-pages` on the deploy job.
3. Push. The first run creates the `github-pages` environment; the URL appears in the run summary.

With Actions, the `site/CNAME` file is ignored by Pages: set the domain in Settings (below).

## Option B: deploy from a branch

Pages can only serve a branch from `/` or `/docs`, not `/site`. Either push the contents of
`site/` to a `gh-pages` branch (for example `git subtree push --prefix site origin gh-pages`)
and pick **Source: Deploy from a branch → gh-pages / (root)**, or rename `site/` to `docs/`
and pick **main / docs**.

`site/.nojekyll` is included so Pages serves the files as-is, without Jekyll.

## Custom domain

1. **Settings → Pages → Custom domain:** `shrk.online` → Save. (For branch deploys the
   `CNAME` file in the published root does the same thing; it's already in `site/`.)
2. Optional but recommended: verify the domain under your account/org
   **Settings → Pages → Verified domains** to prevent takeovers.
3. After DNS resolves and the certificate is issued (can take up to an hour or so), tick
   **Enforce HTTPS**.

### DNS records at your registrar

Apex domain `shrk.online` (use exactly these GitHub Pages addresses):

| Type | Name | Value |
|---|---|---|
| A | `@` | `185.199.108.153` |
| A | `@` | `185.199.109.153` |
| A | `@` | `185.199.110.153` |
| A | `@` | `185.199.111.153` |
| AAAA | `@` | `2606:50c0:8000::153` |
| AAAA | `@` | `2606:50c0:8001::153` |
| AAAA | `@` | `2606:50c0:8002::153` |
| AAAA | `@` | `2606:50c0:8003::153` |
| CNAME | `www` | `w7llywonka.github.io.` |

- Remove any other A/AAAA/ALIAS records on `@` (registrar parking pages etc.).
- The `www` CNAME lets GitHub redirect `www.shrk.online` → `shrk.online`.
- Don't use wildcard records (`*.shrk.online`).
- Check with `dig shrk.online +noall +answer` and `dig www.shrk.online +noall +answer`.

## Checking a deploy

- https://shrk.online/ loads, and the favicon/social image work
  (`https://shrk.online/assets/img/og.png`).
- `curl -fsSL https://shrk.online/install.sh | head` prints the installer, not HTML.
- `irm https://shrk.online/install.ps1` returns the PowerShell script.
- A missing path such as https://shrk.online/nope shows the shark 404 page.
- The release download links in the Install section return files, not 404s.

## Previewing locally

Open `site/index.html` directly in a browser (it works from `file://`), or serve it:
`python3 -m http.server -d site 8000` → http://localhost:8000.
