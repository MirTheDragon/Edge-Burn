# Edge Burn — streaming failure simulation

Test plate: 2000 mm of burn in 55 toolpaths (cuts, a double cut and a fill engrave), 164 G-code lines, 70 s job. Each fault hits mid-job.

*naive* = plain character-counting streaming like LaserGRBL (errors ignored, no watchdog, no resume). *edge* = Edge Burn failsafes with automatic recovery.

Coverage = share of the intended burn that got burned. Stray = burn where nothing should be (ruins the part). Reburn = extra burn on top of correct lines (harmless on cuts).

| Scenario | naive | edge | edge coverage | edge stray | edge reburn |
|---|---|---|---|---|---|
| USB, no faults | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| WiFi, normal jitter | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| USB cable drop 3 s mid-cut (controller keeps power, no auto-reset) | INCOMPLETE (53.8%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| USB drop 3 s, Arduino auto-resets on reconnect, has homing | INCOMPLETE (53.8%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 69 mm |
| USB drop 3 s, Arduino auto-resets, NO homing switches | INCOMPLETE (53.8%, stray 0.0 mm) | **INCOMPLETE** | 57.19% | 0.0 mm | 0 mm |
| WiFi drops 4 s mid-cut | INCOMPLETE (90.7%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| WiFi stall 1.5 s (TCP survives) | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| WiFi stall 9 s (beyond watchdog) | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| Controller brown-out reset mid-cut (PSU/EMI), has homing | INCOMPLETE (62.6%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 2 mm |
| Corrupted byte → controller rejects line (error:20) | RUINED (stray burns) (100.0%, stray 34.4 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| Same, with Safe mode (one line in flight) | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| Corrupted digit, still valid G-code, lands on the bed | RUINED (stray burns) (100.0%, stray 110.2 mm) | **RUINED (stray burns)** | 87.27% | 211.3 mm | 12 mm |
| Corrupted digit lands off the bed, soft limits OFF | RUINED (stray burns) (100.0%, stray 1805.3 mm) | **RUINED (stray burns)** | 86.14% | 1639.1 mm | 2 mm |
| Corrupted digit lands off the bed, soft limits ON ($20=1) | INCOMPLETE (86.2%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| One 'ok' lost on the way back | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| One 'ok' duplicated (sender over-fills RX buffer) | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| Laptop sleeps / app crashes mid-job, restart 10 s later, has homing | INCOMPLETE (58.2%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 155 mm |

## Event logs (edge)

### USB, no faults
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  71.03 [job_done] {'label': 'job'}
```
### WiFi, normal jitter
Outcome: COMPLETE — finished
```
   0.63 [reconnected] {'pos_trusted': True}
  71.08 [job_done] {'label': 'job'}
```
### USB cable drop 3 s mid-cut (controller keeps power, no auto-reset)
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  32.35 FAULT [link_lost] port vanished — resume point: path 52 (leg_outline), 76% of job
  32.35 [fault] {'kind': 'link_lost', 'detail': 'port vanished', 'resume_line': 119, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.7628205128205128, 't': 32.35199999999357, 'max_sent': 121, 'last_pos': (224.735, 64.566), 'pos_lost': False, 'acked': 122, 'flushed_early': False}
  32.35 [link_down] {'reason': 'port vanished'}
  35.97 [reconnected] {'pos_trusted': True}
  37.00 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'link_lost', 'line': 122}
  73.01 [job_done] {'label': 'resume@52'}
```
### USB drop 3 s, Arduino auto-resets on reconnect, has homing
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  32.35 FAULT [link_lost] port vanished — resume point: path 52 (leg_outline), 76% of job
  32.35 [fault] {'kind': 'link_lost', 'detail': 'port vanished', 'resume_line': 119, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.7628205128205128, 't': 32.35199999999357, 'max_sent': 121, 'last_pos': (224.735, 64.566), 'pos_lost': False, 'acked': 122, 'flushed_early': False}
  32.35 [link_down] {'reason': 'port vanished'}
  37.17 [reconnected] {'pos_trusted': False}
  37.20 homing to recover position
  40.40 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'link_lost', 'line': 120}
  82.03 [job_done] {'label': 'resume@52'}
```
### USB drop 3 s, Arduino auto-resets, NO homing switches
Outcome: INCOMPLETE — stopped safely: position lost and no homing — operator must decide
```
   0.61 [reconnected] {'pos_trusted': True}
  32.35 FAULT [link_lost] port vanished — resume point: path 52 (leg_outline), 76% of job
  32.35 [fault] {'kind': 'link_lost', 'detail': 'port vanished', 'resume_line': 119, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.7628205128205128, 't': 32.35199999999357, 'max_sent': 121, 'last_pos': (224.735, 64.566), 'pos_lost': False, 'acked': 122, 'flushed_early': False}
  32.35 [link_down] {'reason': 'port vanished'}
  37.17 [reconnected] {'pos_trusted': False}
```
### WiFi drops 4 s mid-cut
Outcome: COMPLETE — finished
```
   0.63 [reconnected] {'pos_trusted': True}
  40.91 no data from controller for 5.0s — link considered dead
  40.91 [link_dead] {}
  40.91 FAULT [link_lost] watchdog — resume point: path 52 (leg_outline), 78% of job
  40.91 [fault] {'kind': 'link_lost', 'detail': 'watchdog', 'resume_line': 122, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.782051282051282, 't': 40.91000000000403, 'max_sent': 124, 'last_pos': (275.734, 77.367), 'pos_lost': False, 'acked': 125, 'flushed_early': False}
  40.91 [link_down] {'reason': 'watchdog'}
  42.17 [reconnected] {'pos_trusted': True}
  43.20 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'link_lost', 'line': 125}
  73.11 [job_done] {'label': 'resume@52'}
```
### WiFi stall 1.5 s (TCP survives)
Outcome: COMPLETE — finished
```
   0.63 [reconnected] {'pos_trusted': True}
  71.02 [job_done] {'label': 'job'}
```
### WiFi stall 9 s (beyond watchdog)
Outcome: COMPLETE — finished
```
   0.63 [reconnected] {'pos_trusted': True}
  33.74 no data from controller for 5.0s — link considered dead
  33.74 [link_dead] {}
  33.74 FAULT [link_lost] watchdog — resume point: path 51 (slot_b), 74% of job
  33.74 [fault] {'kind': 'link_lost', 'detail': 'watchdog', 'resume_line': 115, 'resume_path': 51, 'shape': 'slot_b', 'done': 0.7371794871794872, 't': 33.74199999999527, 'max_sent': 119, 'last_pos': (149.444, 35.471000000000004), 'pos_lost': False, 'acked': 120, 'flushed_early': False}
  33.74 [link_down] {'reason': 'watchdog'}
  38.57 [reconnected] {'pos_trusted': True}
  39.65 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'link_lost', 'line': 120}
  79.48 [job_done] {'label': 'resume@52'}
```
### Controller brown-out reset mid-cut (PSU/EMI), has homing
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  40.95 FAULT [controller_reset] controller reset itself during the job — resume point: path 52 (leg_outline), 78% of job
  40.95 [fault] {'kind': 'controller_reset', 'detail': 'controller reset itself during the job', 'resume_line': 122, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.782051282051282, 't': 40.954000000004086, 'max_sent': 124, 'last_pos': (198.858, 38.929), 'pos_lost': True, 'acked': 125, 'flushed_early': False}
  40.95 [controller_reset] {}
  41.30 homing to recover position
  44.50 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'controller_reset', 'line': 123}
  78.79 [job_done] {'label': 'resume@52'}
```
### Corrupted byte → controller rejects line (error:20)
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  39.50 error:20 Unsupported command ← 'G1 X5 Y0'
  39.50 FAULT [gcode_error] error:20 Unsupported command ← 'G1 X5 Y0' — resume point: path 52 (leg_outline), 79% of job
  39.50 [fault] {'kind': 'gcode_error', 'detail': "error:20 Unsupported command ← 'G1 X5 Y0'", 'resume_line': 123, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.7884615384615384, 't': 39.496000000002304, 'max_sent': 125, 'last_pos': (194.659, 36.403999999999996), 'pos_lost': False, 'acked': 125, 'flushed_early': True}
  40.90 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'gcode_error', 'line': 124}
  72.29 [job_done] {'label': 'resume@52'}
```
### Same, with Safe mode (one line in flight)
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  39.50 error:20 Unsupported command ← 'G1 X5 Y0'  → resending (retry 1)
  71.03 [job_done] {'label': 'job'}
```
### Corrupted digit, still valid G-code, lands on the bed
Outcome: RUINED (stray burns) — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  69.77 [job_done] {'label': 'job'}
```
### Corrupted digit lands off the bed, soft limits OFF
Outcome: RUINED (stray burns) — finished
```
   0.61 [reconnected] {'pos_trusted': True}
 125.41 [job_done] {'label': 'job'}
```
### Corrupted digit lands off the bed, soft limits ON ($20=1)
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  39.50 ALARM:2  Soft limit — target outside travel
  39.50 FAULT [alarm] ALARM:2 Soft limit — target outside travel — resume point: path 52 (leg_outline), 79% of job
  39.50 [fault] {'kind': 'alarm', 'detail': 'ALARM:2 Soft limit — target outside travel', 'resume_line': 123, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.7884615384615384, 't': 39.49800000000231, 'max_sent': 125, 'last_pos': (194.659, 36.403999999999996), 'pos_lost': False, 'acked': 125, 'flushed_early': False}
  40.70 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'alarm', 'line': 124}
  72.08 [job_done] {'label': 'resume@52'}
```
### One 'ok' lost on the way back
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  47.89 FAULT [ack_lost] controller idle with acks outstanding (lost data) — resume point: path 52 (leg_outline), 80% of job
  47.89 [fault] {'kind': 'ack_lost', 'detail': 'controller idle with acks outstanding (lost data)', 'resume_line': 125, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.8012820512820513, 't': 47.88800000001256, 'max_sent': 125, 'last_pos': (5.0, 0.0), 'pos_lost': False, 'acked': 125, 'flushed_early': False}
  48.90 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'ack_lost', 'line': 126}
  71.87 [job_done] {'label': 'resume@52'}
```
### One 'ok' duplicated (sender over-fills RX buffer)
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  39.50 unexpected 'ok' — ack desync, pausing stream until controller buffer drains
  39.50 [warning] {'kind': 'desync'}
  71.03 [job_done] {'label': 'job'}
```
### Laptop sleeps / app crashes mid-job, restart 10 s later, has homing
Outcome: COMPLETE — finished
```
   0.63 [reconnected] {'pos_trusted': True}
  45.95 app restarted, journal restored
  46.66 [reconnected] {'pos_trusted': False}
  46.70 homing to recover position
  49.80 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'app_restart', 'line': 121}
  89.39 [job_done] {'label': 'resume@52'}
```
