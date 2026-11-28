---
title: Use MQTT for sensor messages
type: decision
status: accepted
summary: Sensors publish readings to an MQTT broker, because it is light enough for a battery board.
aliases: [message broker, publish subscribe]
updated: 2026-01-10
---

## Context

The garden sensors wake, send one reading and sleep again. HTTP needs more power per message.

## Decision

Each sensor publishes to an MQTT topic. The broker keeps the last reading.

## Consequences

The broker must stay running. Readings queue while the laptop sleeps.

## Alternatives

Plain HTTP posts, or a hosted service with a monthly fee.
