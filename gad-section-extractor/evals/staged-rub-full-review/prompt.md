---
tags: [gad-section-extractor]
max_turns: 40
timeout_seconds: 1500
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

This is the GAD+TAD for the RUB near bridge 306A on the RYC-PRNT section (box pushing, three stages). I need every portion of the sheet identified - each view, table, notes block, certificate, key plan, title block - with its bounding box, what kind of portion it is, its title, whether it belongs to the GAD or the TAD, and which stage. Please check the boxes properly, this is going into our training dataset. Save the final result as JSON.

Input files: RYC-911.pdf
