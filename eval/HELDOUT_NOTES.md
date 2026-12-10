# Held-out set v1: changes after the first run

The v1 set (`heldout_questions.jsonl`) was written without access to the code, from `demo_data/ground_truth.json`. After the first run, the following items were corrected because the question or the expectation was invalid, not the system:

- **h074 and h116 removed.** They asked for "the B1 / B2 account number". B1, B2, A1 and C1 are internal labels of the synthetic data generator and appear in no record, so no officer could ask this.
- **h023, h106 and h117 reworded** to use the account numbers shown in the money trail (68955597971, 4712768426846563) instead of the labels A1 and C1.
- **h014, h056 and h098 accept the last 4 digits** of the Aadhaar number, because Thadayam masks ID numbers on purpose (Aadhaar Act s.29).

The router was later improved using the failure *causes* from v1 (not the questions themselves). That means v1 is no longer a clean held-out measure, so a fresh set (v2) written after those changes is the honest number.
