# Edge Burn — link test results (simulated Atomstack A10 board)

These runs use Edge Burn's own Link test (Grbl ▸ Link test) against the simulated laser in `sim/laser_sim.py`:
- **WiFi:** behaves like the Atomstack / MKS DLC32 ESP32 board. Raw GRBL on TCP port 8080, one client at a time, 8–20 ms one-way latency with 150 ms spikes on 2% of packets, ESP3D `[ESPxxx]` commands. It ran on its own network address, so the app had to **find it by sweeping the network**.
- **USB:** a real serial port paced at 115200 baud.

Check mode (`$C`) streams every line and the controller acknowledges each one, but nothing moves and the laser stays off.

| Link | Discovery | Status RTT (median / 95%) | Capacity | Job need (busiest second) | Headroom | Rejected |
|---|---|---|---|---|---|---|
| WiFi :8080 — panels.svg | found by sweep in 1.4 s | 31 / 179 ms | 101 lines/s | 27 lines/s | 3.7× ✓ | 0 |
| WiFi :8080 — dense test job | — | — | 104 lines/s | 29 lines/s | 3.6× ✓ | 0 |
| USB 115200 — panels.svg | serial port | 5 / 6 ms | 529 lines/s | 27 lines/s | 19.6× ✓ | 0 |

**Found and fixed during these tests:** curves were cut into fixed 0.25 mm pieces, so the dense job asked for 100 lines/s. That is 1.0× headroom over WiFi, so it would have stuttered. Curves are now flattened adaptively to stay within 0.01 mm of the true shape, which means 2–4× fewer lines with no visible difference. The same job now has 3.6× headroom.

The WiFi setup wizard was also run against the simulated board over USB. It saw access-point mode (192.168.4.1), sent `[ESP100]` with the network name, `[ESP101]` with the password (masked in every log), `[ESP110]STA` and `[ESP444]RESTART`, then read back the network IP with `[ESP111]` and offered to switch to WiFi on port 8080.

## Full reports

#### WiFi (current job)
```
### Run — 2026-12-07 17:50
machine profile: My laser

## 1. Discovery
search took 1.4 s
- WiFi 192.0.2.57:8080  GRBL

## 2. Connection
connected to WiFi 192.0.2.57:8080 in 0.67 s
link type: WiFi TCP port 8080

## 3. Controller
firmware: [VER:1.1h.20211015:]  [OPT:VL,15,128]
planner 15 blocks, RX buffer 128 bytes
$30 max S=1000  $32 laser mode=1  $22 homing=?  $20 soft limits=?  $10 report=3  travel 400×400 mm
buffer reporting (Bf): yes

## 4. Latency
status round trip ('?'): median 31.4 ms, 95% 178.6 ms, max 183.5 ms, lost 0/30
command round trip ($G → ok): median 32.5 ms, 95% 185.7 ms, max 185.7 ms, lost 0/20

## 5. Streaming test (check mode — no motion, laser off)
current job (panels.svg): 5034 lines, 95 kB, ~625 s of motion
line rate the job needs at full speed: average 8/s, busiest second 27/s
streamed 5034 lines in 49.84 s → 101 lines/s, 1.9 kB/s
controller RX buffer while streaming: median 0 B queued (max 0)
rejected lines: 0   faults: 0
link capacity 101 lines/s vs busiest-second need 27 lines/s → headroom 3.7×

## Verdict
✓ link sustains 3.7× what this job needs. Safe to cut over WiFi.
```
#### USB
```
### Run — 2026-12-07 17:51
machine profile: My laser

## 1. Discovery
search took 3.2 s
- USB /dev/pts/0  (already connected, not re-probed)

## 2. Connection
using live connection: USB /dev/pts/0
link type: USB serial

## 3. Controller
firmware: [VER:1.1h.20211015:]  [OPT:VL,15,128]
planner 15 blocks, RX buffer 128 bytes
$30 max S=1000  $32 laser mode=1  $22 homing=?  $20 soft limits=?  $10 report=3  travel 400×400 mm
buffer reporting (Bf): yes

## 4. Latency
status round trip ('?'): median 5.1 ms, 95% 5.5 ms, max 5.6 ms, lost 0/30
command round trip ($G → ok): median 5.3 ms, 95% 7.8 ms, max 7.8 ms, lost 0/20

## 5. Streaming test (check mode — no motion, laser off)
current job (panels.svg): 5034 lines, 95 kB, ~625 s of motion
line rate the job needs at full speed: average 8/s, busiest second 27/s
streamed 5034 lines in 9.52 s → 529 lines/s, 10.0 kB/s
controller RX buffer while streaming: median 0 B queued (max 0)
rejected lines: 0   faults: 0
link capacity 529 lines/s vs busiest-second need 27 lines/s → headroom 19.6×

## Verdict
✓ link sustains 19.6× what this job needs. Safe to cut over USB.
```
#### WiFi (dense test job, after the curve fix)
```
### Run — 2026-12-07 17:53
machine profile: My laser

## 1. Discovery
search took 1.4 s
- WiFi 192.0.2.57:8080  GRBL

## 2. Connection
connected to WiFi 192.0.2.57:8080 in 0.70 s
link type: WiFi TCP port 8080

## 3. Controller
firmware: [VER:1.1h.20211015:]  [OPT:VL,15,128]
planner 15 blocks, RX buffer 128 bytes
$30 max S=1000  $32 laser mode=1  $22 homing=?  $20 soft limits=?  $10 report=3  travel 400×400 mm
buffer reporting (Bf): yes

## 4. Latency
status round trip ('?'): median 32.8 ms, 95% 183.1 ms, max 183.2 ms, lost 0/30
command round trip ($G → ok): median 31.6 ms, 95% 181.3 ms, max 181.3 ms, lost 0/20

## 5. Streaming test (check mode — no motion, laser off)
synthetic dense job (30 circles + hatch fill): 2566 lines, 49 kB, ~423 s of motion
line rate the job needs at full speed: average 6/s, busiest second 29/s
streamed 2566 lines in 24.75 s → 104 lines/s, 2.0 kB/s
rejected lines: 0   faults: 0
link capacity 104 lines/s vs busiest-second need 29 lines/s → headroom 3.6×

## Verdict
✓ link sustains 3.6× what this job needs. Safe to cut over WiFi.
```
