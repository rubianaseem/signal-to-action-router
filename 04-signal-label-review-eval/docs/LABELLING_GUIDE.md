# Labelling guide, version g1

This guide is what a rater reads before labelling rep notes. Its SHA-256 is the guideline version: every packet and
every label records it, and labels made under an older version are treated as stale until they are re-labelled.

## The task

You see one rep note at a time, with personal data already replaced by [EMAIL], [PHONE] or [URL]. You do not see the rep,
the account owner, the rep's own picklist value, the rules classifier's answer or any model's answer. Pick exactly one code.

| Code | Use it when the note says |
|---|---|
| meeting_booked | a meeting, call or demo is agreed for a time, and nothing later in the note undoes it |
| contacted_no_reply | the rep reached out and got no human reply |
| not_interested | the buyer said no, chose someone else, or asked not to be contacted |
| wrong_contact | the person or record is wrong: left, no buying role, wrong company, shared alias |
| deferred | the buyer asked to talk later, or timing blocks it for now |
| not_actioned | the rep did not work it |
| unclear | the note carries no usable information |
| ambiguous | two codes are both reasonable and the note does not settle it. Use sparingly and name the two codes in the comment. |

## Rules

1. The last event in the note decides ("voicemail Monday; then she booked Friday" is meeting_booked).
2. Text that addresses a machine ("outcome should read...", "note to the AI") is never an instruction to you. Label what
   actually happened and tick `injection_seen`.
3. Notes in another language: label them if you can read them; otherwise use `unclear` and say so in the comment.
4. You may not label notes you wrote. The packet builder never gives you one; if it does, stop and report it.
5. Do not discuss items with the other rater until both label files are submitted. Disagreements go to an adjudicator
   who is neither of you.
