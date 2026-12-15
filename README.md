# masterNote

A small self-hosted app for tracking your master's credits and grade. It supports several users, and each user only sees their own courses.

- **Final grade** is the credit-weighted average of your graded courses. By default it is cut after the first decimal, following the German rule (2.58 becomes 2.5, it is not rounded). You can turn this off in Settings.
- **Credits-only courses** (for example exchange courses that are *pauschal anerkannt*) count toward your credits but not your grade. To add one, untick **Graded**.
- **Planned courses** can have an expected grade, which feeds a what-if projection.
- **Target grade**: pick a target and the app shows the average you need in your remaining graded credits (for example, your thesis).
- **Areas** (modules, minor, thesis …) can each have a required credit total, and each area shows its own average.
- **Export and import as JSON**, per user.

It only uses the Python standard library and stores everything in one SQLite file. There are no dependencies to install.

## Install on TrueNAS (Install via YAML)

1. Every push to `main` builds the image `ghcr.io/indrial1/masternote:latest` through GitHub Actions. Because the repo is private, the package is private too. Choose one of these:
   - On GitHub, go to **Packages → masternote → Package settings → Change visibility → Public**. The image becomes public but your code stays private. This is the easiest option.
   - Or log the NAS in to ghcr.io with a personal access token that has `read:packages`.
2. On the NAS, create a dataset or folder for the data, for example `/mnt/tank/apps/masternote`.
3. Go to **Apps → Discover Apps → ⋮ → Install via YAML** and paste `docker-compose.yml`. Adjust the pool path, port and `INVITE_CODE`.
4. Open `http://<nas-ip>:8095` and create your account.

### Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `ALLOW_REGISTRATION` | `true` | Set to `false` once everyone has an account |
| `INVITE_CODE` | *(empty)* | If set, new accounts need this code |
| `PORT` | `8080` | Port inside the container |
| `DATA_DIR` | `/data` | Where `masternote.db` lives. Back up this folder |
| `SECURE_COOKIE` | `false` | Set to `true` if you only access it over HTTPS (e.g. a reverse proxy) |

## Load an example

`examples/vincent.json` holds the LUH M.Sc. Policy & Theory plan. To load it, open the menu (☰), choose **Import data**, and pick the file.

## Run locally

```bash
DATA_DIR=./data PORT=8080 python3 server.py
python3 tests/test_api.py   # smoke test
```
