---
title: Bloom filters
type: learned
status: to-learn
summary: A small bit array that says "maybe present" or "surely absent", used to skip expensive lookups.
aliases: [probabilistic set, membership test]
updated: 2026-01-12
---

## Why it came up

Searching the notes for a word read every page. A filter could skip pages that surely lack it.

## What I understand so far

Hash each word a few times and set those bits. A lookup checks the same bits. False positives happen; false negatives never do.

## Lesson

none yet
