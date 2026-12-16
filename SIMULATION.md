# Edge Burn — streaming failure simulation

Test plate: 2000 mm of burn in 55 toolpaths (cuts, a double cut and a fill engrave), 195 G-code lines, 70 s job. Each fault hits mid-job.

*naive* = plain character-counting streaming like LaserGRBL (errors ignored, no watchdog, no resume). *edge* = Edge Burn failsafes with automatic recovery.

Coverage = share of the intended burn that got burned. Stray = burn where nothing should be (ruins the part). Reburn = extra burn on top of correct lines (harmless on cuts).

| Scenario | naive | edge | edge coverage | edge stray | edge reburn |
|---|---|---|---|---|---|
| USB, no faults | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| WiFi, normal jitter | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| USB cable drop 3 s mid-cut (controller keeps power, no auto-reset) | INCOMPLETE (53.8%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| USB drop 3 s, Arduino auto-resets on reconnect, has homing | INCOMPLETE (53.8%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 50 mm |
| USB drop 3 s, Arduino auto-resets, NO homing switches | INCOMPLETE (53.8%, stray 0.0 mm) | **INCOMPLETE** | 56.21% | 0.0 mm | 0 mm |
| WiFi drops 4 s mid-cut | INCOMPLETE (84.1%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| WiFi stall 1.5 s (TCP survives) | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| WiFi stall 9 s (beyond watchdog) | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| Controller brown-out reset mid-cut (PSU/EMI), has homing | INCOMPLETE (62.6%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 2 mm |
| Corrupted byte → controller rejects line (error:20) | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| Same, with Safe mode (one line in flight) | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| Corrupted digit, still valid G-code, lands on the bed | RUINED (stray burns) (100.0%, stray 43.8 mm) | **RUINED (stray burns)** | 97.99% | 75.5 mm | 1 mm |
| Corrupted digit lands off the bed, soft limits OFF | RUINED (stray burns) (100.0%, stray 1761.7 mm) | **RUINED (stray burns)** | 97.99% | 1782.7 mm | 10 mm |
| Corrupted digit lands off the bed, soft limits ON ($20=1) | INCOMPLETE (68.4%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| One 'ok' lost on the way back | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 40 mm |
| One 'ok' duplicated (sender over-fills RX buffer) | COMPLETE (100.0%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 0 mm |
| Laptop sleeps / app crashes mid-job, restart 10 s later, has homing | INCOMPLETE (58.2%, stray 0.0 mm) | **COMPLETE** | 100.00% | 0.0 mm | 97 mm |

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
  71.07 [job_done] {'label': 'job'}
```
### USB cable drop 3 s mid-cut (controller keeps power, no auto-reset)
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  32.35 FAULT [link_lost] port vanished — resume point: path 52 (leg_outline), 67% of job
  32.35 [fault] {'kind': 'link_lost', 'detail': 'port vanished', 'resume_line': 125, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.6684491978609626, 't': 32.35199999999357, 'max_sent': 128, 'last_pos': (224.15300000000002, 64.712), 'pos_lost': False, 'acked': 129, 'flushed_early': False, 'uncertain': False, 'err_line': None}
  32.35 [link_down] {'reason': 'port vanished'}
  35.97 [reconnected] {'pos_trusted': True}
  37.00 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'link_lost', 'line': 129}
  73.64 [job_done] {'label': 'resume@52'}
```
### USB drop 3 s, Arduino auto-resets on reconnect, has homing
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  32.35 FAULT [link_lost] port vanished — resume point: path 52 (leg_outline), 67% of job
  32.35 [fault] {'kind': 'link_lost', 'detail': 'port vanished', 'resume_line': 125, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.6684491978609626, 't': 32.35199999999357, 'max_sent': 128, 'last_pos': (224.15300000000002, 64.712), 'pos_lost': False, 'acked': 129, 'flushed_early': False, 'uncertain': False, 'err_line': None}
  32.35 [link_down] {'reason': 'port vanished'}
  37.17 [reconnected] {'pos_trusted': False}
  37.20 homing to recover position
  40.40 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'link_lost', 'line': 126}
  82.03 [job_done] {'label': 'resume@52'}
```
### USB drop 3 s, Arduino auto-resets, NO homing switches
Outcome: INCOMPLETE — stopped safely: position lost and no homing — operator must decide
```
   0.61 [reconnected] {'pos_trusted': True}
  32.35 FAULT [link_lost] port vanished — resume point: path 52 (leg_outline), 67% of job
  32.35 [fault] {'kind': 'link_lost', 'detail': 'port vanished', 'resume_line': 125, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.6684491978609626, 't': 32.35199999999357, 'max_sent': 128, 'last_pos': (224.15300000000002, 64.712), 'pos_lost': False, 'acked': 129, 'flushed_early': False, 'uncertain': False, 'err_line': None}
  32.35 [link_down] {'reason': 'port vanished'}
  37.17 [reconnected] {'pos_trusted': False}
```
### WiFi drops 4 s mid-cut
Outcome: COMPLETE — finished
```
   0.63 [reconnected] {'pos_trusted': True}
  40.75 no data from controller for 5.0s — link considered dead
  40.75 [link_dead] {}
  40.75 FAULT [link_lost] watchdog — resume point: path 52 (leg_outline), 70% of job
  40.75 [fault] {'kind': 'link_lost', 'detail': 'watchdog', 'resume_line': 130, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.6951871657754011, 't': 40.75000000000384, 'max_sent': 134, 'last_pos': (281.995, 80.497), 'pos_lost': False, 'acked': 135, 'flushed_early': False, 'uncertain': False, 'err_line': None}
  40.75 [link_down] {'reason': 'watchdog'}
  41.92 [reconnected] {'pos_trusted': True}
  42.95 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'link_lost', 'line': 135}
  75.42 [job_done] {'label': 'resume@52'}
```
### WiFi stall 1.5 s (TCP survives)
Outcome: COMPLETE — finished
```
   0.63 [reconnected] {'pos_trusted': True}
  71.07 [job_done] {'label': 'job'}
```
### WiFi stall 9 s (beyond watchdog)
Outcome: COMPLETE — finished
```
   0.63 [reconnected] {'pos_trusted': True}
  33.74 no data from controller for 5.0s — link considered dead
  33.74 [link_dead] {}
  33.74 FAULT [link_lost] watchdog — resume point: path 51 (slot_b), 64% of job
  33.74 [fault] {'kind': 'link_lost', 'detail': 'watchdog', 'resume_line': 119, 'resume_path': 51, 'shape': 'slot_b', 'done': 0.6363636363636364, 't': 33.74199999999527, 'max_sent': 124, 'last_pos': (152.265, 28.630000000000003), 'pos_lost': False, 'acked': 125, 'flushed_early': False, 'uncertain': False, 'err_line': None}
  33.74 [link_down] {'reason': 'watchdog'}
  38.53 [reconnected] {'pos_trusted': True}
  39.60 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'link_lost', 'line': 125}
  79.68 [job_done] {'label': 'resume@52'}
```
### Controller brown-out reset mid-cut (PSU/EMI), has homing
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  40.95 FAULT [controller_reset] controller reset itself during the job — resume point: path 52 (leg_outline), 72% of job
  40.95 [fault] {'kind': 'controller_reset', 'detail': 'controller reset itself during the job', 'resume_line': 134, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.7165775401069518, 't': 40.954000000004086, 'max_sent': 137, 'last_pos': (199.395, 39.197), 'pos_lost': True, 'acked': 138, 'flushed_early': False, 'uncertain': False, 'err_line': None}
  40.95 [controller_reset] {}
  41.30 homing to recover position
  44.50 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'controller_reset', 'line': 135}
  78.79 [job_done] {'label': 'resume@52'}
```
### Corrupted byte → controller rejects line (error:20)
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  37.09 error:20 Unsupported command ← 'G1 X195 Y37'  → resending (retry 1)
  71.03 [job_done] {'label': 'job'}
```
### Same, with Safe mode (one line in flight)
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  37.09 error:20 Unsupported command ← 'G1 X195 Y37'  → resending (retry 1)
  71.03 [job_done] {'label': 'job'}
```
### Corrupted digit, still valid G-code, lands on the bed
Outcome: RUINED (stray burns) — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  72.50 [job_done] {'label': 'job'}
```
### Corrupted digit lands off the bed, soft limits OFF
Outcome: RUINED (stray burns) — finished
```
   0.61 [reconnected] {'pos_trusted': True}
 140.93 [job_done] {'label': 'job'}
```
### Corrupted digit lands off the bed, soft limits ON ($20=1)
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  37.09 ALARM:2  Soft limit — target outside travel
  37.09 FAULT [alarm] ALARM:2 Soft limit — target outside travel — resume point: path 52 (leg_outline), 71% of job
  37.09 [fault] {'kind': 'alarm', 'detail': 'ALARM:2 Soft limit — target outside travel', 'resume_line': 132, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.7058823529411765, 't': 37.089999999999364, 'max_sent': 135, 'last_pos': (248.767, 63.882999999999996), 'pos_lost': False, 'acked': 135, 'flushed_early': False, 'uncertain': False, 'err_line': None}
  38.35 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'alarm', 'line': 133}
  72.29 [job_done] {'label': 'resume@52'}
```
### One 'ok' lost on the way back
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  40.49 FAULT [ack_lost] controller idle with acks outstanding (lost data) — a reply or a move was lost on the way; resume cuts the last moves again so nothing is skipped — resume point: path 52 (leg_outline), 72% of job
  40.49 [fault] {'kind': 'ack_lost', 'detail': 'controller idle with acks outstanding (lost data) — a reply or a move was lost on the way; resume cuts the last moves again so nothing is skipped', 'resume_line': 135, 'resume_path': 52, 'shape': 'leg_outline', 'done': 0.7219251336898396, 't': 40.48800000000352, 'max_sent': 136, 'last_pos': (185.0, 19.5), 'pos_lost': False, 'acked': 136, 'flushed_early': False, 'uncertain': True, 'err_line': 136}
  41.50 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'ack_lost', 'line': 135}
  74.18 [job_done] {'label': 'resume@52'}
```
### One 'ok' duplicated (sender over-fills RX buffer)
Outcome: COMPLETE — finished
```
   0.61 [reconnected] {'pos_trusted': True}
  37.09 unexpected 'ok' — ack desync, pausing stream until controller buffer drains
  37.09 [warning] {'kind': 'desync'}
  71.03 [job_done] {'label': 'job'}
```
### Laptop sleeps / app crashes mid-job, restart 10 s later, has homing
Outcome: COMPLETE — finished
```
   0.63 [reconnected] {'pos_trusted': True}
  45.95 app restarted, journal restored
  46.61 [reconnected] {'pos_trusted': False}
  46.65 homing to recover position
  49.80 [resumed] {'path': 52, 'shape': 'leg_outline', 'from_kind': 'app_restart', 'line': 129}
  89.60 [job_done] {'label': 'resume@52'}
```
