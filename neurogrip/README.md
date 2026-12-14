# NeuroGrip AJ


NeuroGrip AJ combines the NeuroGrip dashboard, Python/Flask backend, and ESP32 rehabilitation-glove firmware. It includes the redesigned responsive interface, four-finger sensor calibration and tracking, recording tools, firmware updates, and configurable servo travel up to 180 degrees.

## Start on Windows

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pythonw.exe Glove.pyw
```

Choose USB, Wi-Fi, or Demo in the website. Create a profile and capture straight-hand and comfortable-curl poses before tracking your real hand. USB port numbers are specific to each computer.

## ESP32 configuration

Copy `firmware/RehabGlove/config.example.h` to `firmware/RehabGlove/config.h`, configure the local values, and upload `RehabGlove.ino` using Arduino IDE with the correct board and USB port. Firmware source in this repository is version `0.3.1-servo-travel-180`. Keep assistance disabled until the mechanism has been tested unloaded. The 180-degree software ceiling does not establish a safe mechanical range for an individual servo or glove linkage.

The repository excludes connection credentials, local firmware configuration, databases, user recordings, runtime state, virtual environments, and compiled firmware. A fresh checkout starts without your existing user profiles or calibration data.

Based on the [rehab-glove project](https://github.com/yashsharma2512/rehab-glove), with NeuroGrip interface and tracking updates.

---

ESP32 DevKit firmware, a Python/Flask backend and a complete local browser dashboard. Four sensors cover index, middle, ring and pinky; there is no thumb measurement. The website works offline after dependencies are installed.

## Run after uploading firmware — no terminal

Power on the ESP32 and double-click the **Rehab Glove** Desktop shortcut, or **Glove.pyw** in this repository. Flask starts in the background and opens the website in your default browser. Opening the shortcut again returns to the running website. No command window, second terminal or typed URL is needed. Python with Tkinter must be installed; missing components install behind a graphical progress screen on first launch. Keep internet connected for that first setup.

On the website, click **Connect glove**, choose **Wi-Fi** and click **Connect**. The app can join glove Wi-Fi automatically using saved settings. Credentials are read from your local firmware configuration; change them under **Connection settings** if needed. USB and Demo are available in the same menu. Close Arduino Serial Monitor before using USB. Automatic Wi-Fi joining needs a working Windows Wi-Fi adapter and matching credentials. Router mode uses your existing network. The website does not upload firmware; upload it once through Arduino IDE first.

Create a user with the **+** button or **Create a user**. Open **Calibration**, start, hold your hand straight, capture, curl comfortably, then capture and save. **Overview** shows the animated hand, raw readings, curl percentages and estimated angles. Degrees appear only for fingers with externally measured angle references. Demo includes steady capture poses to try the workflow without hardware.

**Movement sessions** records training samples, tries experimental identity matching, reviews practice candidates and exports recordings. **User profiles** stores approved practice limits. Pattern matches never switch the user or control servos automatically. The website never arms assistance. **Stop assistance** sends STOP; use a physical release if tension remains. **Close application** shuts down Flask. Closing only the browser tab leaves the local server available for reopening.

Data stays in local SQLite. Credentials stay in the ignored `.connection.json` file or local firmware configuration and are not sent back to the browser. Keep these local files private. The dashboard listens only on this computer's loopback interface; it is not an internet-hosted Site. The earlier native desktop window remains in `desktop.py` for reference; the shortcut opens the website.

### Automatic startup zero

On each new connection or ESP32 reboot, the first valid, unassisted reading sets an independent zero for every finger. Keep your hand at rest while connecting. The Overview cards display signed change from that pose: estimated degrees when measured calibration exists, relative curl percentage when only curl calibration exists, or ADC change before calibration. All four begin at zero. Opening past the starting pose may show negative values; the hand graphic clamps its depiction to 0–100% curl.

**Zero sensors** sets the current pose to zero again without restarting. Display zero is allowed during calibration and for channels at low/zero ADC values: it does not change captured calibration points or clear sensor warnings. It is blocked for active assistance, stale data or an ongoing firmware update. The display resets immediately, and older in-flight readings cannot overwrite the new zero. Raw ADC values remain visible separately from zero-relative change; small sensor jitter can remain after zeroing. No firmware re-upload is needed.

### Wireless firmware updates (OTA)

**One-time enablement:** upload the updated `firmware/RehabGlove/RehabGlove.ino` through USB using Arduino IDE and your existing local `config.h`. Select ESP32 Dev Module and an OTA-capable partition scheme, such as the default; do not choose No OTA / Huge APP. This first USB upload is required because older glove firmware has no update endpoint. The firmware uses the existing `DEVICE_KEY`, so there is no extra OTA password or Bonjour/mDNS setup.

**Later updates:**

1. Build this sketch with the same board, partition scheme, glove network settings and device key. In Arduino IDE choose **Sketch → Export Compiled Binary**.
2. Open the glove website, connect over **Wi-Fi**, then open **Firmware update**. OTA works through either the glove AP or its router/STA address; USB and Demo modes cannot upload firmware.
3. **Check firmware** shows whether OTA is available, the current version and maximum image size.
4. Choose the **application `.bin`**, typically `RehabGlove.ino.bin`. Do not choose a bootloader, partitions or merged-flash image. Keep OTA support in future firmware or the next update will require USB again.
5. With the glove off the hand and on stable power, confirm the checkbox and click **Update glove firmware**. Assistance is stopped, polling pauses, and the device verifies upload size and MD5 integrity before activating the new application.
6. Wait for reboot and automatic reconnection. The website compares the new boot ID and firmware checksum with the uploaded image when the firmware reports it. If reconnection is not confirmed, check power/network and **Check firmware** before retrying. Assistance stays disarmed and startup zero is captured again.

This is authenticated HTTP web OTA, based on [Espressif's web update workflow](https://docs.espressif.com/projects/arduino-esp32/en/latest/ota_web_update.html), not Arduino IDE network-port OTA. Use a trusted local Wi-Fi network: the shared key travels over HTTP, and the image is not publisher-signed. Integrity checks detect transfer corruption; they do not establish who authored an image. Firmware binaries may contain your Wi-Fi credentials and are excluded from Git. Interrupted/invalid transfers are rejected; actual power-loss recovery and OTA hardware operation still need testing on your board. USB remains the recovery method if the new application no longer starts or connects.

## Alternative terminal launcher

After uploading the firmware once, double-click **Start Glove.cmd**. Python 3.10+ must be installed and available on PATH. On the first launch, keep your computer connected to the internet while it installs missing dependencies into a local virtual environment. Once the connection menu appears, join **RehabGlove** Wi-Fi. On later launches, simply join RehabGlove Wi-Fi and double-click the launcher.

Press Enter for Wi-Fi. The default IP is already filled in. It reads the device key from your local firmware configuration when available; otherwise it asks once using hidden input. Connection settings are saved in `.connection.json` on this computer and excluded from Git. This file contains the shared device key in plaintext; keep it private. Option 4 replaces saved Wi-Fi settings.

Once connected, choose an existing user or type a new name, then use the menu to **calibrate**, view readings, record movement, identify a pattern or request practice candidates. No second terminal, environment variables or API commands are needed. USB is option 2 and automatically selects a single matching USB serial adapter; multiple adapters get a selection prompt. Demo is option 3. The launcher never arms assistance and sends STOP when exiting.

The one-time firmware upload and computer Wi-Fi join are still required. For a router connection, use its assigned glove IP once; AP+STA support is unchanged. Advanced manual commands follow below.

## Hardware and data flow

ESP32 samples at 20 Hz. Flask polls via Wi-Fi at up to 20 Hz, or reads USB serial at 115200 baud. SQLite saves profiles, calibrations and recorded sessions on the computer.

| Finger | Flex ADC | Servo signal |
|---|---|---|
| Index | GPIO32 | GPIO26 |
| Middle | GPIO33 | GPIO27 |
| Ring | GPIO34 | GPIO14 |
| Pinky | GPIO35 | GPIO25 |

For **each** flex sensor, wire a divider:

```text
3.3 V ---- flex sensor ----+---- 10 kΩ ---- GND
                          |
                         ADC
