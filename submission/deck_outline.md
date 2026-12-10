# Thadayam: submission deck (12 slides)

Style: dark navy (#0f1f3a) title bars, saffron accent (#d97706), white body; Noto Sans Tamil for Tamil text. One idea per slide, large screenshots, few words. Speaker notes carry the detail.

## 1. Title
- **தடயம் Thadayam**
- An offline Tamil–English case copilot for cybercrime investigation
- PS1: Agentic AI for Cybercrime Investigation · TN Police Hackathon 2026
- [Team name] · [members] · [college]
- Visual: real-14-room.png (Investigation Room), dimmed, full-bleed behind the title
- Notes: "Thadayam means trace or clue: the thing an investigator follows."

## 2. The problem officers face
- One complaint produces CDRs, IPDRs, CAFs and bank statements, each in a different layout
- Read by hand in spreadsheets: who called whom, where the money went, is this number in another case?
- ₹314 crore frozen, about ₹62 crore refunded. One network can sit behind hundreds of complaints (Op. Thirai Neekku: 212 offenders, 654 complaints)
- Links between cases are lost in manual cross-referencing
- Notes: the time sink is not analysis but cross-referencing across files and cases.

## 3. What Thadayam does
Six steps across the slide, each with an icon:
1. Hash and parse the case folder
2. Ask in Tamil, English or Tanglish
3. Every fact cited to file and row
4. Fact checker blocks unsupported numbers
5. Indicators and next steps
6. Notices, certificates and an audit trail
- Footer: runs fully offline on one laptop: no internet, no data leaves the machine

## 4. Ask in your own language
- Visual: real-16-chat-ta.png (Tamil answer), plus an inset of real-04-chat-1.png (English)
- Callouts: "Verified 52/52" badge · citation chips [1][2] · "Indicator — verify" tag
- Example questions: "இரவு 1 மணி முதல் 4 மணி வரை யாரை அழைத்தது?" · "Where did the victim's money go?" · "call forwarding irukka?"

## 5. Every answer is checked against the records
- Diagram: Question → Router → 25 database tools (all counting done in SQL) → Answer → **Fact checker** → Officer
- The fact checker extracts every number, phone, account, date and amount from the answer. Any value not in the tool results is blocked
- If it's not in the case, Thadayam says so, and doesn't guess
- Click any citation → the original row, with the file's SHA-256 hash
- Visual: real-05-chat-source.png
- Notes: the model never does arithmetic. This is how the design meets FR-7 and FR-15.

## 6. Follow the money
- Visual: real-06-money.png
- Victim → layer-1 mule → layer-2 mules → cash-out: ₹38,00,000 traced across 3 layers
- Hops of 5–20 minutes between credit and onward debit: a rapid pass-through indicator
- Click an arrow → the bank row it came from

## 7. The call before every transfer
- The money trail and the call records, joined
- Five calls from the suspect to the mule holder, each **2–4 minutes before** a ₹5.5–6.8 lakh transfer
- Visual: real-04-chat-4.png (the "calls before transfers" answer)
- Notes: this is the moment in the demo. No officer finds this by scrolling two spreadsheets.

## 8. Links across cases
- Visual: real-07a-links.png
- The same handset (IMEI), two mule accounts and a public IP appear in a Tiruppur case
- Only identifiers that point at a person count: SMS sender IDs and shared server IPs (Google, Telegram) are excluded
- A name-only match is flagged "verify"
- One handset with 23 SIM cards: a SIM-box indicator

## 9. Next steps and paperwork
- Visual: real-08-next.png beside real-13-docs.png
- Ranked suggestions, each with its reason and source: request IMEI-wise CDR · coordinate with the Tiruppur case · trace the cash-out account · request the CDR of a frequent contact
- Drafts in Tamil or English, as PDF and DOCX: BNSS S.94 notice to operator · bank freeze/KYC request · case report · BSA 2023 S.63 certificate
- Missing fields are asked for, never left blank. Nothing is sent automatically.

## 10. The agents, made visible
- Visual: real-14-room.png
- Ten agents in a Cyber Crime Wing office: intake clerk, records parser, call analyst, money-trail analyst, link analyst, fact checker, legal advisor, document clerk, auditor, case lead
- The room replays the tools that actually ran for each answer: nothing on screen is staged
- Lets a supervisor see how an answer was reached

## 11. Built to stand in court
- SHA-256 of every original file at intake. Originals are read-only
- Append-only audit log, hash-chained and protected by database rules. "Verify chain" detects any tampering
- Officer and admin roles enforced in the backend. Auto-lock after inactivity. Server bound to the local machine only
- Aadhaar numbers masked (Aadhaar Act s.29). Legal provisions are advisory, for Legal Cell verification
- Visual: real-09-admin-audit.png

## 12. Measured, not claimed
Score-sheet table:

| | Questions | Accuracy | Correct refusals | Fabrication |
|---|---|---|---|---|
| Generated from case facts | 383 | [100%] | [100%] | [0%] |
| Held-out, written independently | 126 | [__%] | [__%] | [__%] |

- Tamil / English / Tanglish broken out
- Median answer about 12 ms on a laptop CPU · a 100,000-row CDR parses in about 7 s · 317 automated tests
- Stack: Python, FastAPI, PostgreSQL 16, React, with an optional local open model (Ollama/llama.cpp). Works with no model at all
- Minimum hardware: 4-core CPU, 8 GB RAM (16 GB with local model), 10 GB disk
- Closing line: **Every answer traceable to a row. Every row traceable to a hash.**
