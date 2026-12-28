# Investigation: false encoder dropouts caused by clock skew

**Symptom.** Without a clock check, 62 of 137 alarms on the 160 evaluation runs are
false. All 62 say *encoder dropout*, and 58 come from
the 30 runs with a skewed clock.

**One case.** R07-023 has no injected fault but reports three dropouts on the wrist.

```bash
fleetscope plot R07-023 --joint 5 --at 11 --span 1.5 --raw-clock
```

![Measured telemetry trails the command by about 100 ms](images/skew-before.png)

The measured position is not frozen. It is the commanded curve, about 100 ms late, and
the motor current is late by the same amount. A real tracking lag would not delay the
current, because the controller sets the current. So the timestamps are wrong, not the
robot.

**Cause.** The command stream is stamped by the controller and the state stream by the
joint driver. In these runs the driver's clock is off. The dropout rule adds up how far
the command moves while the encoder repeats one value. After a pause, the command seems
to start moving about 100 ms before the encoder does, which looks like a frozen encoder.

**Fix.** `estimate_skew_s` in `fleetscope/quality.py` slides the state stream against
the command and takes the median best lag over joints and 4 s windows. The median keeps
one faulty joint from deciding the result. Skews of 6 ms or more are removed and recorded
as a data-quality issue.

![The same moment with the skew removed](images/skew-after.png)

**Result** on the evaluation runs (`fleetscope clock-skew`):

| | Precision | Recall | False alarms | in skewed runs |
|---|---|---|---|---|
| Raw clocks | 54.7% | 78.9% | 62 | 58 |
| Corrected | 93.8% | 78.9% | 5 | 1 |

The skew is one of the logging defects that `config/fleet.yaml` injects on purpose, in
about 18% of runs. `test_ignoring_clock_skew_fakes_encoder_dropouts` keeps this case
covered.