```

Use 3.3 V for these dividers, never a 5 V ADC signal. GPIO34/35 require external resistors; the 10 kΩ divider resistors provide them. With this divider arrangement readings normally decrease with bend. A 10 kΩ resistor works, but the useful ADC span depends on your sensor's actual resistance; check the raw readings before choosing thresholds. See [SparkFun's flex sensor divider guide](https://learn.sparkfun.com/tutorials/flex-sensor-hookup-guide).

Power servos from a separate supply rated for their model and combined stall current, with common ground to ESP32. Do not power four servos from the ESP32 3.3 V pin. Servo power and the mechanical release need their own physical cutoff/release arrangement.

## 1. Firmware and AP+STA Wi-Fi

Open `firmware/RehabGlove/RehabGlove.ino` in Arduino IDE. Select your original ESP32 Dev Module and install **ESP32Servo**. This pin mapping is not for ESP32-C3/S3.

Copy `firmware/RehabGlove/config.example.h` to `firmware/RehabGlove/config.h`, then edit `config.h`: router SSID/password, access-point password, and a long unique `DEVICE_KEY`. The local `config.h` is excluded from Git to keep real credentials out of commits. Leave `ALLOW_ASSISTANCE = false` during sensor setup.

Upload. Firmware starts both networks without waiting for the router:

- **STA:** joins your router. Connect the computer to that router and use the ESP32's router-assigned IP. The serial monitor prints it every 10 seconds while connected.
- **AP:** broadcasts `RehabGlove`, normally at `192.168.4.1`. Connect the computer directly to this AP and use that address. Your computer may show “no internet”; the local connection still works.

AP+STA does not automatically bridge the AP to the internet. Both interfaces expose the same sensor API. Use only a trusted local network: the prototype uses an HTTP shared key, not TLS. Never forward it to the internet.

## 2. Run Flask

From this folder in PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:GLOVE_DEVICE_KEY = 'the-same-key-you-set-in-config.h'
.\.venv\Scripts\python.exe app.py --esp32 192.168.4.1
```

