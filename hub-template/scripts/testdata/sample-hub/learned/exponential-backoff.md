---
title: Exponential backoff
type: learned
status: learning
summary: Waiting longer after each failed retry, with some jitter, so a struggling server can recover.
aliases: [retry delay, backoff, jitter]
updated: 2026-01-12
---

## Why it came up

A sensor kept retrying every second when the broker was down, and drained its battery.

## What I understand so far

Double the wait after each failure, up to a cap. Add random jitter so many clients do not retry together.

## Lesson

none yet
