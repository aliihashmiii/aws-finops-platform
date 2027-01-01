# Cloud FinOps Control Plane

**AWS, Kubernetes and AI cost visibility, allocation, optimization, forecasting and FOCUS export, with every number traceable to a price and a formula.**

> **Live demo:** [aliihashmiii.github.io/aws-finops-platform](https://aliihashmiii.github.io/aws-finops-platform/)
> Credential-free and read-only. It runs on the same engine as the API, from generated fixtures.

![Cloud FinOps Control Plane dashboard](docs/screenshots/control-plane-dashboard.webp)

## Why I built this

Most cost dashboards show a big savings number and hope nobody asks how it was added up. I wanted the opposite: a control plane where a FinOps practitioner can click any figure and see the list price, the formula and the reason it is or is not counted. Cloud and AI spend now sit on the same invoice lines, so the hard part is not finding waste. It is not counting the same dollar twice.

## What it does

Three optimization loops, one engine:

```text
AWS:         Infrastructure → Usage → Cost → Waste → Optimization
Kubernetes:  Requests → Actual usage → Allocation → Idle cost → Rightsizing → Node removal
AI:          Tokens → Model → Cost → Unit economics → Routing, caching, context and output controls
```

Every finding carries a stable identity, platform, resource, category, estimated monthly savings, savings basis (cash or showback), confidence, risk, data source, a plain explanation and the calculation behind it. Nothing is applied automatically.

## How the numbers stay honest

| Rule | What it prevents | Where it lives |
| --- | --- | --- |
| **Spend is counted once.** An EKS cluster and Amazon Bedrock are billed on the AWS invoice, so the AWS slice excludes them and they appear once, in their own slice. Total = AWS invoice + AI invoices from other providers. | Adding Kubernetes and Bedrock on top of an AWS bill that already contains them | `FinOpsService._spend_slices` |
| **Savings are counted once.** Findings are deduplicated by `platform + resource_id + category`. Levers on the same AI application combine multiplicatively, so two 50% cuts on $100 count as $75. | A savings total bigger than the spend it came from | `finops/models/findings.py` |
| **Showback is not cash.** Lower Kubernetes requests move cost between owners. The bill drops only when nodes are removed, which a bin-packing check estimates separately. | Reporting request cuts as money saved | `savings_basis` on each finding |
| **Live mode never shows demo numbers.** A failed source returns a warning and empty data, and the browser only falls back to fixtures when no API is running. | A live dashboard quietly mixing in demo data | `FinOpsService._load_live_data`, `frontend/app.js` |

The test suite enforces each of these (see [Testing](#testing)).

## The demo dataset

The demo is deterministic and every view reconciles:

* **AWS:** a $45,234.50 November invoice whose service, region, team and environment views all add up to the invoice. Untagged spend stays visible as its own bucket. Resource costs (EC2, EBS, snapshots, public IPv4, RDS) come from public us-east-1 on-demand list prices, not typed-in values.
* **Kubernetes:** an 8-node EKS cluster priced at EC2 list price, with 39 pods placed by a simple spread scheduler. Namespace cost plus idle capacity plus control plane equals cluster cost.
* **AI:** five applications across OpenAI, Anthropic, Google and Amazon Bedrock. Cost is computed from input, cached input and output tokens at each model's list price, with the previous month kept for anomaly analysis.

## Dashboard sections

| Section | What it shows |
| --- | --- |
| Overview | KPI cards, spend trend with forecast, non-overlapping platform mix, top opportunities (cash only), AI economics, FinOps health score, forecast vs budget |
| Metrics | Grafana-style board with a 3, 6 or 12 month range: stat panels, threshold gauges, bar gauges, time series with mean, max and last |
| Cost Analytics | AWS service, team, environment and region views; waste by category; forecast scenarios; **FOCUS 1.3 export** with CSV download |
| Optimization | Deduplicated queue with platform tabs, search, showback labels and a "why this recommendation" panel with the calculation |
| Kubernetes | Allocation, idle cost, node and workload efficiency, namespace showback |
| AI Insights | Token usage, model economics, application allocation, month-over-month anomalies with drivers, cost per ticket and per document |
| Budgets & Alerts | Budget gauges, computed alerts, tag and Kubernetes policy compliance |
| Settings | Thresholds that drive every calculation, written back to `config.yaml` |

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python finops.py --demo                       # CLI report on the demo dataset
python3 -m uvicorn backend.main:app --reload  # API + dashboard
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). Interactive API docs are at `/docs`.

The CLI runs the same engine as the dashboard, so its numbers match the screen:

```bash
python finops.py --demo --waste
python finops.py --demo --forecast 12
python finops.py --demo --format json --output report.json
python finops.py --waste                      # live, read-only AWS collection
```

## Live mode

Set `application.mode: live` in `config.yaml`, or `FINOPS_MODE=live` in the environment.

**AWS** uses the standard boto3 credential chain and read-only calls only. It collects EC2, EBS, snapshots, Elastic IPs and RDS (with CloudWatch CPU over 14 days), prices them at list price, and reads the last full calendar month from Cost Explorer by service, region and the `Team` and `Environment` tags, plus 12 months of history.

* Activate `Team` and `Environment` as cost allocation tags in the Billing console, or the tag views will be empty.
* AWS bills Cost Explorer API requests at $0.01 each. One collection makes about six.
* Cost Explorer is served from `us-east-1` whatever region you analyze.

Minimum IAM policy:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": [
      "sts:GetCallerIdentity",
      "ce:GetCostAndUsage",
      "ec2:DescribeInstances", "ec2:DescribeVolumes", "ec2:DescribeSnapshots", "ec2:DescribeAddresses",
      "rds:DescribeDBInstances",
      "cloudwatch:GetMetricStatistics"
    ],
    "Resource": "*"
  }]
}
```

**Kubernetes** discovery uses kubeconfig or in-cluster credentials when the optional `kubernetes` package is installed. It reads nodes and prices them from their instance-type label. Pod-level allocation needs Prometheus and kube-state-metrics, so the result is reported as partial until those are connected.

**AI** reads normalized usage records from a file, so provider keys never reach the browser:

```bash
FINOPS_MODE=live FINOPS_AI_USAGE_FILE=/secure/path/ai-usage.json python3 -m uvicorn backend.main:app
```

Each record needs `provider`, `model`, `timestamp`, `application`, `team`, `environment`, `input_tokens`, `output_tokens`, `request_count`, `latency_ms` and `cost` (as billed). `cache_hit_rate`, `routable_share` and `business_outcome` (`{"unit": "ticket resolved", "count": 41000}`) are optional and unlock caching, routing and unit-economics findings. Billed cost is the source of truth. The model catalog is only used for what-if comparisons, scaled to your billed cost so contract discounts carry over.

### Vercel deployment

Vercel deploys the FastAPI app through the root `main:app` entrypoint in `pyproject.toml`. Import the repository, keep Python detection, and add these **private** environment variables: `FINOPS_MODE=live`, `FINOPS_AWS_REGION=us-east-1`, `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`. Use an IAM user or role limited to the policy above and rotate the keys.

In live mode the settings endpoint is read-only by default, because thresholds change every number on screen and a public URL should not let anyone change them. Set `FINOPS_SETTINGS_WRITABLE=true` only on a private deployment. Vercel's file system is read-only, so changes there last for the running instance only.

## Personal university

`/university/` is a private learning campus for one person: Ali Hashmi Personal University. It has 8 courses and 28 lessons on FinOps, FOCUS, optimization, AI FinOps, AI economics, AI strategy (mapped to the AWS AIB-C01 exam domains) and GreenOps. Every lesson opens with a narrated, picture-led explainer video (captions on by default, clickable chapters, a transcript), then key ideas, a reading, tap-to-open key terms, a practice task, a one-tap quiz with instant feedback, notes and sources. It works on a phone as well as a desktop. There are also labs (commitment break even, AI cost, shared cost allocation, ROI), a case room, a glossary and spaced review flashcards.

**What is private and what is not.** This repository is public, so the lesson text, the video files and the code can be read by anyone on GitHub. All of it is written from public sources (the FinOps Foundation Framework and FOCUS under CC BY 4.0, provider documentation and the AWS exam guide) and contains no employer or client material. On the website, nothing loads until you sign in: the page itself is an empty shell, and the lessons, videos, captions and your progress all come from `/api/university`, which refuses every request without a valid session. Your password hash, your progress, notes and quiz scores live only in a private Vercel Blob store and never touch the repository.

**Sign-in.**

- Only the address in `UNIVERSITY_EMAIL` (plus spellings in `UNIVERSITY_EMAIL_ALIASES`) can sign in. Nothing about the owner is in the code.
- There is no default password. On the first visit, ask for a code, which is emailed through Resend to `UNIVERSITY_CODE_TO` (or the sign-in email), and use it to set your own password. "Forgot your password?" uses the same flow and signs out every other device. "Sign in with a code" is always offered too: it signs in with a one-time code and leaves any password and other devices as they are.
- Codes are 6 digits, stored only as a hash, expire in 15 minutes, allow 5 tries and can be requested once a minute and 6 times an hour. Passwords are at least 12 characters and hashed with scrypt. Five wrong passwords pause sign-in for 15 minutes.
- Sessions are HttpOnly, SameSite=Lax cookies signed with HMAC-SHA256 and last 30 days. Writes from another origin are refused.

**Environment variables** (Vercel project settings):

| Variable | Purpose |
|---|---|
| `UNIVERSITY_EMAIL` | The only email that can sign in |
| `UNIVERSITY_EMAIL_ALIASES` | Optional other spellings of the same email, comma separated |
| `UNIVERSITY_CODE_TO` | Optional inbox for codes, if different from the sign-in email |
| `RESEND_API_KEY` | A send-only Resend key for the codes |
| `UNIVERSITY_EMAIL_FROM` | Optional sender. Without a verified domain, Resend only delivers from `onboarding@resend.dev` to the Resend account's own email |
| `BLOB_READ_WRITE_TOKEN` | Set by Vercel when a private Blob store is connected. Without it, data is kept in `.university-data/` (local runs only) |
| `UNIVERSITY_SESSION_SECRET` | Optional. Without it, a random secret is created once and kept in the private store |
| `UNIVERSITY_BLOB_PREFIX` | Optional folder inside the Blob store, `personal-university` by default. Give a test deployment its own prefix so its data stays apart |
| `UNIVERSITY_DEV_CODES` | Test mode only: `1` prints codes to the server log instead of emailing them. Never set it where the real email is configured |

Run it locally with `UNIVERSITY_EMAIL=you@example.com UNIVERSITY_DEV_CODES=1 python3 -m uvicorn backend.main:app` and open http://127.0.0.1:8000/university/. With `UNIVERSITY_DEV_CODES=1`, codes are printed in the server log instead of emailed.

**Videos.** `scripts/university_videos/render.py` turns each script in `scripts/university_videos/scripts/` into a narrated explainer of about three minutes. Every frame is drawn by a small HTML motion engine in `scripts/university_videos/engine/` and captured in headless Chromium, so the videos share one design system with the lesson pages: isometric illustrations drawn from the same few shapes, kinetic charts (bars, stacked layers, lines, donuts) that count up, formulas that build step by step, a knowledge check with a countdown and a recap. Each lesson opens on a real company fact and has an "Inside real companies" case file (for example Snap's and Lyft's cloud commitments from their SEC filings), built only from what the company published itself, with the source shown on screen and linked under the video. The renderer also writes captions, chapters, key takeaways, the company cases and a poster image. A script is plain text, for example:

```
== case company="Lyft" year="2019" kind="SEC filing" stat="$300,000,000" statlabel="minimum AWS spend, 2019 to 2021" source="Lyft, Inc. Form S-1, 2019" url="https://www.sec.gov/..."
- At least **$80 million** in each of the three years :: Three hundred million dollars over three years, at least eighty million each year.
```

The voice is Kokoro (Apache 2.0), an open source text to speech model that runs offline. The music bed and sound effects are synthesized by the renderer, the icons are Lucide (ISC) and the fonts are Inter, Fraunces and JetBrains Mono (SIL OFL), so no paid service is involved. Check a script with `python scripts/university_videos/render.py --check <lesson id>`, write stills with `--frames <lesson id>`, and render with `python scripts/university_videos/render.py --models <folder with the Kokoro files> <lesson id>` (it needs Playwright and a Chromium; `--chrome` points at one). `--audio-only <lesson id>` rebuilds just the sound track under an existing video. A script that starts with `// pace: slow` gets a calmer voice and longer pauses, and uses three teaching scenes: `roadmap` (the path through the lesson), `mindmap` (the whole idea on one page) and `term` (a new word, in plain words with an everyday example). Their content also appears on the lesson page as Lesson map and New words. Videos are x264 with mono AAC at 64 kbps so all 28 stay around 150 MB, inside Vercel's function size limit.