For router mode, replace the address with the STA IP. Keep this terminal running. Flask listens only on `127.0.0.1:5000`; the computer connects outward to the ESP32, so you do not need to expose Flask on your network.

Alternatives:

```powershell
python app.py --port COM5       # USB instead of Wi-Fi; close Arduino serial monitor
python app.py --simulate        # Synthetic readings; no glove or servo commands
```

Project-local `.deps` are supported if present; a fresh installation should use the virtual environment above. Live JSON:

```powershell
Invoke-RestMethod http://127.0.0.1:5000/api/live
```

## 3. Guided baseline and curl calibration

Create a user in a second terminal, then run the calibration wizard:

```powershell
$user = Invoke-RestMethod http://127.0.0.1:5000/api/profiles -Method Post -ContentType 'application/json' -Body '{"name":"User 1"}'
python calibrate.py --profile $user.id
```

The wizard sends STOP, enters calibration mode, then asks:

1. **Keep your hand straight**, or at your comfortable starting position. Hold it still for 2 seconds, then press Enter. All four sensor baselines are captured together and assigned relative 0°.
2. **Curl comfortably** and hold for 2 seconds. Optionally enter four independently measured bend angles from baseline, e.g. `70,80,65,50`. Leave blank if you have no external angle measurement, then press Enter to capture.
3. Save. Assistance remains stopped. Recalibrate whenever glove placement changes.

One sensor running across a finger measures aggregate sensor bend. It cannot recover separate knuckle/joint angles. Two-point interpolation is an estimate; flex sensors, glove placement and ADC response are nonlinear. For more accurate angles, collect several reference points with a goniometer and fit a per-sensor curve.

