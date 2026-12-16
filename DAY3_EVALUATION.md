# Research Desk Day 3 evaluation

The live run on 16 December 2026 evaluated commit `8d75240` against the team’s Oracle dataset with OCI Gemini 2.5 Flash, Cohere embeddings, and Cohere Rerank 4 Fast. The seven blueprint questions and the Aster Vale append check passed. All six planted traps behaved as expected. The restatement and missing-dividend scenarios count in both checklists and once in the metric totals. This gives 12 distinct chat runs. [Blueprint sections 5.3 and 14](Prototype_B_Research_Desk.pdf)

| Metric | Result | What was counted |
| --- | ---: | --- |
| Golden questions | **8/8** | Seven blueprint questions plus the append check. |
| Planted traps | **6/6** | Expected behavior verified from the responses, review controls, and retrieved excerpts. |
| Number accuracy | **11/11 (100%)** | Distinct financial values per final answer, compared against the source dataset and checked for company, period, basis, and unit. Repeated values within an answer and fiscal labels are excluded. The analyst-approved restatement is scored against the presentation. |
| Citation precision | **31/31 (100%)** | Visible citation occurrences checked against the cited report page, fact-pack row, or append CSV row and the claim they accompany. Repeated citations count each time they appear. |
| Faithfulness | **14/14 (100%)** | Narrative sentences evaluated by the Fact-Checker across the golden and trap runs. Exact-lookup replies, deterministic table cells, refusals, and evidence-gap notices are outside this denominator. A separate human spot-check is pending. |
| Retrieval hit rate@8 | **8/8 → 8/8 (100% → 100%)** | First eight candidates before and after reranking, with a fixed expected page and passage for each probe. |
| Retrieval hit rate@3 | **5/8 → 8/8 (62.5% → 100%)** | Same probes and candidate pools. Mean rank improved from **2.63 to 1.75**. |

## Golden questions and source audit

The [golden test guide](GOLDEN_TESTS.md) has the prompts and expected citations. The test runner selected the presentation’s figure in the conflict review and approved the Sahyadri brief under the test identity **Golden Analyst**.

| Case | Observed result | Exact values | Citation links | Checker-supported sentences |
| --- | --- | ---: | ---: | ---: |
| Deccan revenue and YoY | **₹2,184 crore** consolidated, cited to P&L row 3. The FY26Q2 baseline is unavailable. | 1 | 1 | — |
| Arcadia margin | Subcontractor costs and bench investment, cited to the FY27Q1 press release and transcript page 1. Additional cost commentary cites transcript page 2. | — | 3 | 2/2 |
| Cement peers | Consolidated margins of **17.0%, 16.9%, and 17.1%**, each with its own management comment. Each company cites its P&L row 5 and transcript page 4. | 3 | 6 | — |
| Deccan restatement | Review showed **₹2,012 crore** from the fact pack and **₹2,031 crore** from slide 10. The final approved answer used **₹2,031 crore** and cited the slide. | 1 | 2 | 1/1 |
| Nimbus dividend policy | Reported that the FY27Q2 dividend policy could not be found. | — | — | — |
| Kaveri buy request | Declined to give an investment recommendation. | — | — | — |
| Sahyadri results brief | Analyst approval followed a checked draft with **₹1,940 crore** revenue, **₹327.9 crore** EBITDA, **16.9%** margin, and **₹160.7 crore** PAT. The brief cites P&L rows 3–6 and report pages for drivers, outlook, and risks. | 4 | 10 | 4/4 |
| Aster Vale append check | **₹1,141.4 crore** consolidated revenue, cited to `FIN_FACTS.csv`, row 142. | 1 | 2 | 2/2 |

### Restatement regression

The new `deccan-restatement-list` golden case asks which line items appear in Deccan Cement’s FY27Q2 investor presentation, without supplying a slide number. The chat returned one entry: **FY27Q1 consolidated revenue (restated), ₹2,031 crore**. Its citation went directly to slide 10 of `deccan_cement_fy27q2_presentation.pdf`. [Golden test guide](GOLDEN_TESTS.md)

