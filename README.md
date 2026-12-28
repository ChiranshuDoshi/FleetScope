# FleetScope

Finds out what failed on a fleet of robot arms, when, and on which joint.

Ten simulated 7-joint arms run a pretrained reinforcement-learning policy in MuJoCo and
log 500 Hz joint telemetry. C++ injectors break some of them. The pipeline checks the
data, labels each failure, loads everything into Snowflake, opens Jira tickets and shows
fleet health.

![A controller instability: the current saturates, the joint shakes and the motor heats up](docs/images/instability.png)

## Results

Measured on 160 evaluation runs with 95 injected faults ([docs/results.json](docs/results.json)):

| | Precision | Recall |
|---|---|---|
| **All** | **93.8%** | **78.9%** |
| Motor overheat | 100% | 100% |
| Encoder dropout | 85.3% | 93.5% |
| Controller instability | 100% | 47.1% |

- An alarm counts as correct if it has the right failure mode and overlaps the fault in
  time. The joint was also right for every correct alarm.
- Thresholds are fitted on 80 separate calibration runs. The final fleet was generated
  with a new seed after the last change to the detector, and scored once.
- Instability recall is low because fault severity is drawn evenly from 0.1 to 1.0 and
  the servo mostly stays stable in the lower half, which leaves almost nothing to detect.
  Those faults still count: 15 of the 18 misses have a severity below 0.5.

## What is real and what is emulated

| Part | Here | On live services |
|---|---|---|
| Robots | MuJoCo, Gymnasium's Pusher-v5 arm | – |
| Policy | Pretrained SAC, 20 Hz, torque commands | – |
| Airflow | Real, `airflow dags test` on one machine | Cloud Composer, `infra/main.tf` |
| Storage | Local Parquet | `gs://` bucket |
| Snowflake | Same connector and SQL, run by [fakesnow](https://github.com/tekumara/fakesnow) | Set `SNOWFLAKE_ACCOUNT` |
| Jira | Local webhook receiver | Set `JIRA_WEBHOOK_URL`, see [the rule](docs/jira-automation.md) |
| Looker | LookML, plus a static page from the same views | Point a Looker project at `lookml/` |

The right-hand column has not been run against live accounts. The Terraform passes
`terraform validate`, and tests check the LookML fields against the warehouse views.

## Run it

Needs [uv](https://docs.astral.sh/uv/), a C++ compiler, and Bazelisk or Node (for `npx`).

```bash
make setup     # Python environment
make demo      # build injectors, fetch the policy, run every stage (about a minute)
make test      # GoogleTest under Bazel, then pytest
make airflow   # the same pipeline as an Airflow DAG
```

`make demo` writes `data/dashboard.html`. Then look around:

```bash
fleetscope failures --mode encoder_dropout
fleetscope plot R01-008
fleetscope sql "SELECT * FROM V_FLEET_HEALTH ORDER BY robot_id"
fleetscope tickets
```

## How it works

```
simulate ──> check and align ──> calibrate ──> diagnose ──> Snowflake ──> Jira
 (C++ faults)  (per robot)                                      └──> Looker
```

**Simulation** (`fleetscope/simulate.py`). The policy drives a clean copy of the arm,
and that motion is the command. A second copy, with its own friction, payload and motor
spread, tracks it with a 500 Hz servo. The injectors (`cpp/`) sit inside that servo loop,
so a frozen encoder really makes the arm jerk. Heat capacity is reduced so that
overheating takes seconds, not tens of minutes.

**Data quality** (`fleetscope/quality.py`). Finds gaps, clock skew and unit mix-ups, and
repairs the ones that can be repaired. Skipping the skew check cuts precision to 54.7%:
[how that was tracked down](docs/clock-skew.md).

**Diagnosis** (`fleetscope/diagnose.py`). Each failure mode has one signature, computed
over 250 ms windows:

| Mode | Signature |
|---|---|
| Motor overheat | Temperature above what the measured current explains |
| Encoder dropout | Distance commanded while the encoder repeats one value |
| Controller instability | 8–60 Hz motor current |

A rule compares it with a fixed threshold. The anomaly detector compares it with that
joint's own healthy history. Either one can raise a failure.

**Warehouse** (`sql/`, `fleetscope/warehouse.py`). Loads replace a robot's rows in one
transaction, so a rerun never duplicates data.

Fault rates, severities and nuisances such as payloads and bumps are in
[`config/fleet.yaml`](config/fleet.yaml). Third-party material is listed in
[THIRD_PARTY.md](THIRD_PARTY.md).