```text
curl_fraction = (reading - straight_reading) / (curled_reading - straight_reading)
curl_percent = clamp(curl_fraction, 0, 1) × 100
estimated_angle = clamp(curl_fraction, 0, 1) × measured_curled_angle
```

This handles either ADC direction. Without a measured curled angle, the API returns `null` degrees and a curl percentage. A baseline taken at a bent starting posture is relative zero, not anatomical extension. Capturing the straight pose also resets the display zero to that pose, so a glove initially connected while curled still animates correctly after calibration.

Each finger maps its own captured straight value to 0% and curl value to 100%, regardless of the absolute ADC level. Examples such as 3 to 7, 0 to 2, or 154 to 134 are usable. Any distinct range of at least **1 ADC count** is accepted, including near the ADC limits; noise and low resolution are warnings rather than rejection criteria. A 1-count range has only two distinguishable levels, so it cannot provide smooth or precise angles. Identical endpoints cannot define a range and require recapture. Captured pose steadiness checks still apply.

Under **Calibrate one finger at a time**, hold a finger straight and press its **Capture straight**, curl it and press **Capture curl**, then press **Save finger**. Each finger is saved independently and other saved ranges are preserved. Repeat for any fingers you want, then press **Finish individual calibration**. The all-finger capture flow remains available. Live raw readings, captured baseline, change, and per-finger quality are shown on the Calibration page.

```powershell
Invoke-RestMethod "http://127.0.0.1:5000/api/live?profile_id=$($user.id)"
```

Returns `sample.raw`, `angles_deg`, `curl_percent`, `connected`, `fault` and `armed` state.

Calibration APIs for a future UI:

| Method | Path | Purpose/body |
|---|---|---|
| POST | `/api/profiles/1/calibration/start` | Stop assistance and start calibration |
| GET | `/api/calibration/status` | Get current step and user prompt |
| POST | `/api/calibration/baseline` | Capture all straight-hand readings |
| POST | `/api/calibration/curl` | `{}` for percentages, or `{"angles_deg":[70,80,65,50]}` |
| POST | `/api/calibration/capture` | Individual capture: `{"finger":0,"pose":"bent","angle_deg":70}`; finger 0–3, pose open/bent |
| POST | `/api/calibration/finish` | Validate and save all four calibrations |
| POST | `/api/calibration/cancel` | Leave previous saved calibration intact |

## 4. Record movement and train experimental user matching

With assistance disarmed, perform the same comfortable open/curl movement sequence for about 10 seconds, then save the preceding window:

```powershell
Invoke-RestMethod "http://127.0.0.1:5000/api/profiles/$($user.id)/sessions" -Method Post -ContentType 'application/json' -Body '{"seconds":10}'
```

Collect at least **three separate, nonoverlapping sessions per user**, for at least **two users**. Prefer multiple glove removals/reapplications and different days. Keep a separate evaluation set; do not treat training matches as evidence of accuracy.

The model is a small local nearest-centroid classifier, fitted from saved session statistics at prediction time: ADC mean, standard deviation, minimum and maximum per finger. No OpenAI API or cloud training is involved. For a new 10-second movement sequence:

```powershell
Invoke-RestMethod http://127.0.0.1:5000/api/identify -Method Post -ContentType 'application/json' -Body '{"seconds":10}'
Invoke-RestMethod http://127.0.0.1:5000/api/model
```

The result is a candidate profile or `match: null` if unknown/ambiguous. Thresholds are provisional and not validated on real users. Flex patterns vary with fit, fatigue and resistance; similar users can overlap. **This is not reliable biometric identity or authentication. Confirm the user manually**, then use that user's calibration. Never let an identity prediction select servo travel or treatment automatically.

Export a user's saved training samples and metadata:

```powershell
Invoke-RestMethod "http://127.0.0.1:5000/api/profiles/$($user.id)/export" | ConvertTo-Json -Depth 20 | Set-Content user-export.json
```

## 5. Range-based practice candidates

