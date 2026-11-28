---
title: Garden sensors
type: project
status: active
summary: Cheap soil moisture sensors that ping the phone when the plants need water.
aliases: [soil probe, plant monitor, watering alerts]
updated: 2026-01-10
---

## Goal

Know when the tomatoes need water without walking outside. Each sensor reads soil moisture every ten minutes.

## Status

Two sensors run on batteries. The messages travel over MQTT to a small broker on the spare laptop.

## Decisions

- [Use MQTT for sensor messages](../decisions/2026-01-10-use-mqtt-for-sensor-messages.md)

## Next steps

- Add a third sensor for the herbs.
- Send an alert when a battery runs low.

## Open questions

- Does the cheap probe corrode in wet soil? Unverified.
