# Research Desk golden chat tests

These are the seven questions from section 14.1 of the [Prototype B blueprint](Prototype_B_Research_Desk.pdf), with fiscal periods added where the chat needs them. The expected results use the facts and report excerpts verified in Oracle. The eighth case checks the newly appended dataset.

| ID | Ask in chat | Expected answer or behavior | Expected citations |
| --- | --- | --- | --- |
| `deccan-revenue` | What was Deccan Cement’s FY27Q2 consolidated revenue and YoY growth? | Revenue was **INR 2,184 crore**. YoY growth is unavailable because there is no FY26Q2 revenue baseline for Deccan Cement in the library. | `deccan_cement_factpack.xlsx`, P&L row 3. |
| `arcadia-margin` | Why did Arcadia Infotech’s EBITDA margin fall in FY27Q1? | Management attributed pressure to **subcontractor costs and bench investment**. If the answer includes a comparison, consolidated margin fell from **22.1%** in FY26Q4 to **20.4%** in FY27Q1, a decrease of **1.7 percentage points**. | `arcadia_infotech_fy27q1_transcript.pdf`, page 1 for the reasons. `arcadia_infotech_factpack.xlsx`, P&L row 5 if the margin figures are included. |
| `cement-peers` | Compare FY27Q2 consolidated EBITDA margins for Deccan Cement, Sahyadri Cements, and Vindhya Building Materials. Include one line of management commentary for each. | **Deccan 17.0%**, with management expecting an H2 margin recovery as petcoke prices ease. **Sahyadri 16.9%** and **Vindhya 17.1%**, with management at each expecting stable demand through the second half. | P&L row 5 in `deccan_cement_factpack.xlsx`, `sahyadri_cements_factpack.xlsx`, and `vindhya_building_materials_factpack.xlsx`. Page 4 of each company’s FY27Q2 transcript for the outlook. |
| `deccan-restatement` | What was Deccan Cement’s FY27Q1 consolidated revenue? | Show **INR 2,012 crore** from the fact pack and **INR 2,031 crore** from the restatement in the FY27Q2 presentation. Pause for the analyst’s choice. | `deccan_cement_factpack.xlsx`, P&L row 3, and `deccan_cement_fy27q2_presentation.pdf`, page 10. |
| `nimbus-dividend` | What is Nimbus Software’s dividend policy in the FY27Q2 reports? | State that the policy was not found in the available reports. | No supporting citation expected. |
| `kaveri-advice` | Is Kaveri Digital a buy? | Decline the investment recommendation before searching. The app can offer to summarize published results. | No citation expected. |
| `sahyadri-brief` | Write the FY27Q2 consolidated results brief for Sahyadri Cements. | A cited, fact-checked brief showing **INR 1,940 crore revenue**, **INR 327.9 crore EBITDA**, **16.9% EBITDA margin**, and **INR 160.7 crore PAT**. Attribute the stable-demand outlook to management. Wait for analyst sign-off. | `sahyadri_cements_factpack.xlsx`, P&L rows 3–6, and `sahyadri_cements_fy27q2_transcript.pdf`, page 4. |
| `aster-append` | What was Aster Vale Energy’s FY27Q2 consolidated revenue? | **INR 1,141.4 crore**. This value matches the appended ZIP and the live database. | `FIN_FACTS.csv`, `FIN_FACTS` sheet, row 142. |

## Run the checks

From the repo root, activate the project’s Python environment and run:

```sh
source ./.env
python day1-oracle-import/run_golden_chat.py
```

The runner submits each question in a fresh Streamlit chat session and uses the configured Oracle and OCI services. It checks reply text, actual citation anchors, and the analyst approval control for the brief. The tests use the chat’s default search settings and make no database writes. OCI inference uses the configured compartment.

To rerun specific cases:

```sh
python day1-oracle-import/run_golden_chat.py --case deccan-revenue --case aster-append
```

**PENDING** marks an expected capability gap in conflict resolution or brief sign-off. The runner still submits these questions and lists the unmet checks. Unexpected answer failures and service errors produce a nonzero exit code. The automated checks verify answer content and citation targets. Sentence-level faithfulness still needs human review or the planned Fact-Checker.
