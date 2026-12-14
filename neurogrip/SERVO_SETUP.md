# Servo zero and curl following

Open **Servo assistance**. The SG90 starting reference follows the original code: 0° rest, increasing angles to pull, pins 26/27/14/25. Default travel is 10°, adjustable ±1° to ±180°, with zero and end positions constrained to 0–180°. Verify direction and pulse range with the mechanism unloaded. This is a bench-control feature, not validated rehabilitation assistance.

1. Upload new firmware (`0.3.1-servo-travel-180`). Keep `ALLOW_ASSISTANCE=false` until bench setup; enable it explicitly in local `config.h` and upload when ready. Updating the source never enables motors automatically.
2. Keep the glove off the hand and tendons disconnected or slack, with an independent power cutoff/release. The normally-closed GPIO23-to-GND stop loop must be closed. Use a suitable separate servo supply with shared ground; do not power four servos from ESP32 3.3V.
3. Set each **Zero** shaft angle and signed **Travel**. **Save zero settings** saves these on this computer without moving motors. Each **Move … to zero** button commands that servo to its zero angle. This is not measured homing: servos have no position feedback. Attachment can jump directly to zero.
4. Select fingers, then **Start following selected fingers**. Each selected finger needs a saved straight/curl range; others can remain uncalibrated. Small and reversed ADC ranges work. Straight commands zero, full curl commands zero plus travel, with values clamped to that range. **Zero sensors** does not alter this mapping.
5. Keep this page visible. Tracking after attachment has no software speed limit; a sudden sensor change can cause a sudden servo movement. Changing settings, leaving the page or Stop ends the session. Missing heartbeat expires after 800ms in firmware. Reboot/reconnect/reload never resumes movement automatically. Live servo degrees are commanded shaft positions, not measured servo or finger angles.

Small ADC spans amplify noise. Follow mode permits calibrated rail endpoints, so the rail warning cannot detect sensor disconnection; low readings on unselected fingers do not block it. Speed and travel limits do not limit pulling force. PWM detachment may leave tendon tension; use the physical release. No physical servo movement was tested during development.

Verification: ESP32 firmware compiled; 70 automated tests passed, including simulated small per-finger ranges, reverse travel, capability/stop gates and expired/rebooted sessions. Tests issue no hardware commands.

Travel above 30 degrees requires firmware version 0.3.1-servo-travel-180 or later advertising `servo_max_travel_deg: 180`. The backend rejects larger travel on older firmware before issuing movement commands. Existing saved travel and the 10-degree default are preserved. The 180-degree software ceiling does not establish the mechanically usable range of an individual SG90 or glove linkage. The current firmware removes the software movement speed limit; pulse-width endpoints, the stop loop and heartbeat limits are unchanged.

The example firmware configuration uses 500–2500 µs servo endpoints. Verify these against each servo model and its unloaded mechanical range before use; wider pulses can drive a servo into its stop. Follow mode suppresses sub-degree target noise but has no software speed limit.