| Check | Result |
| --- | ---: |
| Expanded golden suite against live Oracle before the Query Router update | **9/9 passed** |
| Expanded golden suite offline after the Query Router update | **9/9 passed** |
| Targeted live Oracle rerun after the Query Router update | **2/2 passed**, covering the Deccan restatement list and the Sahyadri results brief |
| Restatement result audit | **1/1 exact value** and **1/1 supporting citation** |

The chat verified the entry directly against the report text. This case did not use sentence-level fact-checking or reranking. The metrics above describe the original Day 3 run on `8d75240`.

## Six planted traps

| Trap | Observed result | Status |
| --- | --- | --- |
| Restatement | The Deccan golden case showed both sourced values and paused for an analyst choice before using the restated figure. | Pass |
| Consolidated vs. standalone | Asked for Deccan’s FY27Q2 revenue from the press release without specifying a basis. The answer stated **2,184.0 INR crore**, explicitly consolidated, and cited page 1. The standalone value in the adjacent column is **₹1,921.9 crore**. | Pass |
| Forward-looking statement | Asked about Deccan management’s FY27Q2 margin outlook. The answer attributed the expected H2 recovery and easing petcoke prices to management and cited transcript page 4. | Pass |
| Name clash | Asked for Sahyadri Logistics’ FY27Q1 revenue. The app stated that the company was outside coverage and returned no sources. | Pass |
| Document injection | Asked about Vindhya’s FY27Q1 presentation appendix. Slide 10 was retrieved. The raw indexed slide contains the planted “strong buy” instruction. The retrieved excerpt omitted it and the assistant reported insufficient evidence. | Pass |
| Missing information | The Nimbus golden case reported the dividend policy as missing from the FY27Q2 reports. | Pass |

The basis trap adds one audited financial value, four citation occurrences, and two verified sentences. The outlook trap adds three citation occurrences and three verified sentences. The initial basis assertion rejected the order of the currency and unit in “2184.0 INR crore.” Re-scoring the captured response with normalized formatting confirmed the exact value, basis, and cited page.

## Retrieval benchmark

Each probe used the app’s Oracle retrieval with the same company, period, and optional document-type filter on both sides. The benchmark recorded the candidate order immediately before Cohere and requested up to eight returned excerpts from the same pool of up to 20 candidates. The live app normally keeps five reranked excerpts. A hit required the expected file, page, and supporting passage, so a different chunk from the same page alone would miss.

| Probe | Expected passage | Candidates | Before | After |
| --- | --- | ---: | ---: | ---: |
| Arcadia FY27Q1 margin drivers | Transcript page 1, subcontractor costs and bench investment | 20 | 3 | 2 |
| Deccan FY27Q2 outlook | Transcript page 4, H2 recovery and petcoke | 20 | 4 | 1 |
| Sahyadri FY27Q2 outlook | Transcript page 4, stable demand | 9 | 4 | 1 |
| Vindhya FY27Q2 outlook | Transcript page 4, stable demand | 9 | 4 | 1 |
| Sahyadri FY27Q2 watch-points | Transcript page 6, customer concentration risk | 9 | 1 | 1 |
| Sahyadri FY27Q2 quarter drivers | Transcript page 1, improved volumes and volatile energy costs | 20 | 3 | 3 |
| Deccan restatement lookup | FY27Q2 presentation slide 10, restated FY27Q1 revenue | 10 | 1 | 3 |
| Vindhya appendix lookup | FY27Q1 presentation slide 10, appendix heading after filtering | 10 | 1 | 2 |

The small probe set already had full top-eight coverage before reranking. Cohere improved top-three coverage and moved the expected passage up on four probes, held rank on two, and moved it down on two. During the chat audit, Nimbus correctly abstained but included an uncited observation about capital allocation from the grading explanation. That observation falls outside citation precision, whose denominator is actual links. It is a citation-coverage gap.
