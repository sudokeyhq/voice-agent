# Deployment: the shared workflow VM (k3s + Argo CD)

The Haggle Line runs on the same VM as sudokeyhq/workflow (`workflow-vm`,
asia-south1-a), in its own namespace, and is deployed the same way.

```
voice-agent.product.sudokey.in ─► VM workflow-vm (static IP)
                                   k3s ─ Traefik (80/443) + cert-manager (Let's Encrypt, shared)
                                       ─ Argo CD ─► voice-agent namespace: one pod + SQLite volume
git push ─► GitHub Actions (tests, image) ─► ghcr.io/sudokeyhq/voice-agent/voice-agent ─► tag commit ─► Argo CD syncs
Twilio ─► https://voice-agent.product.sudokey.in/twiml and wss://…/ws
```

It must keep answering calls until **Feb 16, 2027, 5 PM PT**, the end of
hackathon judging.

## Layout

| Path | What |
|---|---|
| `../Dockerfile` | The app image (no `.env` inside; settings come from a Secret) |
| `../.github/workflows/deploy.yml` | Tests on every PR; on `main`, builds to ghcr.io and bumps the tag in `k8s/kustomization.yaml` |
| `argocd/voice-agent.yaml` | The Argo CD Application |
| `k8s/` | Deployment (one replica), Service, Ingress with HTTPS redirect, 1 GiB volume for SQLite |

cert-manager, the `letsencrypt` ClusterIssuer, Argo CD and ghcr.io pull
access already exist on the VM (set up by sudokeyhq/workflow), so nothing
here installs them.

## First-time setup

### 1. GitHub
- Merge to `main` (or run **Test, build and deploy** by hand) and wait for
  it to go green. The bot commits `deploy: image <tag>`. Until then
  `k8s/kustomization.yaml` points at a tag that does not exist, so do this
  before step 4.
- The org already allows Actions to write (sudokeyhq/workflow needs the same).
- Add `voice-agent` to the **sudokey-argocd** GitHub App's installation:
  https://github.com/organizations/sudokeyhq/settings/installations →
  sudokey-argocd → Configure → Repository access → add `voice-agent`.
  Argo CD reads repos as that App.

### 2. DNS
Point an `A` record for `voice-agent.product.sudokey.in` at the VM's static
IP (the same IP as `workflow.sudokey.in`). Do this before step 4 so Let's
Encrypt can verify it on the first attempt.

```bash
dig +short voice-agent.product.sudokey.in workflow.sudokey.in
```

### 3. Settings (the Secret)
The app reads every setting from a Secret made from your `.env`. Copy `.env`
to the VM, create the Secret, then delete the copy:

```bash
gcloud compute scp .env workflow-vm:~/voice-agent.env --zone asia-south1-a --tunnel-through-iap
```

```bash
gcloud compute ssh workflow-vm --zone asia-south1-a --tunnel-through-iap
```

On the VM:

```bash
kubectl create namespace voice-agent --dry-run=client -o yaml | kubectl apply -f -
kubectl -n voice-agent create secret generic voice-agent-env --from-env-file="$HOME/voice-agent.env" --dry-run=client -o yaml | kubectl apply -f -
rm ~/voice-agent.env
```

The Deployment overrides three settings whatever `.env` says:
`PUBLIC_HOST=voice-agent.product.sudokey.in`, `DB_PATH=/data/haggle.db` and
`VALIDATE_TWILIO_SIGNATURE=true`. The server will not start without a
`SECRET_KEY` of 16+ characters.

### 4. Register with Argo CD
Either add `argocd/voice-agent.yaml` to sudokeyhq/workflow's
`deploy/argocd/apps/` (the root app then manages it, like everything else),
or apply it once on the VM:

```bash
kubectl apply -f https://raw.githubusercontent.com/sudokeyhq/voice-agent/main/deploy/argocd/voice-agent.yaml
```

(If the repo is still private, copy the file to the VM and apply it from there.)

### 5. Check