## Configuration

`config.yaml` drives the engine and the Settings page, and every key in it is used:

```yaml
analysis:
  idle_cpu_threshold: 5.0
  old_snapshot_days: 90
  schedule_hours_per_week: 60     # business-hours schedule for idle non-production instances

kubernetes:
  safety_margin: 0.20             # headroom over observed usage for request recommendations
  consolidation_headroom: 0.25    # capacity kept free after consolidation

ai_finops:
  monthly_budget: 5000
  target_cache_hit_rate: 0.35
  max_input_tokens_per_request: 8000
  anomaly_threshold: 25           # % month-over-month change flagged per application

optimization:
  savings_plan_discount: 0.27     # replace with your own Compute Savings Plans quote
  target_baseline_coverage: 0.90

forecast:
  horizon_months: 6
  savings_adoption: 0.6
  ramp_months: 3
```

Saving from the Settings page edits only the changed lines, so comments and ordering survive and runtime overrides such as `FINOPS_MODE` are never written into the file.

## API reference

All endpoints return `status`, `mode`, `billing_period`, `last_updated` and `warnings`. A partial response is never silently turned into zero.

| Endpoint | Purpose |
| --- | --- |
| `GET /api/health` | Service health, version and capabilities |
| `GET /api/mode` | Demo or live, account, region and warnings |
| `GET /api/dashboard` | Non-overlapping spend slices, savings (cash, gross and showback), platform posture, trend and top findings |
| `GET /api/costs` | AWS service, region, team and environment views |
| `GET /api/cost-history` | 12 months of AWS, Kubernetes and AI spend that reconcile to the summary |
| `GET /api/waste` | Cash findings grouped by category, plus showback |
| `GET /api/recommendations` | Deduplicated cross-platform queue (`?platform=aws` to filter) |
| `GET /api/recommendations/{id}` | One finding with its explanation and calculation |
| `GET /api/forecast` | Log-linear trend, upper band and optimized scenario |
| `GET /api/governance` | AWS tag coverage, Kubernetes request and limit policy, AI budget |
| `GET /api/focus` | Cost rows with FOCUS 1.3 column names (`?format=csv` downloads a file) |
| `GET /api/settings`, `PATCH /api/settings` | Read or update allow-listed thresholds |
| `GET /api/kubernetes/overview` | Cluster cost, allocation, idle cost, nodes, namespaces, workloads and findings |
| `GET /api/kubernetes/{clusters,nodes,namespaces,workloads,recommendations,cost-history}` | Kubernetes detail views |
| `GET /api/ai/overview` | Spend, tokens, blended cost per 1K tokens, models, applications and findings |
| `GET /api/ai/{usage,models,applications,recommendations,cost-history}` | AI detail views |
| `GET /api/ai/anomalies` | Month-over-month spikes per application, split into volume, prompt size and price drivers |
| `GET /api/ai/unit-economics` | Cost per request, per ticket, per document and per 1K requests |

