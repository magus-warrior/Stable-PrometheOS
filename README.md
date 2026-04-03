# HomeAuto – Professional Automation Platform

HomeAuto is a professional-grade automation platform built to orchestrate robotics, residential systems, building infrastructure and bespoke projects. It scales from small boards to large installations, providing flexible control beyond traditional home automation.

Unlike cloud-tethered ecosystems from providers such as Google or Amazon, HomeAuto runs entirely on your own infrastructure. Keep your automation data private and stay off third-party grids while integrating diverse hardware and workflows.

For configuration import instructions and more documentation, see [docs/README.md](docs/README.md).

## Template troubleshooting

A helper script is available to compile every Jinja2 template and surface syntax errors (for example, missing keys or malformed
set literals) before running the server:

```bash
python scripts/validate_templates.py
```

Pass a different template root if needed, e.g. `python scripts/validate_templates.py other_templates`.


## IP trigger precedence and observability

The background IP trigger worker now applies one canonical precedence pipeline for each online/offline event:

1. Resolve active trigger profile(s) using profile activation schedules.
2. Select the profile-bound event action (online/offline mapped device settings).
3. Apply master schedule policy (when enabled).
4. Apply relay/device schedule gate (relay schedule can override profile intent).
5. Apply explicit `force` and override behavior (`respect_schedule` controls whether force may bypass schedule gates).
6. Execute or skip with a structured reason payload.

For observability, these reason payloads are exposed in:

- `GET /debug` under `ip_trigger_presence[*].last_decision`
- `GET /api/ip-triggers/<id>/presence` under `presence.last_decision`
- the monitor payload sources that use IP trigger presence snapshots