Suggestions require measured angle calibration on all four fingers and clinician-approved maximum bend angles. None are supplied by default. Store approved values with `PATCH /api/profiles/1`, body `{"limits":[...four approved angles...]}`. These limits only bound practice candidates; **they do not configure servo travel**.

`POST /api/profiles/1/suggestions` with `{"seconds":10}` reports observed min/max bend and movement range. Its provisional target is 80% of the observed excursion above the observed minimum, capped at the approved maximum. It withholds a target for movement under 5° or outside the calibrated ADC range. These are rule-based candidates for clinician review, not a learned treatment prescription, and there are no default repetitions or force settings. Stop practice if it causes new pain or worsens symptoms; see [NHS guidance](https://www.nhsinform.scot/illnesses-and-conditions/muscle-bone-and-joints/arm-shoulder-and-hand-problems/exercises-for-wrist-hand-and-finger-problems).

## 6. Assistance behavior and limits

The **Servo assistance** menu adds per-finger zero positions and calibrated curl following for SG90 servos. See [Servo setup](SERVO_SETUP.md) for the new firmware and bench procedure. The threshold mode below remains separately available.

The original mapping and **4-second hold / 2-second cooldown** are retained as nonblocking, independent per-finger state machines. Unlike `delay()`, this lets all sensors keep reporting and multiple fingers respond concurrently. Each finger must return past a release threshold before it can trigger again.

Assistance is disabled in firmware by default; servos start detached. Before enabling, establish the correct servo direction, pulse range, unloaded rest position, mechanically limited travel and independent emergency release. `0°→180°` is not assumed safe. There is no force/tension sensor or validated closed-loop joint controller in this prototype, so angle limits cannot guarantee safe pulling force. Bench testing is required before any use on a person.

GPIO23 is an optional **normally closed stop loop to GND**; if open/high it prevents arming and stops PWM. Passive calibration still works with this stop active. It is a software input, not a substitute for cutting servo power and mechanically releasing tendons. **PWM detachment does not guarantee that a servo releases tension.**

Only after appropriate testing, configure each servo's `REST_ANGLE`, `BEND_ANGLE`, pulse limits, sensor `THRESHOLD` and `BEND_INCREASES`, and set `ALLOW_ASSISTANCE=true`. Sensor thresholds and servo shaft angles are separate from estimated finger angles.

`POST /api/assist` accepts `{"command":"ARM"}`, `HEARTBEAT`, or `STOP`. An armed system needs a HEARTBEAT approximately every 200 ms; missing heartbeat for 800 ms disarms it. ARM alone deliberately times out. No automatic heartbeat client is started. Arming is rejected during calibration. HTTP requests and firmware scheduling can delay a software stop; this is not a certified realtime safety controller. A physical cutoff remains necessary.

`POST /api/stop` sends STOP; verify `armed=false` in live telemetry. Sensor rail readings also disarm the system, but this simple check cannot detect every disconnected or faulty flex sensor. No controller should infer safe force from these sensors alone.

## Verification

```powershell
python -m unittest discover -s tests -v
```

Tests cover reversed dividers, measured and unmeasured baseline calibration, weak/unstable capture rejection, assistance interlocks, stale/duplicate/rebooted/gapped telemetry, session export, experimental matching and bounded practice candidates. Synthetic tests do not establish medical accuracy or real-user identification performance. Hardware validation still requires your actual glove.

Development verification: 62 backend, launcher, website and OTA tests passed. Range tests cover 1-count differences, 0–2 ADC endpoints, noisy-but-distinct endpoints with warnings, and saving one finger without changing the others. Browser checks independently saved ring 3–7 and pinky 0–2 ranges in an isolated simulated workspace. Live USB telemetry was previously inspected, and physical display zeroing was verified. Real angle accuracy and sensor wiring are not validated. OTA tests use mocked devices; no firmware was uploaded. The OTA firmware previously compiled for ESP32 core 3.3.12. Physical OTA and power-loss recovery remain untested.