## Methodology

**AWS findings.** Idle non-production EC2 is scheduled to business hours: `cost x (1 - 60/168)`. Idle production EC2 is rightsized one size down. A stopped instance only pays for its EBS storage, so that is the saving, not the instance price. gp2 volumes get a gp3 finding at $0.02 per GB-month. Every public IPv4 address is billed at $0.005 an hour since February 2024, so an unassociated Elastic IP costs $3.65 a month for nothing. Idle RDS is priced against the next smaller instance class. Commitment coverage compares Compute Savings Plans coverage with the steady baseline, and should be sized after rightsizing.

**Kubernetes allocation (OpenCost style).** Each node's list price is split into a CPU pool and a memory pool by relative weight. Pods pay `max(request, usage)` of each resource at the node's unit price. What remains is idle capacity, owned by the platform team and never spread into team showback. CPU efficiency is `usage / request`, and recommended requests add the configured safety margin. Node consolidation runs a first-fit-decreasing check per node family with rightsized pods, DaemonSet overhead and headroom. It ignores affinity, topology spread and disruption budgets, so treat it as an estimate.

**AI unit economics.** `total_tokens = input + output`. `cost_per_1k_tokens = cost / total_tokens x 1,000`. Cached input tokens are billed at the cached rate. Routing compares the routable share of traffic on the premium model with the same tokens on its listed alternative. Caching compares input cost at the current and target hit rate. Context and output controls are scenarios (25% and 20%) with low confidence. All levers on one application share an overlap group, so their total can never exceed the application's spend.