```bash
kubectl get application voice-agent -n argocd        # Synced / Healthy
kubectl -n voice-agent get pods,certificate          # certificate READY=True
curl -s https://voice-agent.product.sudokey.in/health
```

### 6. Point Twilio at it
On your machine, with your `.env`:

```bash
python -m scripts.twilio_setup voice-agent.product.sudokey.in
```

This repoints the phone number and the browser-calling TwiML App, so ngrok is
no longer used. Then make one phone call and one browser call.

## Day to day
- Push to `main` → tests → image → tag committed → Argo CD rolls out.
- Change a setting: re-create the Secret (step 3), then
  `kubectl -n voice-agent rollout restart deploy/voice-agent`.
- Logs: `kubectl -n voice-agent logs deploy/voice-agent --tail=100` (each
  turn logs its timing and the caller's words).

## Things to check on the first real call
- **Calls longer than a minute.** Some Traefik versions close connections
  after 60 seconds. If calls drop at about the one-minute mark, Traefik's
  `readTimeout` needs raising. That is a cluster-wide setting that also
  affects the workflow app, so change it deliberately.
- **Delay before replies.** The VM is in Mumbai, while Twilio and Anthropic
  answer from the US by default, so every turn crosses the ocean several
  times. Compare the "first word" times in the log with your laptop runs.
- **Caller memory.** To keep the history from your laptop, copy `haggle.db`
  into the pod; it only matches callers if `SECRET_KEY` is the same.

  ```bash
  kubectl -n voice-agent cp haggle.db "$(kubectl -n voice-agent get pod -l app=voice-agent -o name | cut -d/ -f2)":/data/haggle.db
  ```

  Then `kubectl -n voice-agent rollout restart deploy/voice-agent`.

## Call traces (Phoenix)
Phoenix (`k8s/phoenix.yaml`) runs in the same namespace and stores every
call's trace on its own 2 GiB volume, keeping 30 days. It has no public
address. The app sends to it through `PHOENIX_COLLECTOR_ENDPOINT`, set in the
Deployment.

**Before the first deploy, check the VM has room.** Phoenix uses about
500 MiB; it asks for 384 MiB and is stopped if it passes 768 MiB.

```bash
kubectl top node
```

```bash
free -h
```

If less than about 1 GiB is free, resize the VM first or remove `phoenix.yaml`
from `k8s/kustomization.yaml` (the app runs the same without it).

**Look at calls and KPIs.** From your machine, with access to the cluster:

```bash
kubectl -n voice-agent port-forward svc/phoenix 6006:6006
```

Then open http://localhost:6006 (project `haggle-line`: each call is a session)
and, in another terminal, in this repo:

```bash
python -m scripts.kpis --days 7
```

Without kubectl on your machine, run the port-forward on the VM and tunnel it:

```bash
gcloud compute ssh workflow-vm --zone asia-south1-a --tunnel-through-iap -- -L 6006:localhost:6006
```

## Backups
The SQLite file and Phoenix's traces live on the VM's disk, which the workflow setup snapshots
daily (kept 7 days). Nothing else is backed up; the data is caller history
and scorecards, nothing that cannot be lost.

## Troubleshooting
- **Certificate stuck** after a DNS change:
  `kubectl -n voice-agent delete certificate voice-agent-tls`.
- **ImagePullBackOff**: the VM's ghcr.io token can't read this package. Check
  the package's access in GitHub (Packages → voice-agent → Package settings),
  or the token in `/etc/rancher/k3s/registries.yaml`.
- **CrashLoopBackOff** with "SECRET_KEY" in the logs: set a long `SECRET_KEY`
  in the Secret (step 3).

## Running costs during judging
The Twilio promo code expires Jan 25, before judging (Feb 4–16). Judges'
calls bill your own Twilio, ElevenLabs and Anthropic accounts. Calls are
capped by `MAX_CALL_SECONDS` and `MAX_TURNS`, browser calls by
`WEB_CALLS_PER_HOUR`. Set a spending alert on each account.
