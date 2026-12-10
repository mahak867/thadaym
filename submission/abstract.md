# Thadayam (தடயம்): an offline Tamil–English case copilot for cybercrime investigation

**Problem statement:** PS1, Agentic AI for Cybercrime Investigation ("AI Investigation Chat & CoWork System")
**Team:** [team name] · [member 1], [member 2], [member 3], [member 4] · [college]
**Contact:** [email / phone]

## The problem

A single financial-fraud complaint to the Cyber Crime Wing can generate dozens of files: call detail records (CDR), internet session records (IPDR), subscriber forms (CAF) and bank statements, each in a different operator or bank layout. Investigating Officers read these by hand in spreadsheets to answer basic questions: who did the suspect talk to, where did the money go, does this number or account appear in another case? Tamil Nadu has frozen ₹314 crore of fraud proceeds but refunded only about ₹62 crore, and operations such as Thirai Neekku showed that one network can sit behind hundreds of complaints. Slow, manual cross-referencing is where those links are lost.

## Our solution

Thadayam is a desktop application that runs entirely on the officer's computer, with no internet connection and no data leaving the machine. The officer points it at a case folder. Thadayam:

1. **Takes the evidence in safely.** It inventories the folder, computes a SHA-256 hash of every original file before reading it, never modifies the originals, and parses only what the officer confirms. Telecom and bank files in different layouts are parsed into one database; every rejected row is kept with its reason.
2. **Answers questions in Tamil, English or Tanglish.** For example: "இரவு 1 மணி முதல் 4 மணி வரை யாரை அழைத்தது?", "Where did the victim's money go?", "call forwarding irukka?". Every fact in an answer carries a citation to the exact file and row, which opens with one click.
3. **Never computes with the language model.** Counting, joining and timing are done by 25 deterministic database tools. A fact checker then compares every number, phone number, account, date and amount in the answer against the tool results, and blocks any answer containing a value that is not in the cited records. If the data is not in the case, Thadayam says so.
4. **Finds what officers miss.** These include money trails across mule layers, calls made minutes before each transfer, one handset used with many SIM cards (SIM box), call forwarding, rapid pass-through accounts, and identifiers shared with other cases, such as the same IMEI, bank account or public IP in a Tiruppur case. Each is shown as an indicator for the officer to verify, never as a conclusion of guilt.
5. **Suggests the next step and drafts the paperwork.** It recommends specific actions, such as requesting the CDR of a frequent contact, getting a bank statement for an account that received money, or coordinating with a linked case. It drafts a BNSS Section 94 notice to the telecom operator, a bank freeze/KYC request, a case report and a BSA 2023 Section 63 electronic-evidence certificate, in Tamil or English, as PDF and DOCX, asking for any missing field instead of leaving a blank.
6. **Is built to stand in court.** Every login, query, parse and document is written to an append-only audit log in which each entry is chained to the previous one by a hash, so any edit or deletion is detectable. Database rules block changes to the log. Aadhaar numbers are masked, under Section 29 of the Aadhaar Act. Officers and administrators have separate, enforced roles.

## What makes it different

- **Verified answers, not plausible ones.** A fact checker that rejects unsupported numbers, plus row-level citations, rather than a chatbot over spreadsheets.
- **Agentic, and visibly so.** An animated "Investigation Room" shows the AI agents at work for each question: the records parser, call analyst, money-trail analyst, fact checker and legal advisor. It replays the tools that actually ran, so a supervisor can see how an answer was reached.
- **Measured honestly.** We publish a score sheet, which the problem statement asks for, from two question sets. The first has 383 questions generated from the synthetic case, where Thadayam scores 100% accuracy, 100% correct refusals and 0% fabrication. The second is a fresh held-out set of 152 questions written independently, without access to the code, where Thadayam scores 76% accuracy, 86% correct refusals and 2.6% fabrication. We show both numbers, and list the remaining failure types openly. Median response time is about 12 ms on a laptop CPU, and a 100,000-row CDR parses in about 7 seconds.

## Technology

Python with FastAPI, and PostgreSQL 16, both local. React and TypeScript frontend in a desktop window. pdfplumber, pandas and openpyxl parse the files. LibreOffice, running locally, turns DOCX into PDF. An optional openly licensed local language model, served through Ollama or llama.cpp on the same machine, phrases answers. A rule-based mode works with no model at all, so the system never depends on one. Network access is limited to the local machine. Minimum hardware: a 4-core CPU, 8 GB RAM and 10 GB of disk, with 16 GB RAM if the optional local model is used.

## Status

The working prototype covers the mandatory requirements of PS1 (FR-1 to FR-16). Files that need OCR are flagged today, and local OCR (optional, FR-6) is next. It is demonstrated on a synthetic but realistic Coimbatore investment-fraud case worth ₹38 lakh, linked to a Tiruppur case. 570+ automated tests pass. All data in the demo is synthetic; no real case data was used to build or test the system.