**Forecast.** A constant monthly growth rate is fitted by least squares on log spend. The upper band widens the baseline by historical volatility (`1.28 x volatility x sqrt(month)`, about the 90th percentile). The optimized line ramps in identified cash savings at the configured adoption rate.

**Anomalies.** Spend change per application is split into request volume, tokens per request and cost per token, and the largest mover is named as the primary driver.

**FOCUS.** `/api/focus` returns one row per AWS invoice line plus one per AI usage record billed by another provider, using FOCUS 1.3 names: `ServiceProviderName`, `HostProviderName` and `InvoiceIssuerName` (the deprecated `ProviderName` and `PublisherName` are not emitted), `BilledCost`, `EffectiveCost`, `ServiceCategory`, `ChargeCategory`, `ConsumedQuantity` and more. It is a FOCUS-aligned view for reporting and learning, not a conformance claim. `EffectiveCost` equals `BilledCost` because commitment amortization is not modelled yet.

## Security

Never commit AWS keys, provider secrets, kubeconfigs or telemetry with sensitive payloads. Use environment variables, IAM roles, the AWS credential chain and provider secret stores. Every collector is read-only. The settings endpoint is the only write. It is allow-listed and validated, and off by default in live mode.

## Testing

```bash
python3 -m pytest -q
```

