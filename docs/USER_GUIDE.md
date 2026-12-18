# Thadayam: guide for the Investigating Officer

Thadayam is a case copilot that runs on your own computer. It reads the case files you point it to, answers your questions with a source for every fact, and prepares letters and reports. Nothing leaves this computer. No internet is needed.

Use the Tamil/English switch at the top of the screen at any time. Tamil labels are shown in brackets below.

## 1. Sign in and lock
1. Enter your user name and password and press **Sign in** (உள்நுழை). Passwords are set by your Administrator.
2. After 30 minutes of no activity the screen locks (**Session locked**, அமர்வு பூட்டப்பட்டுள்ளது). Enter your password and press **Unlock** (திற) to continue. The Administrator can change the time.
3. Press **Sign out** (வெளியேறு) when you leave the desk.

## 2. Create or open a case
- **Cases** (வழக்குகள்) lists your cases with file count and last activity. Press **Open** (திற) to reopen one with its full chat history.
- **New case** (புதிய வழக்கு): fill **Crime no.** (குற்ற எண்), **Incident date** (நிகழ்வு தேதி), **Station** (காவல் நிலையம்), **District** (மாவட்டம்), **Description** (விவரம்) and **Case folder** (வழக்கு கோப்புறை).
- The case folder is the existing folder on this computer that holds the case files. Type its full path. Thadayam never creates it, never renames, edits or deletes your files, and writes its own output in a `_thadayam_output` sub-folder.

## 3. Load the case files (Files, கோப்புகள்)
1. Press **Scan folder** (கோப்புறையை ஸ்கேன் செய்). You get a table: file name, **Record type** (பதிவு வகை), size, status and SHA-256 fingerprint. Status is **Ready** (தயார்), **Needs OCR** (OCR தேவை) or **Unsupported** (ஆதரிக்கப்படவில்லை).
2. Check the record type of each file (CDR, IPDR, CAF, BANK, OTHER). If it is wrong, change it in the drop-down.
3. Tick the files you want and press **Parse selected** (தேர்ந்தவற்றை பகுப்பாய்வு செய்), then confirm. Nothing is read before you confirm.
4. The **Import summary** (இறக்குமதி சுருக்கம்) shows **Rows read** (படித்த வரிசைகள்), **Rows OK** (சரியானவை) and **Rejected** (நிராகரிக்கப்பட்டவை). Press **View rejected rows** (நிராகரித்த வரிசைகளைக் காண்க) to see each rejected row and the reason. No row is dropped silently.
5. Files marked Needs OCR (scanned PDFs, images) are listed but are **not read** in this version. Ask for a text copy or key the data in.
6. If one file fails, the others still load. Fix the cause and parse that file again.

## 4. Ask questions (Chat, உரையாடல்)
Type in Tamil, English or both, for example "top 5 contacts of 9260181590", "calls between 2 am and 4 am", "யார் இந்த எண்ணை அழைத்தார்கள்".
- Every fact has a number like [1]. Click it to see the **source row**: file, row or page, and the original values.
- If the information is not in the case, Thadayam says so. It does not guess.
- Findings marked **Indicator, verify** (குறிப்பு, சரிபார்க்கவும்) are patterns for you to check. They are not conclusions of guilt.
- Follow-ups work: "and that number?" refers to the previous answer. Each case has its own memory.
- Ask "what next?" for suggestions, "case summary" for a structured summary, or ask for **legal provisions** when you want them. These are advisory and need Legal Cell verification.
- Thadayam refuses to judge guilt, to give live location, or to invent records. Documents are created in the Documents tab, not in chat.
- Numbers in an answer are checked against the data. If a check fails, the answer is replaced by a plain data answer, and **Verification failed** (சரிபார்ப்பு தோல்வி) is shown.

## 5. Analysis tabs
- **Money trail** (பணப் பாதை): how money moved from the victim account through the next accounts. Click an arrow to open the bank row.
- **Links** (தொடர்புகள்): link graph of numbers, IMEIs, accounts and IPs. The **cross case** (பிற வழக்குகள்) panel shows identifiers shared with your other cases, with the case and source record.
- **Towers** (கோபுரங்கள்): tower path for a number (no map images offline).
- **Next steps** (அடுத்த நடவடிக்கை): suggested actions, each with its finding and source.
- **Investigation Room** (புலனாய்வு அறை): a live view of what the app is doing. It shows real actions only.

## 6. Documents (ஆவணங்கள்)
1. Pick a **Template** (வார்ப்புரு): letters to telecom operators and banks (English and Tamil), case report, BSA S.63 certificate Part A draft, email draft.
2. Fill the fields. Missing mandatory fields are highlighted; the document is not made until all are filled.
3. Press **Generate document** (ஆவணம் உருவாக்கு). You get PDF and DOCX (emails are plain text). Thadayam never sends email: copy the text and send it yourself.
4. Making the same document again creates a new version (v2, v3 ...). Older versions are kept. Each file has a SHA-256 shown in the list.
5. You can upload your own template (.docx) with **Upload new template** (புதிய வார்ப்புரு பதிவேற்று). Use fields like `{{ operator_name }}`; fields starting `opt_` are optional.
6. **Evidence pack** (சான்றுத் தொகுப்பு) makes a ZIP with the file hash list and the S.63 certificate Part A.

Reports list the case number, source file names and hashes, your name and time, and the line "This document is a processed extract. Original files are preserved unaltered."

## 7. Good practice
- Re-scan if you add files to the folder. A file whose content changed after first reading is refused, so evidence cannot be altered unnoticed.
- Always open the source row before putting a fact in a statement.
- Every action you take is recorded in an audit log that you cannot edit.