The suite checks that spend slices add up to the AWS invoice plus direct AI invoices, that every AWS dimension view reconciles, that namespaces plus idle cost equal cluster cost, that AI cost matches token math, that stopped instances, public IPv4 and gp2 are priced correctly, that showback is never counted as cash, that overlapping AI levers combine, that Cost Explorer reads the last full month, that a partial live failure keeps live data and never shows demo data, that settings saves keep comments, that the FOCUS export reconciles, and that the CLI matches the engine. API contract tests run where FastAPI and httpx are installed. GitHub Actions runs everything on each pull request and fails if the static demo was not regenerated.

After changing the engine or the frontend, regenerate the GitHub Pages copy:

```bash
python3 scripts/generate_static_demo.py
```

It writes fixtures to `frontend/demo-api/` and `docs/demo-api/` and copies the client into `docs/`. Fixtures are byte-for-byte reproducible.

## Publishing the demo

In GitHub, open **Settings → Pages**, choose **Deploy from a branch**, then select `main` and the `/docs` folder. The static site is read-only, so settings changes need the FastAPI backend.

## Known limitations and roadmap

Done in this version: list-price resource costing, Compute Savings Plans coverage, FOCUS 1.3 export, AI anomaly decomposition, business unit economics and live partial-data handling.

Not implemented yet: commitment amortization in `EffectiveCost`, Compute Optimizer and Cost Optimization Hub integration, AWS Organizations multi-account collection, Prometheus and kube-state-metrics adapters for live pod allocation, multi-cluster support, direct OpenAI, Anthropic, Google and Bedrock usage adapters, OpenTelemetry GenAI telemetry, quality-aware routing, policy as code, carbon data and automated remediation. Model prices in `finops/ai/pricing.py` are illustrative public list prices, so edit them to match your contracts.

## Repository map

```text
backend/
  main.py                    FastAPI app and static frontend host
  routes/                    Dashboard, AWS (incl. FOCUS), Kubernetes and AI routes
  services/finops_service.py The engine: findings, allocation, forecast, governance, FOCUS
  services/config_service.py config.yaml loading and comment-preserving saves
  schemas/models.py          Typed request and response models
  routes/university.py       Personal university API: sign-in, content, progress, videos
  university/                Single-owner auth (scrypt, emailed codes, signed cookies) and storage
finops/
  demo_data.py               Deterministic, reconciling three-domain dataset
  aws/collector.py           Read-only AWS collector (paginated, priced, partial-aware)
  aws/pricing.py             AWS list-price estimates
  kubernetes/                Discovery, OpenCost-style allocation, rightsizing and bin packing
  ai/                        Usage normalization, model price catalog, anomaly decomposition
  analyzers/forecast.py      Log-linear forecast with upper band and optimized scenario
  models/findings.py         Finding identity, savings basis and overlap-aware totals
frontend/                    React 18 client with no build step, plus generated fixtures
frontend/university/         Personal university page (an empty shell until you sign in)
university/content/          Lesson content for the personal university
university/videos/           Narrated lesson videos, captions and transcripts
scripts/university_videos/   Video scripts and the renderer
docs/                        GitHub Pages copy of the client and fixtures
scripts/generate_static_demo.py
finops.py                    CLI on top of the same engine
config.yaml                  Thresholds and assumptions
tests/                       Engine, live-mode, CLI and API tests
```

## About

Built by Ali Qureshi, FinOps Certified Practitioner and author of *Cloud Money: Real Time Cloud Financial Management for Business in the FinOps Era*. Feedback and issues are welcome.

## License

MIT. See [LICENSE](LICENSE).
